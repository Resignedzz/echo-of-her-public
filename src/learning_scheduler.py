"""
Echo of Her — 自主学习调度器（学习系统 P1）

- 静默触发：对话 5 分钟无新消息 → Distiller 增量提炼该会话
- 周期触发：每日 或 累计 50 轮 → Consolidator 记忆去重合并（supersedes 链可撤销）
- 全部后台异步，任何学习失败静默降级为"不学"，绝不影响聊天
"""
import asyncio
import json
import logging
import time

from . import db
from . import llm
from .skills.skill_reflector import is_production_session

log = logging.getLogger(__name__)

SILENCE_SECONDS = 300         # 静默 5 分钟触发增量提炼
CONSOLIDATE_INTERVAL = 86400  # 每日巩固
CONSOLIDATE_TURNS = 50        # 或累计 50 轮触发巩固
MIN_DISTILL_MESSAGES = 4      # 新消息太少不值得提炼
MERGE_SIMILARITY = 0.8        # Consolidator 合并阈值（高于 facts_save 的 0.7，更保守）
TICK_SECONDS = 30
ASK_COOLDOWN_HOURS = 6     # 主动提问冷却：问过一次后 6 小时内不再主动发问
AUTONOMOUS_INTERVAL = 43200   # 自主学习规划间隔：12 小时跑一次
AUTONOMOUS_MAX_TASKS = 3      # 每次自主规划最多生成的学习任务
AUTONOMOUS_FACTS_LIMIT = 40   # 喂给 LLM 的 facts 上限
TIP_DEMOTE_INTERVAL = 21600   # 每 6 小时评估一次坏 tip
TIP_DEMOTE_MIN_INJECTIONS = 5 # 至少真实注入 5 次才评估
TIP_DEMOTE_MIN_OUTCOMES = 3   # 至少 3 次真实结果事件
TIP_DEMOTE_MAX_AVG = 0.2      # 平均分不超过 0.2 视为持续失败


def demote_bad_tips():
    """真实使用中持续失败的 active tip 自动降为 draft（不退休、可人工恢复）。

    只依据真实对话里"注入后被用户否定/重问"的 outcome 事件，
    不读取任何小样本 A/B 分数，也不修改 tip_events 与历史留痕。
    """
    stats = db.tip_health_stats()
    demoted = []
    for row in db.skill_tips_list(status="active", limit=1000):
        s = stats.get(row["id"])
        if not s:
            continue
        if s["injected"] < TIP_DEMOTE_MIN_INJECTIONS or s["outcomes"] < TIP_DEMOTE_MIN_OUTCOMES:
            continue
        if (s["avg_score"] or 0) > TIP_DEMOTE_MAX_AVG:
            continue
        new_conf = max(0.1, (row["confidence"] or 0.5) - 0.2)
        db.skill_tips_demote(row["id"], new_conf)
        db.learning_journal_save(
            None, "converge", "skill.tips", row["skill"],
            f"tip #{row['id']} 自动降级为 draft：真实注入 {s['injected']} 次，"
            f"结果 {s['outcomes']} 次，平均 {s['avg_score']:.2f}；可人工恢复 active",
            0,
        )
        demoted.append(row["id"])
        log.info(f"[learning] tip #{row['id']} 自动降级（avg={s['avg_score']:.2f}）")
    return demoted

# 自主规划 prompt：让她扫一眼"我对这个用户了解多少、还有什么不知道/矛盾"，决定该查什么
AUTONOMY_PLAN_PROMPT = """你是她的学习规划师。下面是她对某个用户目前记住的事（facts），
以及她发现但还没解决的知识空白（gaps）。请决定"要不要主动查点什么"。

facts:
{facts}

gaps:
{gaps}

判断标准（全部满足才输出任务）：
1. 该话题**值得查**——不是用户私事（私事留给主动提问），而是公开知识/常识/领域内容
2. 她**确实不确定**——facts 里没有，或有冲突（同一主题两条说法不一致）
3. 查询目标要**窄**——不要"查一下手冲咖啡"，要"手冲咖啡里粉水比 1:15 的依据是什么"

输出 JSON：{{"tasks": [{{"topic": "具体的搜索目标", "reason": "为什么她需要知道这个"}}]}}
不需要查时输出 {{"tasks": []}}。一次最多输出 {max_tasks} 条。"""


