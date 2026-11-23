"""P4 技能编排：只组合现有技能，不生成任意代码。

安全模型（与 P4 准备稿一致）：
- 草案一律进入 review_queue（kind=skill_orchestration），L2 需用户确认；
- 批准 ≠ 执行：approve 只改状态，执行必须显式调用 run_approved；
- run_approved 只接受 status=approved 的草案，步骤失败立即中止；
- 输入模板只允许 ${query} 与前序步骤的 ${id.output}，禁止前向引用。
"""
import asyncio
import json
import logging
import re

from .. import db
from . import skill_manager
from .base_skill import SkillContext

log = logging.getLogger(__name__)

GRANT_SCOPE = "skill.orchestrate"
REGISTERED = ("researcher", "writer", "coder")
# 各技能 params_schema 中的必填参数：编排必须显式提供，否则技能会脱离主题自由发挥
REQUIRED_PARAMS = {"researcher": ("query",), "writer": ("topic",), "coder": ("task",)}
STEP_TIMEOUT = 45.0
MAX_OUTPUT = 4000


def validate_spec(spec: dict) -> list:
    """返回错误列表；空列表表示合法。纯函数，无副作用。"""
    errors = []
    if not isinstance(spec, dict):
        return ["规格必须是对象"]
    if spec.get("kind") != "skill_orchestration":
        errors.append("kind 必须为 skill_orchestration")
    if spec.get("version") != 1:
        errors.append("version 必须为 1")
    steps = spec.get("steps")
    if not isinstance(steps, list) or not steps:
        return errors + ["steps 必须非空"]
    if len(steps) > 5:
        errors.append("steps 最多 5 步")
    seen = []
    for i, st in enumerate(steps):
        if not isinstance(st, dict):
            errors.append(f"steps[{i}] 必须是对象")
            continue
        if st.get("skill") not in REGISTERED:
            errors.append(f"steps[{i}] 技能未注册: {st.get('skill')}")
        sid = st.get("id")
        if not sid or sid in seen:
            errors.append(f"steps[{i}] id 缺失或重复: {sid}")
        for ref in re.findall(r"\$\{([^}]+)\}", str(st.get("input", ""))):
            if ref == "query":
                continue
            if ref.endswith(".output") and ref[:-7] in seen:
                continue
            errors.append(f"steps[{i}] 非法引用: {ref}")
        params = st.get("params") or {}
        if not isinstance(params, dict):
            errors.append(f"steps[{i}] params 必须是对象")
            params = {}
        for key, val in params.items():
            if not isinstance(val, (str, int, float, bool)):
                errors.append(f"steps[{i}] params.{key} 只支持字符串/数字/布尔")
                continue
            for ref in re.findall(r"\$\{([^}]+)\}", str(val)):
                if ref == "query" or (ref.endswith(".output") and ref[:-7] in seen):
                    continue
                errors.append(f"steps[{i}] params.{key} 非法引用: {ref}")
        for req_key in REQUIRED_PARAMS.get(st.get("skill"), ()):
            if not str(params.get(req_key) or "").strip():
                errors.append(f"steps[{i}] {st.get('skill')} 缺少必填参数 params.{req_key}")
        seen.append(sid)
    return errors


def create_draft(sid: str, spec: dict) -> dict:
    """校验并入待审队列。绝不执行。"""
    errors = validate_spec(spec)
    if errors:
        return {"ok": False, "errors": errors}
    if db.grants_get(GRANT_SCOPE) == "L0":
        return {"ok": False, "errors": ["skill.orchestrate 已被禁止（L0）"]}
    rid = db.review_queue_add(sid or "default", "skill_orchestration", spec)
    log.info(f"[orchestration] 草案入待审队列 id={rid} name={spec.get('name')}")
    return {"ok": True, "id": rid, "status": "pending"}


# ── 聊天入口：识别"查资料 + 整理成文"的复合意图，只生成草案建议，无副作用 ──
_COMPOUND_RE = re.compile(
    r"(查|搜索|检索|调研|研究|了解)[^。！？!?\n]{0,24}?"
    r"(然后|之后|再|并且|并|接着)[^。！？!?\n]{0,10}?"
    r"(写|整理|总结|生成|润色|汇总|成文)"
)


def suggest_for_message(text: str) -> dict | None:
    """命中复合意图时返回 researcher→writer 规格，否则 None。纯函数，不入队。"""
    s = str(text or "").strip()
    if not s or len(s) > 120 or not _COMPOUND_RE.search(s):
        return None
    topic = s[:80]
    return {
        "kind": "skill_orchestration",
        "version": 1,
        "name": "chat-compound",
        "query": topic,
        "steps": [
            {"id": "s1", "skill": "researcher", "input": topic,
             "params": {"query": topic}},
            {"id": "s2", "skill": "writer", "input": "${s1.output}",
             "params": {"topic": topic}},
        ],
    }


def _render(template: str, query: str, outputs: dict) -> str:
    text = str(template or "").replace("${query}", query or "")
    for key, val in outputs.items():
        text = text.replace("${%s.output}" % key, val)
    return text


def _load_review(review_id: int):
    conn = db.get_db()
    row = conn.execute("SELECT * FROM review_queue WHERE id=?", (review_id,)).fetchone()
    conn.close()
    if not row:
        return None
    item = dict(row)
    payload = item.get("payload")
    if isinstance(payload, str):
        try:
            item["payload"] = json.loads(payload)
        except Exception:
            item["payload"] = {}
    return item


async def run_approved(review_id: int) -> dict:
    """只执行已批准的草案；逐步留痕 kind=orchestration，失败即中止。"""
    item = _load_review(review_id)
    if not item or item.get("kind") != "skill_orchestration":
        return {"ok": False, "error": "编排草案不存在"}
    if item.get("status") != "approved":
        return {"ok": False, "error": "草案未批准，禁止执行"}
    spec = item.get("payload") or {}
    errors = validate_spec(spec)
    if errors:
        return {"ok": False, "error": "规格不合法: " + "; ".join(errors)}

    sid = item.get("sid") or "default"
    name = spec.get("name") or ""
    query = spec.get("query") or ""
    outputs = {}
    steps_log = []
    try:
        for st in spec["steps"]:
            text = _render(st.get("input"), query, outputs)
            params = {k: _render(v, query, outputs) if isinstance(v, str) else v
                      for k, v in (st.get("params") or {}).items()}
            ctx = SkillContext(user_input=text, session_id=sid)
            result = await asyncio.wait_for(
                skill_manager.execute_skill(st["skill"], ctx, **params), timeout=STEP_TIMEOUT)
            if not result.success or not (result.output or "").strip():
                db.learning_journal_save(
                    sid, "orchestration", name, st["skill"],
                    f"编排步骤失败：{st['skill']}（{result.error or '无产出'}）", 0)
                return {"ok": False, "error": f"步骤 {st['id']}（{st['skill']}）失败",
                        "steps": steps_log}
            out = result.output.strip()
            outputs[st["id"]] = out
            steps_log.append({"id": st["id"], "skill": st["skill"], "chars": len(out)})
            db.learning_journal_save(
                sid, "orchestration", name, st["skill"],
                f"编排步骤完成：{st['skill']}（{len(out)} 字）", 1)
    except Exception as exc:  # 超时/技能异常都不能炸掉调用方
        db.learning_journal_save(sid, "orchestration", name, "",
                                 f"编排异常中止：{exc}", 0)
        return {"ok": False, "error": f"编排异常: {exc}", "steps": steps_log}

    final = outputs[spec["steps"][-1]["id"]][:MAX_OUTPUT]
    return {"ok": True, "output": final, "steps": steps_log}
