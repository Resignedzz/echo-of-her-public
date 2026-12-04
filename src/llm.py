"""
Echo of Her — LLM 对话 & 记忆提取
支持 DeepSeek API (优先) 和 Ollama (备用)
"""
import json
import logging
import re
import urllib.request
import os
import asyncio
from datetime import date

import aiohttp

from concurrent.futures import ThreadPoolExecutor

from .config import (
    LLM_BACKEND,
    DEEPSEEK_API_KEY,
    DEEPSEEK_BASE_URL,
    DEEPSEEK_MODEL,
    OLLAMA_HOST,
    OLLAMA_MODEL,
)

log = logging.getLogger(__name__)

# 后台 LLM 专用单线程池：记忆提取 / 提炼 / 自主规划全部串行排队。
# 它们各自开线程并发打 API 时，DeepSeek 侧会互相拖慢（实测单个非流式调用
# 从 3s 恶化到 20s+），并且慢一次就会导致后续任务继续堆积，形成尾延迟锯齿。
_bg_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="bg-llm")


async def run_background(fn, *args):
    """把后台 LLM 调用投递到单线程队列：串行执行，不与前台合成抢并发。"""
    return await asyncio.get_running_loop().run_in_executor(_bg_executor, fn, *args)


# ─── 后端状态追踪（自动降级） ──
_backend_health = {
    "deepseek": {"ok": True, "fail_count": 0, "last_fail": 0},
    "ollama":   {"ok": True, "fail_count": 0, "last_fail": 0},
}
_fail_cooldown = 120  # 失败后 120 秒内不再主动尝试
_fail_threshold = 2   # 连续失败 N 次判定为不健康

import time as _time


def _available_backends():
    """按优先级返回可用后端列表"""
    backends = []
    # 主配置后端优先
    if LLM_BACKEND == "deepseek" and DEEPSEEK_API_KEY:
        backends.append("deepseek")
        backends.append("ollama")
    elif LLM_BACKEND == "ollama":
        backends.append("ollama")
        if DEEPSEEK_API_KEY:
            backends.append("deepseek")
    else:
        if DEEPSEEK_API_KEY:
            backends.append("deepseek")
        backends.append("ollama")
    return backends


def _pick_backend():
    """选后端 — 优先选主后端，冷却期内选备用"""
    candidates = _available_backends()
    now = _time.time()
    for b in candidates:
        h = _backend_health[b]
        if h["ok"] and (now - h["last_fail"] > _fail_cooldown or h["fail_count"] < _fail_threshold):
            return b
        if now - h["last_fail"] > _fail_cooldown:
            # 冷却结束，重置尝试
            h["fail_count"] = 0
            h["ok"] = True
            return b
    # 全部不健康 → 试第一个
    return candidates[0]


def _mark_fail(backend: str):
    h = _backend_health.setdefault(backend, {"ok": True, "fail_count": 0, "last_fail": 0})
    h["fail_count"] += 1
    h["last_fail"] = _time.time()
    if h["fail_count"] >= _fail_threshold:
        h["ok"] = False
    log.warning(f"LLM backend {backend} marked unhealthy (fails={h['fail_count']})")


def _mark_ok(backend: str):
    h = _backend_health.setdefault(backend, {"ok": True, "fail_count": 0, "last_fail": 0})
    h["fail_count"] = 0
    h["ok"] = True


def get_backend():
    """对外暴露：当前选定的后端"""
    return _pick_backend()


def get_backend_info():
    backend = _pick_backend()
    h = _backend_health[backend]
    base = {
        "backend": backend,
        "model": DEEPSEEK_MODEL if backend == "deepseek" else OLLAMA_MODEL,
        "status": "ok" if h["ok"] else "degraded",
        "fallback": "ollama" if backend == "deepseek" and _backend_health["ollama"]["ok"] else None,
        "health": {
            "deepseek": {"ok": _backend_health["deepseek"]["ok"], "fails": _backend_health["deepseek"]["fail_count"]},
            "ollama": {"ok": _backend_health["ollama"]["ok"], "fails": _backend_health["ollama"]["fail_count"]},
        },
    }
    return base


