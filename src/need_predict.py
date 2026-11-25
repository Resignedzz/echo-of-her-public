"""M4「比用户更早察觉状态」：在用户开口前预测他更需要建议还是陪伴，下一句再对照。

口径（与规划一致）：
- 只做观测，不改变回复、不改路由、不主动发消息；
- 预测发生在每轮回复结束时，针对"下一句"；下一句到来时立即归因；
- v2 口径把中性陈述单列为 neutral，不再把"嗯嗯/晚安/陈述日常"都塞进 unknown；
- 受控测试会话（replay-/m2-/m2b-/m4-/m5-/p2-live-）写入 production=0，不进入指标；
- 旧 v1 数据保留审计，但指标只统计 label_version>=2 的行。

当前是规则基线，不是最终形态：先积累"预测-实际"对照，再决定是否值得升级。
"""
from __future__ import annotations

import logging
import time

from . import db
from .skills.skill_reflector import is_production_session

log = logging.getLogger(__name__)

LABEL_VERSION = 2
LABELS = ("advice", "company", "neutral")

# 情绪/陪伴型信号：出现即优先判为陪伴（即使句子里也有任务词）
COMPANY_CUES = (
    "好累", "累死", "好烦", "烦死", "难过", "想哭", "委屈", "心疼", "难受",
    "压力", "焦虑", "失眠", "睡不着", "孤单", "寂寞", "崩溃", "害怕", "不开心",
    "想你", "陪我", "抱抱", "在吗", "晚安", "早安", "哈哈", "嘿嘿", "呜呜",
    "不想动", "没意思", "算了", "听我说",
)
# 任务/建议型信号
ADVICE_CUES = (
    "帮我", "给我", "替我", "怎么", "如何", "为什么", "该不该", "要不要",
    "建议", "推荐", "查一下", "查查", "搜一下", "是什么", "什么是", "怎么办",
    "教我", "告诉我", "能不能", "可以帮", "有没有", "分析", "对比",
)


def classify_need(message: str) -> str:
    """把一句话归到 advice / company / neutral；只有空串才是 unknown。"""
    msg = (message or "").strip()
    if not msg:
        return "unknown"
    if any(c in msg for c in COMPANY_CUES):
        return "company"
    if any(c in msg for c in ADVICE_CUES):
        return "advice"
    return "neutral"


def _recent_user_needs(sid: str, limit: int = 6) -> list[str]:
    msgs = db.messages_load_recent(sid, limit=limit * 3)
    needs = [classify_need(m.get("content", "")) for m in msgs if m.get("role") == "user"]
    return needs[-limit:]


def predict_next_need(sid: str, turn_id: str, hour: int | None = None) -> dict | None:
    """在回复结束时预测下一句更可能是建议还是陪伴。返回写入的预测或 None。"""
    try:
        if db.need_prediction_pending(sid):
            return None  # 上一轮预测还没等到下一句，不重复写
        needs = _recent_user_needs(sid)
        if not needs:
            return None

        # 最近一句权重更高：同一需求往往连续出现；中性句不算需求信号，不额外加权
        weights = [1.0] * len(needs)
        if needs[-1] != "neutral":
            weights[-1] = 2.0
        scores = {label: 0.0 for label in LABELS}
        for w, n in zip(weights, needs):
            if n in scores:
                scores[n] += w
        h = time.localtime().tm_hour if hour is None else hour

        ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
        need, best = ranked[0]
        second = ranked[1][1]
        if best > second:
            margin = best - second
            confidence = round(min(0.75, 0.45 + 0.05 * margin), 2)
            if need == "neutral" and (h >= 23 or h < 6):
                need, confidence = "company", 0.5
                basis = "深夜且最近以中性陈述为主，按陪伴场景优先"
            else:
                label_cn = {"advice": "任务/建议型", "company": "情绪/陪伴型", "neutral": "中性陈述"}[need]
                basis = (f"最近 {len(needs)} 句加权后以{label_cn}为主"
                         f"（{scores['advice']:.0f}:{scores['company']:.0f}:{scores['neutral']:.0f}）")
        elif h >= 23 or h < 6:
            need, confidence, basis = "company", 0.55, "深夜且信号均衡，按陪伴场景优先"
        else:
            need, confidence, basis = "neutral", 0.4, "信号均衡，按中性延续"

        pid = db.need_prediction_add(
            sid, turn_id, need, confidence, basis,
            production=is_production_session(sid),
            label_version=LABEL_VERSION,
        )
        return {"id": pid, "need": need, "confidence": confidence, "basis": basis}
    except Exception as e:
        log.warning(f"[need] 预测失败（已忽略）: {e}")
        return None


def resolve_pending(sid: str, message: str, turn_id: str) -> dict | None:
    """下一句到来时，把上一轮预测与实际需求对照落库。"""
    try:
        pending = db.need_prediction_pending(sid)
        if not pending:
            return None
        actual = classify_need(message)
        row = db.need_prediction_resolve(pending["id"], actual, turn_id)
        if row:
            log.info(
                f"[need] 预测 {row['predicted']} / 实际 {actual} "
                f"→ {'命中' if row['matched'] == 1 else ('无法判定' if row['matched'] is None else '未命中')}"
            )
        return row
    except Exception as e:
        log.warning(f"[need] 对照失败（已忽略）: {e}")
        return None


def metrics(days: int = 7) -> dict:
    """v2 口径的预测-实际指标（默认只统计真实会话）。"""
    rows = db.need_prediction_rows_since(time.time() - days * 86400)
    total = len(rows)
    resolved = [r for r in rows if r.get("actual")]
    unknown = sum(1 for r in resolved if r.get("actual") == "unknown")
    evaluable = [r for r in resolved if r.get("actual") in LABELS]
    hits = sum(1 for r in evaluable if r.get("matched") == 1)
    # 二分类子集：只保留"预测建议/陪伴 + 实际建议/陪伴"的对照
    binary = [r for r in evaluable
              if r["predicted"] in ("advice", "company")
              and r["actual"] in ("advice", "company")]
    binary_hits = sum(1 for r in binary if r.get("matched") == 1)
    pred_dist = {label: sum(1 for r in rows if r.get("predicted") == label) for label in LABELS}
    actual_dist = {label: sum(1 for r in resolved if r.get("actual") == label) for label in LABELS}
    return {
        "days": days,
        "total": total,
        "resolved": len(resolved),
        "unknown": unknown,
        "evaluable": len(evaluable),
        "hits": hits,
        "accuracy": round(hits / len(evaluable), 3) if evaluable else None,
        "binary_evaluable": len(binary),
        "binary_hits": binary_hits,
        "binary_accuracy": round(binary_hits / len(binary), 3) if binary else None,
        "predicted": pred_dist,
        "actual": actual_dist,
        "company_share": round(pred_dist["company"] / total, 3) if total else None,
    }