class LearningScheduler:
    def __init__(self):
        self._pending: dict[str, float] = {}  # sid → 最后一轮对话时间
        self._turns: dict[str, int] = {}      # sid → 距上次巩固的累计轮数
        self._distilling: set[str] = set()
        self._autonoming: set[str] = set()
        self._task: asyncio.Task | None = None

    def notify_turn(self, sid: str):
        """/api/chat 每完成一轮调用"""
        self._pending[sid] = time.time()
        self._turns[sid] = self._turns.get(sid, 0) + 1

    async def start(self):
        self._task = asyncio.create_task(self._loop())
        log.info("[learning] scheduler started")

    async def stop(self):
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def _loop(self):
        while True:
            await asyncio.sleep(TICK_SECONDS)
            try:
                await self._tick()
            except Exception as e:
                log.warning(f"[learning] tick error: {e}")

    async def _tick(self):
        now = time.time()
        # 静默触发：增量提炼
        for sid, last in list(self._pending.items()):
            if now - last >= SILENCE_SECONDS:
                del self._pending[sid]
                if sid not in self._distilling:
                    self._distilling.add(sid)
                    asyncio.create_task(self._distill_safe(sid))
        # 周期触发：记忆巩固
        last_consolidate = float(db.profile_get("learning.last_consolidate", 0) or 0)
        due_time = now - last_consolidate >= CONSOLIDATE_INTERVAL
        due_turns = any(n >= CONSOLIDATE_TURNS for n in self._turns.values())
        if due_time or due_turns:
            self._turns.clear()
            db.profile_set("learning.last_consolidate", str(now))
            asyncio.create_task(self._consolidate_safe())
        # P5：自主学习规划——12 小时一次，扫所有活跃 sid
        last_auto = float(db.profile_get("learning.last_autonomous", 0) or 0)
        if now - last_auto >= AUTONOMOUS_INTERVAL:
            db.profile_set("learning.last_autonomous", str(now))
            asyncio.create_task(self._plan_autonomous_safe())
        # M3：坏 tip 自动降级——6 小时一次，只看真实使用证据
        last_demote = float(db.profile_get("learning.last_tip_demote", 0) or 0)
        if now - last_demote >= TIP_DEMOTE_INTERVAL:
            db.profile_set("learning.last_tip_demote", str(now))
            asyncio.create_task(self._tip_demote_safe())

    async def _tip_demote_safe(self):
        try:
            await llm.run_background(demote_bad_tips)
        except Exception as e:
            log.warning(f"[learning] tip demote failed: {e}")

    # ─── Distiller ────────────────────────────────────

    async def _distill_safe(self, sid: str):
        try:
            # 走后台单线程队列：和记忆提取串行，避免并发打 API 互相拖慢
            await llm.run_background(self._distill, sid)
        except Exception as e:
            log.warning(f"[learning] distill {sid} failed: {e}")
        finally:
            self._distilling.discard(sid)

    def _distill(self, sid: str):
        # 增量水位：上次提炼到的消息 id
        watermark = 0
        last = db.learning_journal_last(sid, "distill")
        if last:
            try:
                watermark = json.loads(last["input_range"]).get("to", 0)
            except Exception:
                watermark = 0
        msgs = [m for m in db.messages_since_id(sid, watermark, limit=100)
                if m["role"] in ("user", "assistant")]
        if len(msgs) < MIN_DISTILL_MESSAGES:
            return
        known = [f["fact"] for f in db.facts_load(sid, limit=30)]
        result = llm.distill_session(msgs, known)

        mem_level = db.grants_get("memory.write")
        pref_level = db.grants_get("preference.adjust")

        applied = 0
        pending = 0
        fact_items = [(it, it.get("category", "general")) for it in result["facts"]]
        fact_items += [(it, "pattern") for it in result["patterns"]]
        for item, category in fact_items:
            if mem_level in ("L0", "L1"):
                db.facts_save(sid, item["fact"], category, 0.6,
                              (item["evidence_msg_ids"] or [None])[0])
                applied += 1
            else:
                db.review_queue_add(sid, "memory_fact", {**item, "category": category})
                pending += 1
        # 偏好落地：按 preference.adjust 授权分流
        for pref in result["preferences"]:
            dim = pref.get("dimension")
            if dim and pref_level in ("L0", "L1"):
                from .preference_learner import get_preference_learner
                adj = get_preference_learner().apply_adjustment(
                    dim, pref.get("direction", 1) * 5, pref["preference"])
                if adj:
                    db.learning_journal_save(
                        sid, "distill", "preference.adjust", "",
                        f"偏好已生效: {dim} {adj['old']}→{adj['new']}（{pref['preference'][:50]}）", 1,
                    )
                    applied += 1
                    continue
            db.review_queue_add(sid, "preference", pref)
            pending += 1

        # P4：知识空白检测 → 达到阈值后按 proactive.ask 授权分流（L0/L1 直接备好提问，L2 进确认队列）
        ask_level = db.grants_get("proactive.ask")
        for gap in result.get("gaps", []):
            topic = (gap.get("topic") or "").strip()
            if not topic:
                continue
            row = db.knowledge_gaps_add(sid, topic, occurrences=gap.get("times", 1))
            if row["count"] < 2 or row["status"] != "open":
                continue
            question = f"对了，我想多了解一下「{topic}」，可以跟我讲讲吗？"
            if ask_level in ("L0", "L1"):
                db.knowledge_gaps_set_status(row["id"], "armed", question)
                note = "已备好主动提问"
            else:
                db.knowledge_gaps_set_status(row["id"], "pending_review", question)
                db.review_queue_add(sid, "proactive_question",
                                    {"gap_id": row["id"], "topic": topic, "question": question})
                note = "待用户确认后提问"
            db.learning_journal_save(
                sid, "proactive", "proactive.ask", "",
                f"发现知识空白「{topic}」（出现 {row['count']} 次），{note}", 1,
            )

        db.learning_journal_save(
            sid, "distill", "memory.write",
            json.dumps({"from": msgs[0]["id"], "to": msgs[-1]["id"]}),
            f"从 {len(msgs)} 条消息提炼 {applied} 条已生效，{pending} 条待确认",
            applied,
        )
        log.info(f"[learning] distilled {sid}: {applied} applied, {pending} pending from {len(msgs)} msgs")

    # ─── Consolidator ─────────────────────────────────

    def pop_proactive_question(self, sid: str) -> str | None:
        """/api/chat 完成一轮后调用：她若有备好（armed）的主动提问，取一个返回（带 6h 冷却）"""
        try:
            row = db.knowledge_gaps_pop_armed(sid, cooldown_hours=ASK_COOLDOWN_HOURS)
            if row:
                log.info(f"[learning] proactive ask for {sid}: {row['topic']}")
                return row["question"]
        except Exception as e:
            log.warning(f"[learning] pop proactive question failed: {e}")
        return None

    async def _consolidate_safe(self):
        try:
            await asyncio.to_thread(self._consolidate)
        except Exception as e:
            log.warning(f"[learning] consolidate failed: {e}")

    def _consolidate(self):
        for sid in db.facts_sessions():
            merged = self._merge_duplicates(sid)
            if merged:
                db.learning_journal_save(
                    sid, "consolidate", "memory.write", "",
                    f"合并 {merged} 条重复记忆", merged,
                )
                log.info(f"[learning] consolidated {sid}: merged {merged}")

        # P4 遗忘曲线：长期未被引用的记忆衰减，低于阈值进 faded（不删除，仅不再注入）
        decay = db.facts_apply_decay()
        if decay["decayed"] or decay["faded"]:
            db.learning_journal_save(
                None, "consolidate", "memory.write", "",
                f"遗忘曲线：{decay['decayed']} 条记忆衰减，{decay['faded']} 条进入 faded",
                decay["faded"],
            )
            log.info(f"[learning] forgetting curve: {decay}")

        # P4 人格经验驱动：记忆分布影响人格维度
        for sid in db.facts_sessions():
            self._persona_experience_drive(sid)

    # 记忆类别 → 人格维度（占比 ≥30% 的类别驱动对应维度微调）
    CATEGORY_PERSONA_MAP = {
        "experience": "sharing",       # 共同经历多 → 分享欲+
        "relationship": "exclusivity", # 关系记忆多 → 专属感+
        "preference": "warmth",        # 了解喜好多 → 语气温度+
        "habit": "warmth",             # 了解习惯多 → 语气温度+
        "personal": "openness",        # 个人信息多 → 开放度+
    }
    PERSONA_DRIVE_MIN_FACTS = 5     # 记忆太少不做分布驱动
    PERSONA_DRIVE_MIN_SHARE = 0.3   # 类别占比阈值
    PERSONA_DRIVE_DELTA = 0.5       # 每次巩固最大加成

    def _persona_experience_drive(self, sid: str):
        """Consolidator 统计记忆分布，让人格变化由"聊了什么"驱动（persona.shift 权限分流）"""
        # 验收批次（replay-/m2-/m2b-/p2-live-）的记忆是受控造数，不能驱真实人格
        if not is_production_session(sid):
            return
        stats = db.facts_stats(sid)
        total = stats.get("total") or 0
        if total < self.PERSONA_DRIVE_MIN_FACTS:
            return
        level = db.grants_get("persona.shift")
        for cat in stats.get("categories", []):
            dim = self.CATEGORY_PERSONA_MAP.get(cat["category"])
            if not dim:
                continue
            share = cat["cnt"] / total
            if share < self.PERSONA_DRIVE_MIN_SHARE:
                continue
            delta = round(self.PERSONA_DRIVE_DELTA * share, 2)
            reason = f"记忆中「{cat['category']}」类占比 {share:.0%}（{cat['cnt']}/{total}）"
            if level in ("L0", "L1"):
                from .persona_growth import get_persona_growth_engine
                engine = get_persona_growth_engine()
                engine._ensure_loaded()
                engine._offset_dim(dim, delta)
                engine._save()
                db.learning_journal_save(
                    sid, "consolidate", "persona.shift", "",
                    f"人格经验驱动：{dim} +{delta}（{reason}）", 1,
                )
                log.info(f"[learning] persona drive {sid}: {dim} +{delta} ({reason})")
            else:
                # L2：进确认队列；同类待审项不重复堆积
                pending = db.review_queue_list(status="pending")
                dup = False
                for p in pending:
                    if p["kind"] != "persona_shift" or p.get("sid") != sid:
                        continue
                    pl = p.get("payload")
                    if isinstance(pl, str):
                        try:
                            pl = json.loads(pl)
                        except Exception:
                            pl = {}
                    if isinstance(pl, dict) and pl.get("dim") == dim:
                        dup = True
                        break
                if not dup:
                    db.review_queue_add(sid, "persona_shift",
                                        {"dim": dim, "delta": delta, "reason": reason})

    def _merge_duplicates(self, sid: str) -> int:
        facts = db.facts_list_active(sid, limit=500)
        dropped: set[int] = set()
        merged = 0
        for i, a in enumerate(facts):
            if a["id"] in dropped:
                continue
            for b in facts[i + 1:]:
                if b["id"] in dropped:
                    continue
                if db._similarity(a["fact"], b["fact"]) >= MERGE_SIMILARITY:
                    keep, drop = (a, b) if len(a["fact"]) >= len(b["fact"]) else (b, a)
                    new_importance = min(1.0, max(keep["importance"], drop["importance"]) + 0.05)
                    db.facts_mark_merged(sid, keep["id"], drop["id"], keep["fact"], new_importance)
                    dropped.add(drop["id"])
                    merged += 1
        return merged

    # ─── P5 自主学习规划 ─────────────────────────────

    async def _plan_autonomous_safe(self):
        """主线程 async 入口：规划（在线程里跑，因为要调 LLM），收集到的 L0/L1 任务在这里投递。"""
        try:
            # 线程里收集好要执行的协程列表，不碰 event loop
            coros = await llm.run_background(self._plan_autonomous)
            # 主线程统一投递
            for coro in coros or []:
                asyncio.create_task(coro)
        except Exception as e:
            log.warning(f"[learning] autonomous plan failed: {e}")

    def _plan_autonomous(self) -> list:
        """扫所有活跃会话 → 让 LLM 决定要不要主动查点什么 → 返回待投递的协程列表（L2 直接入队，不返回）"""
        sessions = db.facts_sessions()
        if not sessions:
            return []
        level = db.grants_get("learning.autonomous")
        coros = []
        for sid in sessions:
            if sid in self._autonoming:
                continue
            self._autonoming.add(sid)
            try:
                self._plan_for_session(sid, level, coros)
            finally:
                self._autonoming.discard(sid)
        return coros

    def _plan_for_session(self, sid: str, auth_level: str, coros: list):
        facts = db.facts_load(sid, limit=AUTONOMOUS_FACTS_LIMIT)
        gaps = [g for g in db.knowledge_gaps_list(sid)
                if g["status"] in ("open", "pending_review") and g["count"] >= 2]
        if not facts and not gaps:
            return

        facts_text = "\n".join(f"- [{f['category']}] {f['fact']} (imp={round(f['importance'], 2)})"
                               for f in facts[:25]) or "（暂无）"
        gaps_text = "\n".join(f"- {g['topic']}（出现 {g['count']} 次）" for g in gaps[:10]) or "（暂无）"
        prompt = AUTONOMY_PLAN_PROMPT.format(
            facts=facts_text, gaps=gaps_text, max_tasks=AUTONOMOUS_MAX_TASKS)

        try:
            raw = llm.chat_once([{"role": "user", "content": prompt}], temperature=0.1)
        except Exception as e:
            log.warning(f"[learning] autonomous planner LLM error: {e}")
            return

        tasks = self._parse_autonomy_tasks(raw)
        if not tasks:
            log.info(f"[learning] autonomous plan {sid}: nothing to learn")
            return

        for t in tasks[:AUTONOMOUS_MAX_TASKS]:
            self._launch_autonomous_task(sid, t, auth_level, coros)

    @staticmethod
    def _parse_autonomy_tasks(raw: str) -> list[dict]:
        text = raw.strip()
        if text.startswith("```"):
            # 去掉 ```json / ``` 包装
            text = text.split("\n", 1)[1].rsplit("```", 1)[0]
        try:
            data = json.loads(text)
        except Exception:
            return []
        tasks = data.get("tasks") or []
        return [{"topic": str(t.get("topic", "")).strip(),
                 "reason": str(t.get("reason", "")).strip()}
                for t in tasks if t.get("topic")]

    def _launch_autonomous_task(self, sid: str, task: dict, auth_level: str, coros: list):
        """按 learning.autonomous 权限分流：
        L0/L1 → 把执行协程追加到 coros 列表（由主线程 create_task）
        L2 → 直接进 review_queue（线程内无 loop，不调 asyncio）"""
        topic = task["topic"]
        reason = task.get("reason", "")

        if auth_level == "L2":
            # 进确认队列，等用户 approve 后再执行
            pending = db.review_queue_list(status="pending")
            dup = any(p["kind"] == "autonomous_task"
                      and p.get("sid") == sid
                      and str(p.get("payload", "")).find(topic[:15]) >= 0
                      for p in pending)
            if dup:
                return
            db.review_queue_add(sid, "autonomous_task",
                                {"topic": topic, "reason": reason})
            db.learning_journal_save(
                sid, "autonomous", "learning.autonomous", "",
                f"规划了自主学习「{topic}」（{reason}），待确认", 1,
            )
            log.info(f"[learning] autonomous queued {sid}: {topic}")
            return

        # L0 / L1：收集协程，主线程统一 create_task
        coros.append(self._execute_autonomous_task(sid, topic, reason, auth_level))

    async def _execute_autonomous_task(self, sid: str, topic: str, reason: str, auth_level: str):
        """后台跑 researcher → 把结果转成一条 knowledge fact → 更新相关 gap"""
        try:
            from pathlib import Path
            from .skills.base_skill import SkillContext
            from .skills import skill_manager
            # lazy load：如果技能系统还没初始化（比如 server 还没走完 lifespan），先加载
            if not getattr(skill_manager, "_loaded", False):
                skills_dir = Path(__file__).parent / "skills" / "skills"
                await skill_manager.load_skills_from_dir(skills_dir)
            ctx = SkillContext(user_input=topic, session_id=sid)
            result = await skill_manager.execute_skill(
                "researcher", ctx, query=topic, depth="brief")
            if not result.success or not (result.output or "").strip():
                log.warning(f"[learning] autonomous task failed: {result.error}")
                return
            # 把 researcher 结论提炼成一条 knowledge fact
            fact_text = f"（自主学习）{topic}：{result.output[:300].strip()}"
            fid = db.facts_save(sid, fact_text, "knowledge", 0.4)
            # 关闭相关 gap（用 _gap_topic_match：字面相似度不够时退回共享二元组匹配）
            for g in db.knowledge_gaps_list(sid):
                if g["status"] in ("open", "pending_review", "armed") \
                        and db._gap_topic_match(g["topic"], topic):
                    db.knowledge_gaps_set_status(g["id"], "learned", "")
            note = "已自学" if auth_level == "L0" else "已自学（L1 生效+告知）"
            db.learning_journal_save(
                sid, "autonomous", "learning.autonomous", "",
                f"{note}「{topic}」（{reason}）→ 存入 knowledge fact #{fid}", 1,
            )
            log.info(f"[learning] autonomous done {sid}: {topic}")
        except Exception as e:
            log.warning(f"[learning] autonomous exec error: {e}")


    def queue_learn_now(self, sid: str, topic: str, reason: str = "能力申请已批准") -> bool:
        """能力申请批准后立即排队自学；L2 或没有事件循环时返回 False。"""
        topic = (topic or "").strip()
        if not topic:
            return False
        if db.grants_get("learning.autonomous") not in ("L0", "L1"):
            return False
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return False
        loop.create_task(self._execute_autonomous_task(sid, topic, reason, "L1"))
        log.info(f"[learning] 能力申请批准，立即自学 {sid}: {topic}")
        return True


_scheduler: LearningScheduler | None = None


def get_learning_scheduler() -> LearningScheduler:
    global _scheduler
    if _scheduler is None:
        _scheduler = LearningScheduler()
    return _scheduler
