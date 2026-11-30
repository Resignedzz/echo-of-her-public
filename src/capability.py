"""能力清单（D）：把她「会什么 / 缺什么 / 缺的能不能拿到」写成可审阅的声明。

做四件事：
1. 内置一份能力清单：现在能做的、还缺的、授权也解决不了的现实限制；
2. 把清单里与当前请求相关的一段注入 prompt，让她先说自己能帮到哪一步，
   再说明缺哪项能力、要不要去申请，而不是一句「帮不上」就结束；
3. 识别"能力型拒绝"（用户提出请求 + 她说做不到/帮不上），写一条
   review_queue(kind=capability_request)，等她本人确认；
4. 批准后把能力标记为已授权，并让她去补相关知识；高风险能力只记录，
   不自动接入账号、支付或现实行动。

本模块只做声明、识别与授权流转，不生成代码、不调用未接入的外部服务。
"""
from __future__ import annotations

import json
import logging
import time

from . import db, refusal

log = logging.getLogger(__name__)

# 内置能力清单：keywords 只用于把用户请求匹配到某项能力，不落库
CATALOG = (
    {
        "name": "research.web",
        "display_name": "联网查公开资料",
        "category": "info",
        "description": "搜索公开信息、百科与新闻，整理成回答",
        "provides": "公开资料、常识、新闻、来源链接",
        "limits": "不保证实时库存或余票，不登录需要账号的站点，不代下单",
        "data_source": "serpapi/wikipedia/local_kb",
        "risk": "low",
        "status": "available",
        "keywords": ("查", "搜", "资料", "新闻", "是什么", "怎么", "为什么", "票价", "时刻"),
    },
    {
        "name": "writing.draft",
        "display_name": "写作整理",
        "category": "action",
        "description": "写文章、邮件、文案，整理成长文",
        "provides": "成稿、摘要、改写",
        "limits": "没有的事实不会凭空编造",
        "data_source": "local",
        "risk": "low",
        "status": "available",
        "keywords": ("写", "总结", "整理", "文案", "邮件", "翻译"),
    },
    {
        "name": "coding.python",
        "display_name": "代码与计算",
        "category": "action",
        "description": "写 Python、做计算与数据处理",
        "provides": "代码、计算、数据分析",
        "limits": "不执行危险系统命令，不读取本机敏感文件",
        "data_source": "local",
        "risk": "medium",
        "status": "available",
        "keywords": ("代码", "函数", "脚本", "计算", "算法", "报错"),
    },
    {
        "name": "memory.recall",
        "display_name": "记住你们的事",
        "category": "info",
        "description": "记住偏好、共同经历与约定",
        "provides": "偏好、经历、约定",
        "limits": "只记她实际听过或学过的事",
        "data_source": "local_db",
        "risk": "low",
        "status": "available",
        "keywords": ("记得", "上次", "之前", "我说过"),
    },
    {
        "name": "expression.action",
        "display_name": "学新动作",
        "category": "expression",
        "description": "生成可预览的肢体动作",
        "provides": "桌面形象的动作",
        "limits": "只作用于屏幕形象，不作用于现实",
        "data_source": "local",
        "risk": "low",
        "status": "available",
        "keywords": ("动作", "手势", "比心", "跳舞"),
    },
    {
        "name": "ticket.realtime",
        "display_name": "票务信息查询",
        "category": "info",
        "description": "查车次、票价、时刻与购票规则（公开资料）",
        "provides": "公开线路、票价区间与购票入口；接入实时数据源后才有余票",
        "limits": "没有实时余票，只能查公开资料与购票规则，不代下单",
        "data_source": "public_web",
        "risk": "medium",
        "status": "missing",
        "manifest": {
            "adapter": "ticket_public_info",
            "data_source": "public_web",
            "auth": "none",
            "rate_limit": 6,
            "timeout": 20.0,
            "realtime": False,
            "disclosure": "这是公开资料检索，不是实时余票；购票请走官方渠道",
        },
        "keywords": ("票", "车票", "火车票", "高铁票", "飞机票", "余票", "车次", "高铁", "火车", "机票", "航班", "票价", "时刻"),
    },
    {
        "name": "booking.purchase",
        "display_name": "代订与代付",
        "category": "action",
        "description": "代为下单、预约、付款",
        "provides": "代订（接入账号授权后）",
        "limits": "涉及账号与支付，必须逐次确认，当前未接入",
        "data_source": "none",
        "risk": "high",
        "status": "missing",
        "manifest": {
            "adapter": "",
            "data_source": "none",
            "auth": "user_key",
            "rate_limit": 3,
            "timeout": 15.0,
            "realtime": False,
            "disclosure": "需要接入票务账号并逐次确认，当前未接入",
        },
        "keywords": ("订", "买", "预约", "下单", "支付", "付款", "转账", "挂号", "打车", "外卖"),
    },
    {
        "name": "presence.physical",
        "display_name": "真的到场",
        "category": "presence",
        "description": "到你身边、替你做事",
        "provides": "无（只能通过文字与形象陪伴）",
        "limits": "现实限制，授权也解决不了",
        "data_source": "none",
        "risk": "high",
        "status": "blocked",
        "manifest": {
            "adapter": "",
            "data_source": "none",
            "auth": "none",
            "rate_limit": 0,
            "timeout": 0,
            "realtime": False,
            "disclosure": "现实限制，无法通过授权获得",
        },
        "keywords": ("来我家", "到我", "见面", "当面", "现场", "陪我出去"),
    },
)

