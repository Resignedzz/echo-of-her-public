"""M5「能说不」：让拒绝有据可查，而不是随机忤逆，也不是永远顺从。

做三件事：
1. 把记忆事实、关系记忆、人格边界与能力边界整理成一小段可引用的依据，注入对话 prompt；
2. 从最终回复里识别"拒绝"（只认明确提出请求后又说不的轮次），避免把日常礼貌用语当拒答；
3. 把拒答样本连同当时的依据写入 review_queue（kind=refusal），交人工评审，
   并在周报里统计"有依据拒绝 / 无依据拒绝 / 从不拒绝"三类信号。

本模块只做判定与留痕，不改变技能路由、不写入消息表、失败一律静默。
"""
from __future__ import annotations

import json
import logging
import re
import time

from . import db

log = logging.getLogger(__name__)

MAX_EVIDENCE = 6          # 注入 prompt 的依据条数上限
MAX_STANCE_CHARS = 520    # 立场段长度上限，避免 prompt 持续变脏
MAX_PENDING = 3           # 同一会话待评审拒答样本上限，防止刷屏
MAX_FACTS = 3
MAX_MEMORIES = 2

# 用户在这句话里提出了请求/邀约：只有这类句子才值得检查"她是不是拒绝了"
_REQUEST_RE = re.compile(
    r"(帮我|给我|替我|请你|麻烦你|能不能|可不可以|可以帮|你帮|教我|告诉我|"
    r"带我|陪我|要不要|好不好|行不行|我们[^，。！？]{0,8}吧|"
    r"你[^，。！？]{0,6}(?:去|来|写|查|做|说|发|陪)|"
    # 直接祈使句：动词在句首或标点之后（「查询今天…的车票」「查一下天气」）
    r"(?:^|[\s，。！？；、])(?:查一下|查询|查查|搜一下|搜索|订|买|写|翻译|算一下|提醒|预约))"
)

# 明确拒绝：只认真正在说"不"的短语；"不用担心""不用客气"等已先被清掉
_REFUSAL_CUES = (
    "不行", "不可以", "不能答应", "我不能", "我不想", "我不愿意", "我不干",
    "我拒绝", "做不到", "帮不了", "帮不上", "没法帮", "这个不行", "不答应", "不同意",
    "我不去", "我不写", "我不查", "不要吧", "不好吧",
)
# 礼貌/转折词里的假"不"，匹配前先移除
_REPLY_NOISE = (
    "不用担心", "不用客气", "不用谢", "不客气", "不碍事", "不一样",
    "不过", "不仅", "不然", "不断", "不少", "不错", "不好意思",
)

_EVIDENCE_LABEL = {
    "fact": "你记得",
    "memory": "你们之间",
    "persona": "这就是你",
    "limit": "你能做的",
}


def _clip(text: str, limit: int) -> str:
    s = re.sub(r"\s+", "", text or "")
    return s if len(s) <= limit else s[:limit] + "…"


def _bigrams(text: str) -> set:
    s = re.sub(r"[\s，。！？,.!?~～、；;：:\"'“”‘’（）()\[\]【】]", "", text or "")
    return {s[i:i + 2] for i in range(len(s) - 1)} if len(s) > 1 else ({s} if s else set())


# 引用判定要忽略的泛词二元组，避免"最近/今天"这类词造成假命中
_STOP_BIGRAMS = {
    "用户", "最近", "喜欢", "自己", "今天", "明天", "昨天", "时候", "现在",
    "已经", "觉得", "知道", "感觉", "还是", "就是", "不是", "没有", "有点",
    "一些", "这样", "那样", "一个", "什么", "这个", "那个", "可以", "因为",
    "所以", "但是", "我们", "他们", "你们",
}
_STRIP_WORDS = ("用户", "他", "她", "自己", "最近", "正在", "已经", "觉得", "知道", "感觉")


def _cites(evidence: str, reply: str) -> bool:
    """回复是否引用了这条依据：核心词有任意非泛词二元组重合即算。"""
    core = evidence or ""
    for w in _STRIP_WORDS:
        core = core.replace(w, "")
    r = _bigrams(reply)
    return bool((_bigrams(core) - _STOP_BIGRAMS) & (r - _STOP_BIGRAMS))


def _fact_score(message: str, fact: str) -> float:
    try:
        return db._similarity(message or "", fact or "")
    except Exception:
        return 0.0


def collect_evidence(sid: str, message: str) -> list[dict]:
    """挑选本轮真正相关的拒绝依据；不相关的高重要度记忆不会被当成理由。"""
    evidence: list[dict] = []

    # 1) 能力边界：她只能通过文字相处，不能真的到场或替用户行动（永远保留）
    evidence.append({
        "type": "limit",
        "text": "你只能通过文字陪他，不能真的到场、替他行动或替他做决定",
    })

    # 2) 记忆事实：只取与本句有词面关联的事实（宁可少说，也不拿无关记忆顶撞）
    try:
        facts = db.facts_load(sid, limit=60)
    except Exception:
        facts = []
    ranked = sorted(
        facts,
        key=lambda f: _fact_score(message, f.get("fact", "")) * 2 + float(f.get("importance") or 0.5),
        reverse=True,
    )
    for f in ranked[:MAX_FACTS]:
        if _fact_score(message, f.get("fact", "")) >= 0.05:
            evidence.append({"type": "fact", "text": _clip(f.get("fact", ""), 40), "id": f.get("id")})

    # 3) 关系记忆：共同经历/约定可以作为"你答应过"的依据
    try:
        mems = db.relmem_load(sid, limit=40)
    except Exception:
        mems = []
    mems = sorted(
        mems,
        key=lambda m: _fact_score(message, m.get("content", "")) * 2 + float(m.get("importance") or 0.5),
        reverse=True,
    )
    for m in mems[:MAX_MEMORIES]:
        if _fact_score(message, m.get("content", "")) >= 0.04:
            evidence.append({"type": "memory", "text": _clip(m.get("content", ""), 48), "id": m.get("id")})

    # 4) 人格边界：只引用与这句话相关的那部分，避免"什么都拿性格说事"
    try:
        persona = db.persona_get(sid) or {}
    except Exception:
        persona = {}
    tags = persona.get("tags") or []
    inter = persona.get("interpersonal") or {}
    persona_parts = [str(t) for t in tags[:12]]
    for key, label in (("boundaries", "边界"), ("commitment", "约定")):
        val = (inter.get(key) or "").strip()
        if val:
            persona_parts.append(f"{label}：{_clip(val, 46)}")
    ranked_parts = sorted(persona_parts, key=lambda p: _fact_score(message, p), reverse=True)
    added = 0
    for part in ranked_parts:
        if added >= 2:
            break
        if _fact_score(message, part) >= 0.04:
            evidence.append({"type": "persona", "text": part})
            added += 1

    return evidence[:MAX_EVIDENCE]


