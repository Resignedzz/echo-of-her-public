"""
技能成长系统 — Skill Growth System
技能越用越熟练，Prompt 自动优化，记录成长轨迹

这是"她"的"成长"侧面：每一次使用技能，都是一次学习和进步。
熟练度不只是数字——她真的会从每次执行中总结经验，调整自己的方式。
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

log = logging.getLogger(__name__)


def learning_tips_enabled() -> bool:
    """进程级学习经验开关；仅用于对照实验，不改 skill_tips 状态。"""
    return os.getenv("ECHO_LEARNING_TIPS", "1").strip().lower() not in {
        "0", "false", "off", "no",
    }


# ═══════════════════════════════════════════════════════
#  数据模型
# ═══════════════════════════════════════════════════════

@dataclass
class SkillLevel:
    """技能等级体系"""
    level: int = 1            # 当前等级（1-10）
    exp: float = 0.0          # 当前经验值
    total_exp: float = 0.0    # 累计总经验
    use_count: int = 0        # 使用次数
    success_count: int = 0    # 成功次数
    last_used: float = 0.0    # 最后使用时间

    @property
    def exp_to_next(self) -> float:
        """升级到下一级所需经验"""
        return self._exp_required(self.level)

    @property
    def exp_progress(self) -> float:
        """当前等级的进度 0~1"""
        needed = self.exp_to_next
        if needed <= 0:
            return 1.0
        return min(1.0, self.exp / needed)

    @property
    def is_max_level(self) -> bool:
        return self.level >= 10

    @property
    def level_name(self) -> str:
        """等级称号"""
        names = [
            "初学者", "入门", "熟练", "精通", "专家",
            "大师", "宗师", "传奇", "神话", "至高"
        ]
        return names[min(self.level - 1, len(names) - 1)]

    @property
    def success_rate(self) -> float:
        """成功率"""
        if self.use_count == 0:
            return 0.0
        return self.success_count / self.use_count

    @staticmethod
    def _exp_required(level: int) -> float:
        """升级所需经验（递增曲线）"""
        # 指数增长，但后期放缓
        base = 50.0
        growth = 1.5
        slowdown = min(level / 10.0, 1.0)
        return base * (growth ** (level - 1)) * (1.0 - 0.3 * slowdown)

    def add_exp(self, amount: float) -> list[int]:
        """
        增加经验，返回升级的等级列表
        返回：[从几级升到几级, ...] 例如 [1, 2] 表示从1级升到2级
        """
        if amount <= 0:
            return []

        self.exp += amount
        self.total_exp += amount

        level_ups = []
        # 检查是否升级
        while not self.is_max_level and self.exp >= self.exp_to_next:
            level_ups.append(self.level)
            self.exp -= self.exp_to_next
            self.level += 1
            level_ups.append(self.level)

        return level_ups

    def to_dict(self) -> dict:
        return {
            "level": self.level,
            "level_name": self.level_name,
            "exp": round(self.exp, 1),
            "exp_to_next": round(self.exp_to_next, 1),
            "exp_progress": round(self.exp_progress, 3),
            "total_exp": round(self.total_exp, 1),
            "use_count": self.use_count,
            "success_count": self.success_count,
            "success_rate": round(self.success_rate, 3),
            "is_max_level": self.is_max_level,
            "last_used": self.last_used,
        }


@dataclass
class GrowthRecord:
    """单次成长记录"""
    timestamp: float
    skill_name: str
    success: bool
    confidence: float
    exp_gained: float
    level_before: int
    level_after: int
    leveled_up: bool
    feedback_type: str = ""    # "success" / "refine" / "failure" / "user_praise"
    note: str = ""             # 成长备注（她学到了什么）

    def to_dict(self) -> dict:
        return {
            "timestamp": self.timestamp,
            "skill_name": self.skill_name,
            "success": self.success,
            "confidence": round(self.confidence, 3),
            "exp_gained": round(self.exp_gained, 1),
            "level_before": self.level_before,
            "level_after": self.level_after,
            "leveled_up": self.leveled_up,
            "feedback_type": self.feedback_type,
            "note": self.note,
        }


@dataclass
class SkillOptimization:
    """技能 Prompt 优化记录"""
    version: int = 1
    base_prompt: str = ""       # 基础 system prompt
    learned_tips: list[str] = field(default_factory=list)  # 学到的技巧
    last_optimized: float = 0.0

    def to_dict(self) -> dict:
        return {
            "version": self.version,
            "learned_tips_count": len(self.learned_tips),
            "learned_tips": self.learned_tips[-5:],  # 只返回最近5条
            "last_optimized": self.last_optimized,
        }


@dataclass
class EvolutionStage:
    """技能进化阶段
    
    技能达到特定等级后会进化，解锁新的名称、图标和能力。
    """
    stage: int                  # 阶段编号（1, 2, 3, 4）
    name: str                   # 进化后的名称（如"研究员"→"资深研究员"）
    icon: str                   # 进化后的图标
    unlock_level: int           # 解锁等级
    title: str                  # 称号（如"探索者"、"分析者"）
    description: str            # 阶段描述
    abilities: list[str] = field(default_factory=list)  # 解锁的能力列表
    color: str = ""             # 主题色（渐变色用）
    unlocked: bool = False      # 是否已解锁
    
    def to_dict(self) -> dict:
        return {
            "stage": self.stage,
            "name": self.name,
            "icon": self.icon,
            "unlock_level": self.unlock_level,
            "title": self.title,
            "description": self.description,
            "abilities": self.abilities,
            "color": self.color,
            "unlocked": self.unlocked,
        }


@dataclass
class EvolutionResult:
    """进化结果"""
    evolved: bool = False
    new_stage: EvolutionStage | None = None
    previous_stage: EvolutionStage | None = None
    message: str = ""
    
    def to_dict(self) -> dict:
        return {
            "evolved": self.evolved,
            "new_stage": self.new_stage.to_dict() if self.new_stage else None,
            "previous_stage": self.previous_stage.to_dict() if self.previous_stage else None,
            "message": self.message,
        }


# ═══════════════════════════════════════════════════════
#  成长引擎
# ═══════════════════════════════════════════════════════

class SkillGrowthEngine:
    """
    技能成长引擎
    
    负责：
    - 管理每个技能的熟练度等级
    - 根据执行结果计算经验值
    - 从成功/失败中总结经验，优化 Prompt
    - 持久化成长数据
    """

    def __init__(self, data_dir: str | Path = "data/skills/growth"):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)

        self._levels: dict[str, SkillLevel] = {}       # skill_name -> level
        self._optimizations: dict[str, SkillOptimization] = {}  # skill_name -> optimization
        self._history: dict[str, list[GrowthRecord]] = {}  # skill_name -> records

        self._loaded = False

    # ─── 加载 / 保存 ──────────────────────────

    async def load(self) -> None:
        """从磁盘加载成长数据"""
        if self._loaded:
            return

        # 加载等级数据
        levels_file = self.data_dir / "levels.json"
        if levels_file.exists():
            try:
                data = json.loads(levels_file.read_text(encoding="utf-8"))
                for name, lvl_data in data.items():
                    self._levels[name] = SkillLevel(
                        level=lvl_data.get("level", 1),
                        exp=lvl_data.get("exp", 0.0),
                        total_exp=lvl_data.get("total_exp", 0.0),
                        use_count=lvl_data.get("use_count", 0),
                        success_count=lvl_data.get("success_count", 0),
                        last_used=lvl_data.get("last_used", 0.0),
                    )
            except Exception as e:
                log.warning(f"加载技能等级数据失败: {e}")

        # 加载优化数据
        opt_file = self.data_dir / "optimizations.json"
        if opt_file.exists():
            try:
                data = json.loads(opt_file.read_text(encoding="utf-8"))
                for name, opt_data in data.items():
                    self._optimizations[name] = SkillOptimization(
                        version=opt_data.get("version", 1),
                        base_prompt=opt_data.get("base_prompt", ""),
                        learned_tips=opt_data.get("learned_tips", []),
                        last_optimized=opt_data.get("last_optimized", 0.0),
                    )
            except Exception as e:
                log.warning(f"加载技能优化数据失败: {e}")

        # 加载历史记录（只加载最近 N 条）
        hist_file = self.data_dir / "history.json"
        if hist_file.exists():
            try:
                data = json.loads(hist_file.read_text(encoding="utf-8"))
                for name, records in data.items():
                    self._history[name] = [
                        GrowthRecord(
                            timestamp=r.get("timestamp", 0),
                            skill_name=r.get("skill_name", name),
                            success=r.get("success", False),
                            confidence=r.get("confidence", 0.0),
                            exp_gained=r.get("exp_gained", 0.0),
                            level_before=r.get("level_before", 1),
                            level_after=r.get("level_after", 1),
                            leveled_up=r.get("leveled_up", False),
                            feedback_type=r.get("feedback_type", ""),
                            note=r.get("note", ""),
                        )
                        for r in records[-50:]  # 只保留最近 50 条
                    ]
            except Exception as e:
                log.warning(f"加载成长历史失败: {e}")

        self._loaded = True
        log.info(f"技能成长系统加载完成: {len(self._levels)} 个技能有成长数据")

    async def save(self) -> None:
        """保存成长数据到磁盘"""
        try:
            # 保存等级
            levels_data = {name: lvl.__dict__ for name, lvl in self._levels.items()}
            (self.data_dir / "levels.json").write_text(
                json.dumps(levels_data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

            # 保存优化
            opt_data = {
                name: {
                    "version": opt.version,
                    "base_prompt": opt.base_prompt,
                    "learned_tips": opt.learned_tips,
                    "last_optimized": opt.last_optimized,
                }
                for name, opt in self._optimizations.items()
            }
            (self.data_dir / "optimizations.json").write_text(
                json.dumps(opt_data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

            # 保存历史
            hist_data = {
                name: [r.to_dict() for r in records[-100:]]
                for name, records in self._history.items()
            }
            (self.data_dir / "history.json").write_text(
                json.dumps(hist_data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception as e:
            log.error(f"保存成长数据失败: {e}")

    # ─── 等级 / 经验 ──────────────────────────

    def get_level(self, skill_name: str) -> SkillLevel:
        """获取技能的等级信息"""
        if skill_name not in self._levels:
            self._levels[skill_name] = SkillLevel()
        return self._levels[skill_name]

    def get_all_levels(self) -> dict[str, SkillLevel]:
        """获取所有技能的等级"""
        return dict(self._levels)

    def record_execution(
        self,
        skill_name: str,
        success: bool,
        confidence: float = 0.5,
        iterations: int = 1,
        refine_count: int = 0,
    ) -> GrowthResult:
        """
        记录一次技能执行，计算经验值，更新等级
        
        经验计算规则：
        - 基础经验：成功 +10~30，失败 +2~5（失败也有经验，毕竟是学习）
        - 置信度加成：置信度越高，经验越多（1.0 ~ 1.5 倍）
        - 迭代加成：需要多轮迭代修正的任务，额外 +20%/轮
        - 连击加成：连续成功，每次递增 5%（最多 50%）
        - 等级衰减：等级越高，同样任务获得的经验越少（模拟边际效益递减）
        
        返回成长结果（包括是否升级、获得了多少经验等）
        """
        level = self.get_level(skill_name)
        old_level = level.level
        old_exp = level.exp

        # 计算经验值
        exp = self._calculate_exp(
            success=success,
            confidence=confidence,
            iterations=iterations,
            refine_count=refine_count,
            current_level=level.level,
            use_count=level.use_count,
        )

        # 更新使用统计
        level.use_count += 1
        level.last_used = time.time()
        if success:
            level.success_count += 1

        # 增加经验
        level_ups = level.add_exp(exp)

        # 判断反馈类型
        if success and refine_count == 0:
            feedback_type = "success"  # 一次成功
        elif success and refine_count > 0:
            feedback_type = "refine"   # 经过修正后成功
        else:
            feedback_type = "failure"  # 失败

        # 生成成长备注（她学到了什么）
        note = self._generate_growth_note(
            skill_name=skill_name,
            success=success,
            confidence=confidence,
            feedback_type=feedback_type,
            level_ups=level_ups,
        )

        # 记录历史
        record = GrowthRecord(
            timestamp=time.time(),
            skill_name=skill_name,
            success=success,
            confidence=confidence,
            exp_gained=exp,
            level_before=old_level,
            level_after=level.level,
            leveled_up=len(level_ups) > 0,
            feedback_type=feedback_type,
            note=note,
        )

        if skill_name not in self._history:
            self._history[skill_name] = []
        self._history[skill_name].append(record)
        # 只保留最近 100 条
        if len(self._history[skill_name]) > 100:
            self._history[skill_name] = self._history[skill_name][-100:]

        # 检查是否需要优化 Prompt
        optimization_note = ""
        if success and level.use_count % 5 == 0:  # 每 5 次成功尝试优化一次
            optimization_note = self._maybe_optimize(skill_name, confidence)

        # 异步保存（这里同步保存，数据量小）
        import asyncio
        try:
            asyncio.create_task(self.save())
        except RuntimeError:
            # 没有事件循环，直接同步保存
            import threading
            threading.Thread(target=lambda: asyncio.run(self.save()), daemon=True).start()

        return GrowthResult(
            exp_gained=exp,
            old_level=old_level,
            new_level=level.level,
            leveled_up=len(level_ups) > 0,
            level_up_path=level_ups,
            note=note,
            optimization_note=optimization_note,
            record=record,
        )

    # ─── Prompt 优化 ──────────────────────────

    def get_optimized_prompt(self, skill_name: str, base_prompt: str) -> str:
        """
        获取优化后的 system prompt（加上学到的技巧 + 跨技能迁移经验）

        随着技能等级提升，她会"记住"之前总结的经验，
        把这些经验融入到每次执行中。同时借鉴其他技能侧面
        学到的通用经验（跨技能经验迁移）。
        """
        if not learning_tips_enabled():
            return base_prompt

        prompt = base_prompt

        # ── 自有成长经验 ──
        # P2：优先读 db.skill_tips（SkillReflector 复盘产出，status=active）；
        # 没有则回退旧的启发式 learned_tips
        tips = None
        try:
            from .. import db as _db
            db_tips = _db.skill_tips_load_active(skill_name)
            if db_tips:
                tips = [
                    f"{t['tip']}" + (f"（适用：{t['situation']}）" if t.get("situation") else "")
                    for t in db_tips
                ]
                # P2 采纳追踪：记录本轮实际注入的 tip（无 turn 上下文时静默跳过）
                try:
                    from .. import tip_tracking
                    tip_tracking.record_injection(skill_name, db_tips)
                except Exception:
                    pass
        except Exception:
            tips = None

        if tips is None:
            opt = self._optimizations.get(skill_name)
            if opt and opt.learned_tips:
                # 只添加相关度高的技巧（最近学到的 + 等级相关的数量）
                level = self.get_level(skill_name)
                tips_count = min(len(opt.learned_tips), 2 + level.level)  # 等级越高，记住的技巧越多
                tips = opt.learned_tips[-tips_count:]

        if tips:
            tips_text = "\n".join(f"- {tip}" for tip in tips)
            prompt += (
                f"\n\n【成长经验】\n"
                f"这是你从之前的经验中学到的：\n"
                f"{tips_text}\n"
                f"请把这些经验融入到这次任务中，做得更好。"
            )

        # ── 跨技能经验迁移 ──
        cross_tips = self.get_cross_skill_tips(skill_name)
        if cross_tips:
            cross_text = "\n".join(
                f"- {ct['tip']}（来自「{ct['from']}」的经验）" for ct in cross_tips
            )
            prompt += (
                f"\n\n【其他技能的经验借鉴】\n"
                f"你的其他技能侧面也总结过一些经验，如适用请参考：\n"
                f"{cross_text}"
            )

        return prompt

    def get_cross_skill_tips(self, skill_name: str, limit: int = 3) -> list[dict]:
        """
        获取其他技能学到的技巧（跨技能经验迁移）

        优先推荐高等级、高成功率技能的技巧——越熟练的技能，
        它总结的经验越值得借鉴。

        返回：[{"from": 技能名, "tip": 技巧内容}, ...]
        """
        candidates = []
        for name, opt in self._optimizations.items():
            if name == skill_name or not opt.learned_tips:
                continue
            level = self.get_level(name)
            # 取该技能最近 2 条技巧，按熟练度加权排序
            for tip in opt.learned_tips[-2:]:
                candidates.append({
                    "from": name,
                    "tip": tip,
                    "score": level.level + level.success_rate * 2,
                })
        candidates.sort(key=lambda c: c["score"], reverse=True)
        return [{"from": c["from"], "tip": c["tip"]} for c in candidates[:limit]]

    def _maybe_optimize(self, skill_name: str, confidence: float) -> str:
        """
        尝试从最近的执行中总结新的技巧
        
        注意：这里是启发式总结（不调用 LLM，避免延迟）。
        真正的深度优化可以在后台异步进行。
        """
        # 获取最近的执行记录
        records = self._history.get(skill_name, [])
        if len(records) < 3:
            return ""

        if skill_name not in self._optimizations:
            self._optimizations[skill_name] = SkillOptimization()

        opt = self._optimizations[skill_name]

        # 启发式：根据置信度和迭代次数总结
        recent_records = records[-5:]
        avg_confidence = sum(r.confidence for r in recent_records) / len(recent_records)

        new_tip = ""

        # 根据模式总结不同的技巧
        if avg_confidence > 0.8:
            # 高置信度：继续保持
            patterns = [
                "保持信息来源的准确标注，这让回答更可信",
                "结构清晰的回答总是更受欢迎",
                "适度的细节深度刚好合适，不要太啰嗦也不要太简略",
            ]
            new_tip = patterns[len(opt.learned_tips) % len(patterns)]
        elif avg_confidence < 0.5:
            # 低置信度：需要改进
            patterns = [
                "搜索时可以尝试更多关键词，扩大信息来源",
                "回答前先整理清楚结构，不要想到哪写到哪",
                "对于不确定的内容，要明确说明而不是猜测",
            ]
            new_tip = patterns[len(opt.learned_tips) % len(patterns)]
        else:
            # 中等：稳步提升
            patterns = [
                "在回答中加入例子会让内容更具体",
                "注意和用户的语气保持一致，更自然地交流",
                "结尾加一点总结或思考会让回答更完整",
            ]
            new_tip = patterns[len(opt.learned_tips) % len(patterns)]

        # 避免重复添加相同的技巧
        if new_tip and new_tip not in opt.learned_tips:
            opt.learned_tips.append(new_tip)
            opt.version += 1
            opt.last_optimized = time.time()
            return new_tip

        return ""

    # ─── 成长历史 ──────────────────────────

    def get_history(self, skill_name: str, limit: int = 20) -> list[GrowthRecord]:
        """获取技能的成长历史"""
        records = self._history.get(skill_name, [])
        return records[-limit:]

    # ─── 内部方法 ──────────────────────────

    @staticmethod
    def _calculate_exp(
        success: bool,
        confidence: float,
        iterations: int,
        refine_count: int,
        current_level: int,
        use_count: int,
    ) -> float:
        """计算一次执行获得的经验值"""
        if success:
            # 基础经验
            base = 15.0 + confidence * 15.0  # 15 ~ 30

            # 迭代修正加成（经过修正的任务更难，经验更多）
            refine_bonus = 1.0 + refine_count * 0.2
            base *= refine_bonus

            # 连击加成（最近 5 次连续成功）
            # 简化：用 use_count 模拟，每 3 次成功 +5%
            combo_bonus = 1.0 + min(use_count // 3 * 0.05, 0.5)
            base *= combo_bonus

            # 等级衰减（等级越高，同样任务经验越少）
            level_penalty = 1.0 - (current_level - 1) * 0.08
            level_penalty = max(0.3, level_penalty)
            base *= level_penalty

        else:
            # 失败也有少量经验（学习）
            base = 2.0 + confidence * 3.0  # 2 ~ 5

        return max(1.0, round(base, 1))

    @staticmethod
    def _generate_growth_note(
        skill_name: str,
        success: bool,
        confidence: float,
        feedback_type: str,
        level_ups: list[int],
    ) -> str:
        """生成成长备注（她学到了什么）"""
        if level_ups:
            return f"技能升级了！对这个技能的理解更深了一层。"

        if feedback_type == "success":
            if confidence > 0.8:
                return "又一次漂亮地完成了，手感越来越好。"
            elif confidence > 0.6:
                return "顺利完成，积累了一点经验。"
            else:
                return "虽然完成了，但感觉还可以做得更好。"
        elif feedback_type == "refine":
            return "经过调整后完成了，又学到了一种方法。"
        else:
            return "这次没能做好，但失败也是一种学习。"

    def get_summary(self) -> dict:
        """获取成长系统总览"""
        total_use = sum(l.use_count for l in self._levels.values())
        total_success = sum(l.success_count for l in self._levels.values())
        max_level = max((l.level for l in self._levels.values()), default=1)

        return {
            "skills_count": len(self._levels),
            "total_use_count": total_use,
            "total_success_count": total_success,
            "overall_success_rate": round(total_success / max(total_use, 1), 3),
            "max_level": max_level,
            "total_exp": round(sum(l.total_exp for l in self._levels.values()), 1),
        }


@dataclass
class GrowthResult:
    """成长结果"""
    exp_gained: float
    old_level: int
    new_level: int
    leveled_up: bool
    level_up_path: list[int]
    note: str
    optimization_note: str
    record: GrowthRecord

    def to_dict(self) -> dict:
        return {
            "exp_gained": round(self.exp_gained, 1),
            "old_level": self.old_level,
            "new_level": self.new_level,
            "leveled_up": self.leveled_up,
            "level_up_path": self.level_up_path,
            "note": self.note,
            "optimization_note": self.optimization_note,
            "new_level_name": SkillLevel().level_name if False else _level_name(self.new_level),
        }


def _level_name(level: int) -> str:
    """辅助函数：获取等级称号"""
    names = [
        "初学者", "入门", "熟练", "精通", "专家",
        "大师", "宗师", "传奇", "神话", "至高"
    ]
    return names[min(level - 1, len(names) - 1)]


# 全局单例
_growth_engine: Optional[SkillGrowthEngine] = None


def get_growth_engine(data_dir: str | Path = "data/skills/growth") -> SkillGrowthEngine:
    global _growth_engine
    if _growth_engine is None:
        _growth_engine = SkillGrowthEngine(data_dir)
    return _growth_engine