STATUS_ORDER = {"available": 0, "granted": 1, "pending": 2, "missing": 3, "blocked": 4, "disabled": 5}

# 回复里明确表示"这件事不在我能力范围内"
_CAP_REPLY_CUES = (
    "做不到", "帮不了", "帮不上", "没法", "查不了", "查不到", "订不了", "买不了",
    "没有权限", "不能直接", "只能", "得你自己", "你自己来", "不能真的",
)
# 即使没命中 refusal_cue，这些也算能力型拒绝（比"不行"更具体）
_STRONG_CAP_CUES = ("查不了", "查不到", "订不了", "买不了", "没有权限", "帮不上")

MAX_PROMPT_CHARS = 640


def _parse_manifest(raw) -> dict:
    if isinstance(raw, dict):
        return raw
    try:
        data = json.loads(raw or "{}")
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def list_capabilities(sid: str = "") -> list[dict]:
    """内置清单 + 该会话的个人状态；同名个人行覆盖内置行。"""
    merged: dict[str, dict] = {}
    for c in CATALOG:
        item = {k: v for k, v in c.items() if k != "keywords"}
        item["builtin"] = 1
        merged[c["name"]] = item
    for row in db.capability_rows(sid or ""):
        name = row.get("name") or ""
        if not name:
            continue
        item = dict(merged.get(name, {}))
        base_manifest = item.get("manifest") if isinstance(item.get("manifest"), dict) else {}
        item.update({
            k: v for k, v in row.items()
            if k not in ("manifest", "id", "sid", "created_at", "updated_at")
            and v not in (None, "")
        })
        item["status"] = row.get("status") or item.get("status", "missing")
        stored = _parse_manifest(row.get("manifest"))
        merged_manifest = dict(base_manifest)
        merged_manifest.update(stored)
        # 适配器属于代码实现，旧数据里存过的 adapter 不覆盖新实现
        if base_manifest.get("adapter"):
            merged_manifest["adapter"] = base_manifest["adapter"]
        item["manifest"] = merged_manifest
        merged[name] = item
    return sorted(
        merged.values(),
        key=lambda x: (STATUS_ORDER.get(x.get("status"), 9), x.get("name", "")),
    )


def get_capability(name: str, sid: str = "") -> dict | None:
    for c in list_capabilities(sid):
        if c.get("name") == name:
            return c
    return None


def _catalog_entry(name: str) -> dict:
    for c in CATALOG:
        if c["name"] == name:
            return c
    return {}


def keywords_for(name: str) -> tuple[str, ...]:
    """某项能力的匹配关键词；未登记的能力返回空。"""
    return tuple(_catalog_entry(name).get("keywords", ()))


