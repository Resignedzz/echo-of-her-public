"""tip 注入追踪 — 把当前 turn 轻量绑定到技能执行上下文。

技能 prompt 在技能内部构建，拿不到 turn_id；这里用 contextvar
在 route_and_run 执行技能期间绑定当前 turn，get_optimized_prompt
读到后把本轮注入的 tip 写入 tip_events（同轮幂等）。
"""
from contextvars import ContextVar

from . import db

_CURRENT = ContextVar("tip_turn", default=None)


def bind_turn(turn_id, sid, skill):
    """绑定当前 turn，返回用于 reset 的 token。"""
    return _CURRENT.set({
        "turn_id": turn_id,
        "sid": sid or "",
        "skill": skill or "",
    })


def reset_turn(token):
    try:
        _CURRENT.reset(token)
    except (ValueError, RuntimeError):
        pass


def current_turn():
    return _CURRENT.get()


def record_injection(skill, tips):
    """记录本轮注入的 tip；无 turn 上下文、技能不匹配或写库失败都静默跳过。"""
    ctx = current_turn()
    if not ctx or ctx.get("skill") != skill:
        return 0
    tip_ids = [t.get("id") for t in tips if t.get("id") is not None]
    try:
        return db.tip_events_save_injected(
            ctx.get("turn_id"), ctx.get("sid", ""), skill, tip_ids,
        )
    except Exception:
        return 0
