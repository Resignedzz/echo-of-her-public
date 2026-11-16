"""动作学习器：把文字描述（可附网络资料）转成 echo-action/v1 规格。

流程：可选联网检索 → LLM 生成 JSON → 校验 → 失败回喂错误重试一次 → 落盘
"""
from __future__ import annotations

import asyncio
import json
import re

from . import action_specs, db, llm

BONE_LIST = ", ".join(sorted(action_specs.ALLOWED_BONES))

SYSTEM_PROMPT = f"""你是动作设计助手。把用户描述的肢体动作转换成 echo-action/v1 的 JSON 规格。

硬性规则：
1. 只输出 JSON，不要任何解释、不要 Markdown 代码块。
2. 骨骼名必须从白名单里选：{BONE_LIST}
3. 轴向只能是 x / y / z；x_osc / y_osc / z_osc 表示叠加在该轴上的周期摆动（freq 0.1~15 Hz，amp ≤ 0.5）。
4. 每条轴轨道的写法二选一：
   a) 关键帧数组：[{{"t": 秒, "v": 弧度, "ease": "ease|snappy|spring|bounce|linear"}}]
   b) 简写：{{"raise": 弧度, "at": 秒, "hold": 秒, "release": 秒, "ease": "..."}}
5. 单轴偏移 |v| ≤ 1.5 弧度；duration 必须在 0.5~6 秒。
6. 所有偏移都是相对待机姿态的增量，不是绝对角度。
7. 方向约定：
   - rightArm.z 正=上抬/外展；leftArm.z 负=上抬（左右镜像，符号相反）
   - rightArm.x / leftArm.x 正=向前摆
   - rightForeArm.y 正=旋前（掌心朝内）；leftForeArm.y 负=旋前
   - head.x 正=低头，head.y 正=向右转，head.z 正=向右歪
   - spine.x、chest.x 正=身体前倾/弓背
   - hips.y 正=身体向右转
8. 必填字段：format（固定 "echo-action/v1"）、name（英文小写+下划线）、label（中文名）、
   description、duration、bones。
9. 可选字段：priority（1~3）、source、keywords（触发关键词数组）、moods、transition
   （{{"transIn":秒,"transOut":秒,"ease":"...","layerDelay":0~3}}）。
10. 保持精简：最多 8 条轴轨道，聚焦 1~3 个部位；不要使用手指骨骼
    （Thumb/Index/Middle/Ring/Little）。输出总量控制在 1500 字符以内。
"""


def _extract_json(text: str) -> dict | None:
    """从 LLM 回复里抠出第一个完整 JSON 对象"""
    if not text:
        return None
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        return json.loads(text[start:end + 1])
    except Exception:
        return None


async def _collect_references(description: str) -> list[str]:
    try:
        from .skills.search_tools import web_search
        resp = await web_search(f"{description} 动作分解 手势 姿势", limit=3)
        return [f"{r.title}：{r.snippet}" for r in (resp.results or [])][:3]
    except Exception:
        return []


async def _ask_llm(description: str, name: str | None, references: list[str],
                   previous: dict | None = None, errors: list[str] | None = None) -> dict | None:
    user = f"动作描述：{description}"
    if name:
        user += f"\n动作 name 必须为：{name}"
    if references:
        user += "\n\n参考资料：\n" + "\n".join(f"- {r}" for r in references)
    if previous and errors:
        user += "\n\n上一版 JSON：\n" + json.dumps(previous, ensure_ascii=False)
        user += "\n\n校验未通过，错误如下：\n" + "\n".join(f"- {e}" for e in errors)
        user += "\n请修正后重新输出完整 JSON。"

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user},
    ]
    raw = await asyncio.to_thread(llm.chat_once, messages, None, 0.2, 2400)
    spec = _extract_json(raw)
    if spec is None:
        # JSON 被截断或带多余文字时，再要一次"只输出 JSON"
        retry_messages = messages + [
            {"role": "user", "content": "上次输出无法解析。请只输出一个完整的 JSON 对象，不要任何其他字符。"},
        ]
        raw2 = await asyncio.to_thread(llm.chat_once, retry_messages, None, 0.1, 2400)
        spec = _extract_json(raw2)
    return spec


async def learn_action(
    description: str,
    name: str | None = None,
    search: bool = True,
    override: bool = False,
    preview: bool = False,
    sid: str = "default",
) -> dict:
    """学习一个新动作。返回 {ok, errors, spec, saved, needs_confirm}"""
    description = (description or "").strip()
    if not description:
        return {"ok": False, "errors": ["动作描述不能为空"]}

    references = await _collect_references(description) if search else []
    spec = await _ask_llm(description, name, references)
    if spec is None:
        return {"ok": False, "errors": ["LLM 未返回可解析的 JSON"], "spec": None}

    errors = action_specs.validate_spec(spec)
    if errors:
        spec2 = await _ask_llm(description, name, references, spec, errors)
        if spec2 is not None:
            errors2 = action_specs.validate_spec(spec2)
            if not errors2:
                spec, errors = spec2, []
        if errors:
            return {"ok": False, "errors": errors, "spec": spec}

    # 试播模式：只返回规格，不落盘；前端播完、用户确认后再走 /api/actions 保存
    if preview:
        return {"ok": True, "errors": [], "spec": spec, "saved": False,
                "needs_confirm": True, "references": references}

    # 授权级别：L2 需要用户确认后才落盘
    level = db.grants_get("action.create")
    if level == "L2" and not override:
        return {"ok": True, "errors": [], "spec": spec, "saved": False,
                "needs_confirm": True, "references": references}

    result = action_specs.save_action(spec, override=override)
    if not result["ok"]:
        return {"ok": False, "errors": result["errors"], "spec": spec,
                "references": references}

    db.learning_journal_save(
        sid, "learn", "action", spec.get("name", ""),
        f"学会了新动作「{spec.get('label') or spec.get('name')}」", 1,
    )
    return {"ok": True, "errors": [], "spec": result["action"], "saved": True,
            "needs_confirm": False, "references": references}
