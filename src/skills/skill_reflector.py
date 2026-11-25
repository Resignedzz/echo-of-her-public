"""
SkillReflector — 技能执行复盘（学习系统 P2）

每次技能执行完成后，用 LLM 复盘出可复用技巧，按 skill.tips 授权级别分流：
- L0/L1：直接生效（status=active）并写学习日志
- L2/未授权：存 draft 并进 review_queue 等用户确认
"""
import asyncio
import logging

from .. import db
from ..llm import reflect_execution

log = logging.getLogger(__name__)

# 测试/验收批次不参与复盘：避免脚本对话继续生成 tip 污染技能 prompt
TEST_SID_PREFIXES = ("replay-", "m2-", "m2b-", "m4-", "m5-", "p2-live-")


def is_production_session(sid: str) -> bool:
    """真实用户会话；replay / m2 / m2b / m4 / m5 / p2-live 等验收批次返回 False。"""
    return not (sid or "").strip().startswith(TEST_SID_PREFIXES)


def should_reflect(sid: str) -> bool:
    """真实用户会话才复盘；验收批次直接跳过。"""
    return is_production_session(sid)


def reflect_after_execution(skill_name: str, success: bool, confidence: float,
                            iterations: int, refine_count: int, duration: float,
                            error: str = "", sid: str = "") -> None:
    """同步复盘入口（在后台线程里跑）。永不抛异常。"""
    if not should_reflect(sid):
        log.info(f"[SkillReflector] 跳过测试会话复盘: {sid}")
        return
    try:
        known = [r["tip"] for r in db.skill_tips_list(skill=skill_name, limit=20)]
        tips = reflect_execution(
            skill_name, success, confidence, iterations, refine_count,
            duration, error, known_tips=known,
        )
        if not tips:
            return
        level = db.grants_get("skill.tips")
        for t in tips:
            if level in ("L0", "L1"):
                tid = db.skill_tips_save(
                    skill_name, t["situation"], t["tip"], t["confidence"],
                    status="active",
                )
                db.learning_journal_save(
                    None, "reflect", "skill.tips", skill_name,
                    f"[{skill_name}] 技巧已生效: {t['tip'][:80]}", 1,
                )
                log.info(f"[SkillReflector] {skill_name} 技巧生效 #{tid}: {t['tip'][:60]}")
            else:
                tid = db.skill_tips_save(
                    skill_name, t["situation"], t["tip"], t["confidence"],
                    status="draft",
                )
                db.review_queue_add(None, "skill_tip", {
                    "tip_id": tid,
                    "skill": skill_name,
                    "situation": t["situation"],
                    "tip": t["tip"],
                    "confidence": t["confidence"],
                })
                db.learning_journal_save(
                    None, "reflect", "skill.tips", skill_name,
                    f"[{skill_name}] 技巧待确认: {t['tip'][:80]}", 1,
                )
                log.info(f"[SkillReflector] {skill_name} 技巧待确认 #{tid}")
    except Exception as e:
        log.warning(f"[SkillReflector] 复盘失败（已忽略）: {e}")


def schedule_reflection(skill_name: str, success: bool, confidence: float,
                        iterations: int, refine_count: int, duration: float,
                        error: str = "", sid: str = "") -> None:
    """在事件循环里以后台任务方式触发复盘；无事件循环则跳过。"""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    task = loop.create_task(asyncio.to_thread(
        reflect_after_execution, skill_name, success, confidence,
        iterations, refine_count, duration, error, sid,
    ))
    task.add_done_callback(lambda t: t.exception() if not t.cancelled() else None)