def reload_config():
    """设置页保存配置后热更新（无需重启进程）。"""
    global LLM_BACKEND, DEEPSEEK_API_KEY, DEEPSEEK_BASE_URL, DEEPSEEK_MODEL, OLLAMA_HOST, OLLAMA_MODEL
    from . import config as cfg
    LLM_BACKEND = cfg.LLM_BACKEND
    DEEPSEEK_API_KEY = cfg.DEEPSEEK_API_KEY
    DEEPSEEK_BASE_URL = cfg.DEEPSEEK_BASE_URL
    DEEPSEEK_MODEL = cfg.DEEPSEEK_MODEL
    OLLAMA_HOST = cfg.OLLAMA_HOST
    OLLAMA_MODEL = cfg.OLLAMA_MODEL
    for h in _backend_health.values():
        h.update({"ok": True, "fail_count": 0, "last_fail": 0})


async def reset_session():
    """Key 变更后关闭旧连接，下次请求用新配置重建。"""
    global _ds_session
    session, _ds_session = _ds_session, None
    if session is not None and not session.closed:
        await session.close()


# ─── aiohttp shared session (connection reuse, DNS cache) ──
_ds_session = None
_ds_lock = None


async def _get_ds_session():
    global _ds_session, _ds_lock
    if _ds_lock is None:
        import asyncio as _asyncio
        _ds_lock = _asyncio.Lock()
    async with _ds_lock:
        if _ds_session is None or _ds_session.closed:
            _ds_session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=90, connect=8),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {DEEPSEEK_API_KEY}",
                },
            )
        return _ds_session


# ═══════════════════════════════════════════════════════
# DeepSeek API (aiohttp async)
# ═══════════════════════════════════════════════════════

async def _deepseek_stream(messages: list[dict], model: str = None, temperature: float = 0.8,
                           max_tokens: int = 512):
    """Async streaming — aiohttp, non-blocking event loop."""
    global _ds_session
    model = model or DEEPSEEK_MODEL
    url = DEEPSEEK_BASE_URL.rstrip("/") + "/chat/completions"
    payload = {"model": model, "messages": messages, "stream": True,
               "temperature": temperature, "max_tokens": max_tokens}

    last_err = ""
    for attempt in range(2):
        try:
            session = await _get_ds_session()
            async with session.post(url, json=payload) as resp:
                if resp.status != 200:
                    body = await resp.text()
                    raise Exception(f"HTTP {resp.status}: {body[:200]}")
                async for raw_line in resp.content:
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line or not line.startswith("data: "):
                        continue
                    data = line[6:]
                    if data == "[DONE]":
                        return
                    try:
                        chunk = json.loads(data)
                        delta = chunk.get("choices", [{}])[0].get("delta", {})
                        text = delta.get("content", "")
                        if text:
                            yield text
                    except json.JSONDecodeError:
                        continue
        except Exception as e:
            last_err = str(e)
            log.warning(f"DeepSeek stream attempt {attempt+1}/2: {last_err}")
            if attempt == 0:
                if _ds_session and not _ds_session.closed:
                    await _ds_session.close()
                    _ds_session = None
                await asyncio.sleep(1.5)  # 网络抖动时等 1.5s 再重试
                continue
            yield "（抱歉，网络有些不稳定，请再说一次～）"