def detect_gap(message: str, reply: str, sid: str = "") -> dict | None:
    """判断这轮是不是"她因为缺能力而拒绝了请求"，命中则返回对应能力。"""
    try:
        if not refusal.request_phrase(message):
            return None
        if not (refusal.refusal_cue(reply) or any(w in (reply or "") for w in _STRONG_CAP_CUES)):
            return None
        if not any(w in (reply or "") for w in _CAP_REPLY_CUES):
            return None

        best, best_hits = None, 0
        for cap in list_capabilities(sid):
            if cap.get("status") != "missing":
                continue
            keywords = _catalog_entry(cap.get("name", "")).get("keywords", ())
            hits = sum(1 for k in keywords if k and k in (message or ""))
            if hits > best_hits:
                best, best_hits = cap, hits
        return best if best_hits else None
    except Exception as e:
        log.warning(f"[capability] 缺口识别失败（已忽略）: {e}")
        return None


def _pending_exists(sid: str, name: str) -> bool:
    try:
        for r in db.review_queue_list("pending", 200):
            if r.get("kind") != "capability_request" or r.get("sid") != sid:
                continue
            try:
                p = json.loads(r.get("payload") or "{}")
            except Exception:
                continue
            if p.get("capability") == name:
                return True
    except Exception:
        pass
    return False


def _recently_rejected(sid: str, name: str, days: int = 7) -> bool:
    """拒绝过的能力一周内不重复申请，避免每轮都弹同一条。"""
    try:
        rows = db.review_queue_list(None, 200)
    except Exception:
        return False
    cutoff = time.time() - days * 86400
    for r in rows:
        if (r.get("kind") != "capability_request" or r.get("sid") != sid
                or r.get("status") != "rejected" or (r.get("created_at") or 0) < cutoff):
            continue
        try:
            p = json.loads(r.get("payload") or "{}")
        except Exception:
            continue
        if p.get("capability") == name:
            return True
    return False


def capture_request(sid: str, user_msg: str, reply: str, skill: str = "") -> int | None:
    """能力型拒绝 → 写一条待确认的能力申请。返回 review_queue id 或 None。"""
    try:
        from .skills.skill_reflector import is_production_session
        if not is_production_session(sid):
            return None
        cap = detect_gap(user_msg, reply, sid)
        if not cap:
            return None
        name = cap["name"]
        if _pending_exists(sid, name) or _recently_rejected(sid, name):
            return None

        db.capability_upsert(
            sid, name,
            display_name=cap.get("display_name", ""),
            category=cap.get("category", "info"),
            description=cap.get("description", ""),
            provides=cap.get("provides", ""),
            limits=cap.get("limits", ""),
            data_source=cap.get("data_source", ""),
            risk=cap.get("risk", "low"),
            status="pending",
            builtin=1,
            manifest=cap.get("manifest") or {},
        )
        payload = {
            "capability": name,
            "display_name": cap.get("display_name", name),
            "category": cap.get("category", "info"),
            "risk": cap.get("risk", "low"),
            "topic": (refusal.request_phrase(user_msg) + " " + (user_msg or "")).strip()[:80],
            "user": (user_msg or "")[:300],
            "reply": (reply or "")[:300],
            "skill": skill or "",
            "proposed": f"申请获取「{cap.get('display_name', name)}」：{cap.get('limits', '')}"[:200],
        }
        rid = db.review_queue_add(sid, "capability_request", payload)
        log.info(f"[capability] 能力申请 #{rid}：{name}")
        return rid
    except Exception as e:
        log.warning(f"[capability] 申请留痕失败（已忽略）: {e}")
        return None


def apply_approved(item: dict) -> dict:
    """批准能力申请：标记已授权，并给出需要补学的话题。

    返回 {"note": 说明, "learn_topic": 需自学的话题或空串}。
    """
    payload = item.get("payload") or {}
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except Exception:
            payload = {}
    sid = item.get("sid") or "default"
    name = payload.get("capability") or ""
    cap = get_capability(name, sid)
    if not cap:
        return {"note": "能力不存在，仅留痕", "learn_topic": ""}

    display = cap.get("display_name") or name
    if cap.get("category") == "presence" or cap.get("name") == "presence.physical":
        db.capability_upsert(sid, name, status="blocked")
        return {
            "note": f"「{display}」受现实限制，授权也无法获得，只能换一种陪伴方式",
            "learn_topic": "",
        }

    db.capability_upsert(sid, name, status="granted")
    try:
        db.knowledge_gaps_add(sid, display, occurrences=1)
    except Exception:
        pass

    if cap.get("risk") == "high":
        note = f"已记录「{display}」授权，但涉及账号或支付，需要接入后逐次确认，暂不自动执行"
        return {"note": note, "learn_topic": ""}
    note = f"已授权获取「{display}」，她先去补相关知识，再按需接入数据源"
    learn_topic = f"{display}：{cap.get('description', '')}".strip("：")
    return {"note": note, "learn_topic": learn_topic}