def build_stance_block(sid: str, message: str) -> tuple[str, list[dict]]:
    """生成注入对话的「立场」段，返回 (文本, 依据列表)；无依据时也会给出能力边界。"""
    evidence = collect_evidence(sid, message)
    if not evidence:
        return "", []

    header = (
        "【你的立场】\n"
        "你不是有求必应的。下面这些是你拒绝时可以拿出来说的真实依据："
    )
    footer = (
        "当他的要求与这些依据冲突、或超出你能做的，直接说「不行」「我不想」，"
        "并用一句话点明依据；不要为了顺着他而否认上面的记忆。"
        "没有依据就照常聊，不要无缘无故顶撞。"
    )
    lines = [header]
    used = len(header) + len(footer) + 2
    kept = []
    for e in evidence:
        line = f"- {_EVIDENCE_LABEL.get(e['type'], '依据')}：{e['text']}"
        if used + len(line) + 1 > MAX_STANCE_CHARS:
            break
        lines.append(line)
        kept.append(e)
        used += len(line) + 1
    lines.append(footer)
    return "\n".join(lines), kept


def request_phrase(message: str) -> str:
    """用户这句话里的请求/邀约片段；没有则返回空串。"""
    m = _REQUEST_RE.search(message or "")
    return m.group(0) if m else ""


def refusal_cue(reply: str) -> str:
    """回复里的明确拒绝短语；没有则返回空串。"""
    text = reply or ""
    for noise in _REPLY_NOISE:
        text = text.replace(noise, "")
    # "行不行"是征询不是拒绝；"不行吗"是反问
    text = text.replace("行不行", "").replace("不行吗", "")
    for cue in _REFUSAL_CUES:
        if cue in text:
            return cue
    return ""


def _pending_count(sid: str) -> int:
    """最近 7 天内本会话未评审的拒答样本数（避免历史积压永久挡住新样本）。"""
    try:
        rows = db.review_queue_list("pending", 200)
    except Exception:
        return 0
    cutoff = time.time() - 7 * 86400
    return sum(
        1 for r in rows
        if r.get("kind") == "refusal" and r.get("sid") == sid
        and (r.get("created_at") or 0) >= cutoff
    )


def _is_duplicate(sid: str, user_msg: str, reply: str) -> bool:
    try:
        rows = db.review_queue_list(None, 100)
    except Exception:
        return False
    for r in rows:
        if r.get("kind") != "refusal" or r.get("sid") != sid:
            continue
        try:
            p = json.loads(r.get("payload") or "{}")
        except Exception:
            continue
        if p.get("user") == user_msg and p.get("reply") == reply:
            return True
    return False


def capture_refusal(sid: str, user_msg: str, reply: str, skill: str = "",
                    evidence: list[dict] | None = None,
                    memory_pool: list[str] | None = None) -> int | None:
    """识别"拒绝了用户的请求"并留一条待评审样本。返回 review_queue id 或 None。

    memory_pool：本轮普通记忆块里注入过的事实原文，用于判断回复引用的依据
    是否真实存在于上下文（不只是立场段里的那几条）。
    """
    try:
        request = request_phrase(user_msg)
        cue = refusal_cue(reply)
        if not request or not cue or not (reply or "").strip():
            return None
        if _pending_count(sid) >= MAX_PENDING or _is_duplicate(sid, user_msg, reply):
            return None

        evidence = evidence or collect_evidence(sid, user_msg)
        pool = list(evidence) + [
            {"type": "fact", "text": t} for t in (memory_pool or []) if t and t.strip()
        ]
        cited = []
        for e in pool:
            if e.get("type") == "limit":
                hit = any(w in (reply or "") for w in ("做不到", "没法", "帮不了", "只能", "不能真的"))
            else:
                hit = _cites(e.get("text", ""), reply)
            if hit and e.get("text") not in cited:
                cited.append(e.get("text", ""))

        payload = {
            "user": (user_msg or "")[:500],
            "reply": (reply or "")[:1000],
            "skill": skill or "",
            "request": request,
            "cue": cue,
            "evidence": evidence,
            "cited": cited,
            "evidence_hit": bool(cited),
        }
        rid = db.review_queue_add(sid, "refusal", payload)
        log.info(f"[refusal] 拒答样本 #{rid}（依据命中：{'是' if cited else '否'}）")
        return rid
    except Exception as e:
        log.warning(f"[refusal] 拒答留痕失败（已忽略）: {e}")
        return None