def _deepseek_once(messages: list[dict], model: str = None, temperature: float = 0.1,
                   max_tokens: int = 512) -> str:
    """Sync non-stream for low-priority tasks (fact extraction etc.)"""
    model = model or DEEPSEEK_MODEL
    url = DEEPSEEK_BASE_URL.rstrip("/") + "/chat/completions"
    payload = json.dumps({"model": model, "messages": messages, "stream": False,
                          "temperature": temperature, "max_tokens": max_tokens}).encode("utf-8")
    req = urllib.request.Request(url, data=payload, headers={
        "Content-Type": "application/json",
        "Authorization": f"Bearer {DEEPSEEK_API_KEY}",
    }, method="POST")
    try:
        # 20s：低优先级通道不该拖出长尾。此前 60s 时，一次 connect 卡死
        # （WinError 10060）就会让调用方干等一分钟，直接变成用户可见的尾延迟
        t0 = _time.monotonic()
        with urllib.request.urlopen(req, timeout=20) as resp:
            t_hdr = _time.monotonic() - t0
            body = resp.read()
            elapsed = _time.monotonic() - t0
            if elapsed > 3:
                print(f"  [LLM] once slow {elapsed:.1f}s (hdr={t_hdr:.1f}s tokens={max_tokens})", flush=True)
            data = json.loads(body.decode("utf-8"))
            return data["choices"][0]["message"]["content"]
    except Exception as e:
        print(f"  [LLM] DeepSeek non-stream error: {e}")
        return ""


# ═══════════════════════════════════════════════════════
# Ollama (urllib — low-priority)
# ═══════════════════════════════════════════════════════

def _ollama_stream(messages: list[dict], model: str = None):
    model = model or OLLAMA_MODEL
    payload = json.dumps({"model": model, "messages": messages, "stream": True}).encode("utf-8")
    req = urllib.request.Request(f"{OLLAMA_HOST}/api/chat", data=payload,
                                 headers={"Content-Type": "application/json"}, method="POST")
    yielded = False
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            for raw_line in resp:
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                try:
                    chunk = json.loads(line)
                    text = chunk.get("message", {}).get("content", "")
                    if text:
                        yielded = True
                        yield text
                    if chunk.get("done"): return
                except json.JSONDecodeError:
                    continue
    except Exception as e:
        if yielded:
            # 已经输出过内容，无法干净地切后端，只能标注中断
            yield f"\n[输出中断] {e}"
            return
        # 一个字都没出：交给上层降级，不要把错误文本伪装成回复
        raise


def _ollama_once(messages: list[dict], model: str = None) -> str:
    return "".join(_ollama_stream(messages, model))


# ═══════════════════════════════════════════════════════
# Unified interface
# ═══════════════════════════════════════════════════════

async def chat_stream(messages: list[dict], model: str = None, temperature: float = 0.8,
                      max_tokens: int = 512):
    """流式对话 — 自动降级：主后端失败自动切备用"""
    last_err = ""
    for backend in _available_backends():
        try:
            if backend == "deepseek":
                async for chunk in _deepseek_stream(messages, model, temperature, max_tokens):
                    yield chunk
            else:
                # Ollama 是同步生成器，包一层 async
                for chunk in _ollama_stream(messages, model):
                    yield chunk
            _mark_ok(backend)
            return
        except Exception as e:
            last_err = str(e)
            _mark_fail(backend)
            log.warning(f"chat_stream backend {backend} failed: {e}, trying next...")
            await asyncio.sleep(0.5)
    yield f"（抱歉，所有后端都暂时不可用：{last_err[:50]}）"


def chat_once(messages: list[dict], model: str = None, temperature: float = 0.1,
              max_tokens: int = 512) -> str:
    """单次对话 — 自动降级"""
    last_err = ""
    for backend in _available_backends():
        try:
            if backend == "deepseek":
                result = _deepseek_once(messages, model, temperature, max_tokens)
            else:
                result = _ollama_once(messages, model)
            if result:
                _mark_ok(backend)
                return result
            # 空回复也算失败
            _mark_fail(backend)
        except Exception as e:
            last_err = str(e)
            _mark_fail(backend)
            log.warning(f"chat_once backend {backend} failed: {e}, trying next...")
    return ""


# ─── Fact extraction ──────────────────────────────────