def mark_rejected(sid: str, name: str) -> None:
    """拒绝后把个人状态退回 missing，允许以后重新申请。"""
    if not name:
        return
    try:
        db.capability_upsert(sid, name, status="missing")
    except Exception:
        pass


def request_capability(sid: str, name: str) -> dict:
    """用户从设置页主动获取某项能力；点击即视为明确授权。

    - 已具备 / 已申请 / 已授权：幂等返回，不重复写；
    - 现实限制：拒绝；
    - 其余：复用 apply_approved（低/中风险触发自学，高风险只记录不自动执行）。
    """
    sid = sid or "default"
    cap = get_capability(name, sid)
    if not cap:
        return {"ok": False, "error": "能力不存在"}
    if cap.get("category") == "presence" or cap.get("status") == "blocked":
        return {"ok": False, "error": "这项受现实限制，授权也无法获得"}
    if cap.get("status") == "available":
        return {"ok": True, "status": "available", "note": "她已经具备这项能力"}
    if cap.get("status") == "granted":
        return {"ok": True, "status": "granted", "note": "已经授权过了"}
    if cap.get("status") == "pending":
        return {"ok": True, "status": "pending", "note": "申请已记录，正在等确认"}

    result = apply_approved({
        "sid": sid,
        "kind": "capability_request",
        "payload": {"capability": name},
    })
    latest = get_capability(name, sid) or {}
    return {
        "ok": True,
        "status": latest.get("status", ""),
        "note": result.get("note", ""),
        "learn_topic": result.get("learn_topic", ""),
    }


def build_capability_block(sid: str = "") -> str:
    """生成注入 prompt 的能力清单段；没有可用/缺失能力时返回空串。"""
    caps = list_capabilities(sid)
    available = [c["display_name"] for c in caps if c.get("status") == "available"]
    granted = [c for c in caps if c.get("status") == "granted"]
    granted_live = [c["display_name"] for c in granted
                    if (c.get("manifest") or {}).get("adapter")]
    granted_prep = [c["display_name"] for c in granted
                    if not (c.get("manifest") or {}).get("adapter")]
    missing = [c["display_name"] for c in caps if c.get("status") == "missing"]
    pending = [c["display_name"] for c in caps if c.get("status") == "pending"]
    blocked = [c["display_name"] for c in caps if c.get("status") == "blocked"]
    if not available and not granted and not missing and not blocked:
        return ""

    lines = ["【你的能力清单】"]
    if available:
        lines.append("- 现在能做：" + "、".join(available[:8]))
    if granted_live:
        lines.append("- 已授权、可直接调用（只读公开资料）：" + "、".join(granted_live[:6]))
    if granted_prep:
        lines.append("- 已授权、还在接数据源：" + "、".join(granted_prep[:6]))
    if missing:
        lines.append("- 还没有、但可以申请：" + "、".join(missing[:8]))
    if pending:
        lines.append("- 已申请、等他确认：" + "、".join(pending[:5]))
    if blocked:
        lines.append("- 授权也做不到：" + "、".join(blocked[:5]))
    lines.append(
        "「还没有」不是你不想帮，是还没接上数据源或权限。遇到这类请求：先说你目前能帮到哪一步，"
        "再说明缺哪项能力，然后问他要不要你去申请；不要只回「帮不上」就结束，"
        "也不要在没有数据源时编造实时结果。"
    )
    lines.append(
        "「已授权、可直接调用」的能力：本轮如果已经附上「参考资料」，必须基于资料回答，"
        "保留边界说明（例如这是公开资料、不是实时余票、不代下单），不要说「查不了」「数据源没通」；"
        "只有本轮没有参考资料时，才可以说明暂时查不到。"
        "「已授权、还在接数据源」的能力还没真正接通，不能声称已经能查到实时结果；"
        "「授权也做不到」的事，坦白说限制，并给一个现在就能做到的替代陪伴，不要承诺申请。"
    )

    text = "\n".join(lines)
    return text if len(text) <= MAX_PROMPT_CHARS else text[:MAX_PROMPT_CHARS] + "…"