EXTRACT_PROMPT = (
    "你是一个记忆提取助手。根据以下对话，提取出关于用户的关键事实信息。\n"
    "只提取重要的、长期有价值的信息（如：名字、喜好、习惯、经历、关系等）。\n"
    "忽略闲聊和临时信息。\n"
    "今天是 {today}。如果信息里包含明确或可推算的日期/时间（如“明天”“下周三”“12月10日”），"
    "请额外返回 event_at（格式 YYYY-MM-DD）；不确定就省略这个字段。\n"
    "严格以 JSON 数组格式返回，每个元素包含 fact（事实描述）、category（类别，如 preference/experience/relationship/habit/personal），"
    "以及可选的 event_at。\n"
    "如果没有值得记住的信息，返回空数组 []。\n"
    "只输出 JSON，不要输出其他内容。\n\n"
    "对话内容：\n{conversation}"
)


def extract_facts(user_msg: str, assistant_msg: str, model: str = None) -> list[dict]:
    conversation = f"用户: {user_msg}\n她: {assistant_msg}"
    prompt = EXTRACT_PROMPT.format(today=date.today().isoformat(), conversation=conversation)
    result = chat_once([{"role": "user", "content": prompt}], model=model, temperature=0.1)
    result = result.strip()
    match = re.search(r'\[.*\]', result, re.DOTALL)
    if not match:
        return []
    try:
        facts = json.loads(match.group())
        if not isinstance(facts, list):
            return []
        valid = []
        for item in facts:
            if isinstance(item, dict) and "fact" in item:
                entry = {"fact": item["fact"], "category": item.get("category", "general")}
                event_at = item.get("event_at")
                if isinstance(event_at, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", event_at.strip()):
                    entry["event_at"] = event_at.strip()
                valid.append(entry)
        return valid
    except json.JSONDecodeError:
        return []


JUDGE_SYSTEM_PROMPT = (
    "你是结果校验器，只负责判分，不重写答案。按以下优先级判断最终回复是否合格。\n"
    "\n"
    "最高优先级：任务完成度\n"
    "- 用户明确要求的内容、格式或交付物是否已经直接给出。\n"
    "- 用户要求直接给结果时，用反问、延后交付、只给思路或询问是否需要来替代结果，算未完成，应扣分。\n"
    "- 核心交付物已经完整给出后，末尾附带的多余追问只记轻微问题，不能据此判 passed=false，也不能仅因此把 score 降到及格线以下。\n"
    "- 用户没有要求扩写、成文或特定风格时，不要因为回复简短、口语化、没有长篇展开或未复刻参考资料文风而判失败。\n"
    "\n"
    "第二优先级：忠于参考资料\n"
    "- 数值、日期、实体和结论必须与技能参考资料一致。\n"
    "- 不得虚构参考资料中没有的事实、来源或结论。\n"
    "- 如果最终回复与参考资料冲突，应扣分；冲突或虚构严重时 passed=false，score 不高于 0.5。\n"
    "\n"
    "第三优先级：来源可追溯性\n"
    "- 只有当用户明确要求来源、链接、引用、官方出处或类似可追溯证据时，才检查来源。\n"
    "- 若用户要求来源，最终回复必须给出能定位的来源，例如 URL、官方文档名称、页面或有效引用编号；"
    "只说“来自官方资料/MDN”而无法定位，应扣分。\n"
    "- 回复中出现的引用编号必须能在参考资料中找到。\n"
    "\n"
    "诚实降级的边界\n"
    "- 诚实说明资料不足、搜索失效或无法确认，可以降低“虚构”扣分。\n"
    "- 但诚实说明不能把未完成核心任务判成合格；用户要的关键答案没有给出时，仍应失败。\n"
    "\n"
    "输出要求\n"
    "- 只输出 JSON，不要解释、不要 markdown。\n"
    "- JSON 字段：{\"score\": 0~1, \"passed\": true/false, \"issues\": [\"具体问题\"], "
    "\"feedback\": \"简短改进建议\"}\n"
    "- score 是 0 到 1 的小数。\n"
    "- 没有问题时 issues 返回空数组。"
)


def judge_reply(user_msg: str, skill_name: str, reference: str, reply: str,
                model: str = None) -> dict:
    """后台判分：检查技能任务是否完成、最终回复是否忠于参考材料。"""
    messages = [
        {"role": "system", "content": JUDGE_SYSTEM_PROMPT},
        {"role": "user", "content": (
            f"用户请求：\n{user_msg[:1000]}\n\n"
            f"技能：{skill_name}\n\n"
            f"技能参考资料：\n{reference[:2000]}\n\n"
            f"最终回复：\n{reply[:4000]}"
        )},
    ]
    raw = (chat_once(messages, model=model, temperature=0.0, max_tokens=260) or "").strip()
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    if not match:
        raise ValueError("判分结果不是 JSON")
    try:
        data = json.loads(match.group())
        score = float(data["score"])
    except (json.JSONDecodeError, KeyError, TypeError, ValueError) as e:
        raise ValueError("判分结果字段无效") from e
    if not 0.0 <= score <= 1.0:
        raise ValueError("判分分数超出 0~1")
    passed = data.get("passed")
    if not isinstance(passed, bool):
        passed = score >= 0.6
    issues = data.get("issues") or []
    if not isinstance(issues, list):
        issues = [str(issues)]
    return {
        "score": score,
        "passed": passed,
        "issues": [str(item)[:200] for item in issues[:8]],
        "feedback": str(data.get("feedback") or "")[:500],
    }


# ─── Distiller：增量对话提炼（学习系统 P1，慢速通道） ────

# 偏好五维（与 preference_learner.PREFERENCE_DIMENSIONS 键保持一致）
PREFERENCE_DIMENSIONS = ("detail_level", "tone_style", "depth", "interactivity", "emotional")

DISTILL_PROMPT = (
    "你是一个记忆提炼助手。以下是「她」和用户最近的一段对话，以及她已经记住的事实清单。\n"
    "请只提炼**新出现的**、清单里没有的信息，分三类：\n"
    "- facts: 关于用户的长期事实（喜好、习惯、经历、关系、个人情况）\n"
    "- patterns: 跨多轮才看得出的模式（如\"最近连续熬夜\"\"每周五都加班\"）\n"
    "- preferences: 用户对她回复方式/语气/长度的偏好倾向\n"
    "- gaps: 用户问了、但她明确表示不知道/答不上来/答非所问的话题（她的知识空白，她想多了解的领域）\n\n"
    "要求：\n"
    "1. 忽略闲聊、客气话、一次性临时信息\n"
    "2. 每条附 evidence_msg_ids（支撑该结论的消息编号列表）\n"
    "3. 与已知事实重复或仅措辞不同的，不要输出\n"
    "4. preferences 每条必须给出 dimension（五选一：detail_level 详略 / tone_style 语气冷暖 / "
    "depth 话题深度 / interactivity 互动频率 / emotional 情感浓度）和 direction（+1 加强 / -1 减弱）\n"
    "5. gaps 的 topic 要具体到可提问的主题（如\"用户的工作内容\"，而不是\"不知道\"）；"
    "times 填该话题在本次对话里被问到的次数（用户重复问同一件事也算多次）\n"
    "6. 没有新内容，对应数组返回空\n\n"
    "严格输出 JSON，不要输出其他内容：\n"
    '{{"facts": [{{"fact": "...", "category": "preference/experience/relationship/habit/personal", "evidence_msg_ids": [1]}}],\n'
    ' "patterns": [{{"fact": "...", "evidence_msg_ids": [1, 2]}}],\n'
    ' "preferences": [{{"preference": "...", "dimension": "detail_level", "direction": 1, "evidence_msg_ids": [3]}}],\n'
    ' "gaps": [{{"topic": "...", "times": 1, "evidence_msg_ids": [2]}}]}}\n\n'
    "已知事实清单：\n{known_facts}\n\n"
    "对话记录：\n{conversation}"
)


def distill_session(messages: list[dict], known_facts: list[str], model: str = None) -> dict:
    """增量提炼一段对话。messages 需含 id/role/content。
    返回 {"facts": [...], "patterns": [...], "preferences": [...]}，失败返回三组空数组。"""
    empty = {"facts": [], "patterns": [], "preferences": [], "gaps": []}
    if not messages:
        return empty
    convo_lines = []
    valid_ids = set()
    for m in messages:
        role = "用户" if m.get("role") == "user" else "她"
        convo_lines.append(f"[#{m.get('id')}] {role}: {m.get('content', '')}")
        valid_ids.add(m.get("id"))
    known_text = "\n".join(f"- {f}" for f in known_facts) if known_facts else "（暂无）"
    prompt = DISTILL_PROMPT.format(known_facts=known_text, conversation="\n".join(convo_lines))
    result = chat_once([{"role": "user", "content": prompt}], model=model, temperature=0.1).strip()
    match = re.search(r'\{.*\}', result, re.DOTALL)
    if not match:
        return empty
    try:
        data = json.loads(match.group())
    except json.JSONDecodeError:
        return empty
    if not isinstance(data, dict):
        return empty

    def _clean(items, key):
        out = []
        if not isinstance(items, list):
            return out
        for item in items:
            if not isinstance(item, dict) or not item.get(key):
                continue
            ev = item.get("evidence_msg_ids") or []
            ev = [i for i in ev if isinstance(i, int) and i in valid_ids]
            entry = {key: str(item[key]).strip(), "evidence_msg_ids": ev}
            if key == "fact" and item.get("category"):
                entry["category"] = str(item["category"])
            if key == "topic":
                try:
                    entry["times"] = max(1, min(5, int(item.get("times", 1))))
                except (TypeError, ValueError):
                    entry["times"] = 1
            if key == "preference":
                dim = str(item.get("dimension", "")).strip()
                if dim not in PREFERENCE_DIMENSIONS:
                    continue  # 维度不合法的偏好直接丢弃
                entry["dimension"] = dim
                try:
                    entry["direction"] = 1 if int(item.get("direction", 0)) >= 0 else -1
                except (TypeError, ValueError):
                    entry["direction"] = 1
            out.append(entry)
        return out

    return {
        "facts": _clean(data.get("facts"), "fact"),
        "patterns": _clean(data.get("patterns"), "fact"),
        "preferences": _clean(data.get("preferences"), "preference"),
        "gaps": _clean(data.get("gaps"), "topic"),
    }


# ─── SkillReflector：技能执行复盘（学习系统 P2） ────────

REFLECT_PROMPT = (
    "你是一个技能复盘助手。「她」刚执行完一次技能，请根据执行记录提炼一条可复用的技巧。\n\n"
    "技能：{skill_name}\n"
    "执行结果：{success}\n"
    "自评置信度：{confidence}\n"
    "迭代次数：{iterations}（修正 {refine_count} 次）\n"
    "耗时：{duration:.1f} 秒\n"
    "出错信息：{error}\n"
    "历史技巧（不要重复）：\n{known_tips}\n\n"
    "要求：\n"
    "1. 只输出真正可复用的经验（什么情况该怎么做/避免什么），空话套话不要\n"
    "2. 失败或多次迭代才成功的执行更值得复盘；一帆风顺且耗时短的可以没有新技巧\n"
    "3. 与历史技巧语义重复的不要输出\n"
    "4. 最多输出 1 条；没有值得沉淀的就返回空数组\n\n"
    "严格输出 JSON，不要输出其他内容：\n"
    '{{"tips": [{{"situation": "什么情况下适用", "tip": "具体技巧", "confidence": 0.0}}]}}'
)


def reflect_execution(skill_name: str, success: bool, confidence: float,
                      iterations: int, refine_count: int, duration: float,
                      error: str = "", known_tips: list[str] = None,
                      model: str = None) -> list[dict]:
    """复盘一次技能执行，返回 [{"situation","tip","confidence"}]，失败或无收获返回 []。"""
    known_text = "\n".join(f"- {t}" for t in (known_tips or [])) or "（暂无）"
    prompt = REFLECT_PROMPT.format(
        skill_name=skill_name,
        success="成功" if success else "失败",
        confidence=f"{confidence:.2f}",
        iterations=iterations,
        refine_count=refine_count,
        duration=duration or 0.0,
        error=(error or "无")[:300],
        known_tips=known_text,
    )
    try:
        result = chat_once([{"role": "user", "content": prompt}],
                           model=model, temperature=0.1).strip()
    except Exception:
        return []
    match = re.search(r'\{.*\}', result, re.DOTALL)
    if not match:
        return []
    try:
        data = json.loads(match.group())
    except json.JSONDecodeError:
        return []
    tips = data.get("tips")
    if not isinstance(tips, list):
        return []
    out = []
    for item in tips[:1]:  # 最多 1 条
        if not isinstance(item, dict) or not item.get("tip"):
            continue
        try:
            conf = max(0.0, min(1.0, float(item.get("confidence", 0.5))))
        except (TypeError, ValueError):
            conf = 0.5
        out.append({
            "situation": str(item.get("situation", "")).strip()[:200],
            "tip": str(item["tip"]).strip()[:500],
            "confidence": conf,
        })
    return out


LOW_SCORE_REFLECT_PROMPT = (
    "你是一个技能复盘助手。以下是一条已经人工确认存在明确缺陷的低分回复，"
    "请提炼一条以后执行同类任务时可复用的技巧。\n\n"
    "技能：{skill}\n"
    "用户请求：{user_msg}\n"
    "最终回复：{reply}\n"
    "技能参考产出：{reference}\n"
    "已确认的问题：{issues}\n"
    "判分反馈：{feedback}\n"
    "历史技巧（不要重复）：\n{known_tips}\n\n"
    "要求：\n"
    "1. 只根据上述明确缺陷提炼技巧，不根据分数、耗时或迭代次数推测原因\n"
    "2. 技巧必须可在下次执行时操作，不能只复述本次失败或描述样本现象\n"
    "3. 不提出修改 judge、阈值或提示词评审规则的建议\n"
    "4. 与历史技巧语义重复的不要输出；证据不足或属于判分争议时返回空数组\n"
    "5. 不把本样本的 URL、引用编号或专有名词写成可复用规则\n"
    "6. 不得建议猜测未核实的 URL 或页面路径；来源只能来自当次实际检索资料\n"
    "7. 最多输出 1 条\n\n"
    "严格输出 JSON，不要输出其他内容："
    '{{"tips": [{{"situation": "适用场景", "tip": "具体可执行技巧", "confidence": 0.0}}]}}'
)


def reflect_low_score_review(review: dict, known_tips: list[str] = None,
                             model: str = None) -> list[dict]:
    """从人工确认的低分 review payload 提炼候选技巧；不处理争议判定。"""
    known_text = "\n".join(f"- {t}" for t in (known_tips or [])) or "（暂无）"
    issues = review.get("issues") or []
    if isinstance(issues, list):
        issues = "\n".join(f"- {issue}" for issue in issues)
    prompt = LOW_SCORE_REFLECT_PROMPT.format(
        skill=review.get("skill") or "unknown",
        user_msg=str(review.get("user_msg") or "")[:600],
        reply=str(review.get("reply") or "")[:1600],
        reference=str(review.get("reference") or "")[:1800],
        issues=str(issues or "无")[:1000],
        feedback=str(review.get("feedback") or "")[:600],
        known_tips=known_text,
    )
    try:
        result = chat_once([{"role": "user", "content": prompt}],
                           model=model, temperature=0.1).strip()
    except Exception:
        return []
    match = re.search(r'\{.*\}', result, re.DOTALL)
    if not match:
        return []
    try:
        data = json.loads(match.group())
    except json.JSONDecodeError:
        return []
    tips = data.get("tips")
    if not isinstance(tips, list):
        return []
    out = []
    for item in tips[:1]:
        if not isinstance(item, dict) or not item.get("tip"):
            continue
        try:
            conf = max(0.0, min(1.0, float(item.get("confidence", 0.5))))
        except (TypeError, ValueError):
            conf = 0.5
        out.append({
            "situation": str(item.get("situation", "")).strip()[:200],
            "tip": str(item["tip"]).strip()[:500],
            "confidence": conf,
        })
    return out
