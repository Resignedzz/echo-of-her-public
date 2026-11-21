"""
Skill 基类 — 所有技能的父类
每个技能都是"她"的一个能力侧面
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class SkillContext:
    """技能执行上下文 — 传递用户信息、记忆、对话历史等"""
    user_input: str                    # 用户原始输入
    session_id: str = ""               # 会话 ID
    memory: dict = field(default_factory=dict)      # 相关记忆
    chat_history: list[dict] = field(default_factory=list)  # 对话历史
    extra: dict = field(default_factory=dict)       # 额外数据


@dataclass
class SkillResult:
    """技能执行结果"""
    success: bool
    output: str = ""                   # 主要输出（文本）
    data: dict = field(default_factory=dict)  # 结构化数据
    confidence: float = 1.0            # 结果置信度 0~1
    error: str = ""                    # 错误信息
    duration: float = 0.0              # 执行时长（秒）
    iterations: int = 1                # 迭代次数（自循环用）
    verification: dict = field(default_factory=dict)  # 验证结果
    growth: dict = field(default_factory=dict)        # 成长信息（经验/等级等）

    def to_dict(self) -> dict:
        return {
            "success": self.success,
            "output": self.output,
            "data": self.data,
            "confidence": self.confidence,
            "error": self.error,
            "duration": round(self.duration, 3),
            "iterations": self.iterations,
            "verification": self.verification,
            "growth": self.growth,
        }


class Skill:
    """
    技能基类
    
    每个技能代表"她"的一种能力。
    技能不是独立的 Agent，而是她人格的一个侧面，共享同一个记忆和情感系统。
    
    技能会成长：每一次使用都是一次学习，用得越多越熟练。
    """

    # —— 技能元信息（子类必须覆盖）——
    name: str = "unknown"          # 技能英文名（唯一标识）
    display_name: str = "未知技能"   # 显示名（中文，用户可见）
    description: str = ""           # 技能描述（用于 LLM 选择技能）
    icon: str = "✨"                # 图标 emoji
    category: str = "general"       # 分类：research / code / write / design / analysis
    version: str = "1.0.0"          # 版本号

    # —— 能力标签（用于任务匹配）——
    tags: list[str] = []            # 如 ["搜索", "资料整理", "文献调研"]

    # —— 技能参数定义（输入参数 schema）——
    params_schema: dict = {}        # JSON Schema 风格的参数定义

    # —— 自循环配置 ——
    max_iterations: int = 3         # 最大迭代次数（自循环）
    need_verification: bool = True  # 是否需要验证步骤

    def __init__(self):
        self._initialized = False
        self._growth_engine = None  # 成长引擎（懒加载）

    async def initialize(self) -> None:
        """初始化技能（加载资源、模型等）"""
        self._initialized = True

    def _get_growth_engine(self):
        """获取成长引擎（懒加载）"""
        if self._growth_engine is None:
            from .skill_growth import get_growth_engine
            self._growth_engine = get_growth_engine()
        return self._growth_engine

    def get_level_info(self) -> dict:
        """获取当前技能的等级信息"""
        engine = self._get_growth_engine()
        level = engine.get_level(self.name)
        return level.to_dict()

    def get_growth_history(self, limit: int = 20) -> list[dict]:
        """获取成长历史"""
        engine = self._get_growth_engine()
        records = engine.get_history(self.name, limit=limit)
        return [r.to_dict() for r in records]

    async def execute(self, ctx: SkillContext, **params) -> SkillResult:
        """
        执行技能（主入口）
        
        子类应该实现 _execute() 方法，而不是重写这个方法。
        这个方法负责计时、错误处理、自循环、成长记录等通用逻辑。
        """
        from .skill_growth import get_growth_engine

        start_time = time.time()
        iterations = 0
        last_result = None
        refine_count = 0

        try:
            # 初始执行
            result = await self._execute(ctx, **params)
            iterations = 1
            last_result = result

            # 自循环：如果需要验证且结果不满足要求，则迭代修正
            if self.need_verification and self.max_iterations > 1:
                for i in range(self.max_iterations - 1):
                    # 验证结果
                    verification = await self._verify(ctx, result, **params)
                    result.verification = verification

                    if verification.get("passed", True):
                        # 验证通过，退出循环
                        break

                    # 验证不通过，根据反馈修正并重试
                    iterations += 1
                    refine_count += 1
                    feedback = verification.get("feedback", "")
                    result = await self._refine(
                        ctx, result, feedback, iteration=iterations, **params
                    )
                    last_result = result

                # 最后再验证一次
                if iterations > 1:
                    final_verification = await self._verify(ctx, result, **params)
                    result.verification = final_verification

            result.iterations = iterations
            result.duration = time.time() - start_time

            # ── 成长记录 ──
            try:
                growth_engine = get_growth_engine()
                growth_result = growth_engine.record_execution(
                    skill_name=self.name,
                    success=result.success,
                    confidence=result.confidence,
                    iterations=iterations,
                    refine_count=refine_count,
                )
                result.growth = growth_result.to_dict()

                # 检查是否触发进化
                if growth_result.leveled_up:
                    evolution = self.check_evolution(
                        growth_result.old_level,
                        growth_result.new_level
                    )
                    if evolution:
                        result.growth["evolution"] = evolution.to_dict()
            except Exception as e:
                # 成长记录失败不影响主流程
                import logging
                logging.getLogger(__name__).warning(f"成长记录失败: {e}")

            # ── P2 复盘：后台异步，绝不影响主流程 ──
            try:
                from .skill_reflector import schedule_reflection
                schedule_reflection(
                    self.name, result.success, result.confidence,
                    iterations, refine_count, result.duration, "",
                    sid=ctx.session_id,
                )
            except Exception:
                pass

            return result

        except Exception as e:
            duration = time.time() - start_time
            result = SkillResult(
                success=False,
                error=str(e),
                duration=duration,
                iterations=iterations,
            )

            # 失败也记录成长
            try:
                growth_engine = get_growth_engine()
                growth_result = growth_engine.record_execution(
                    skill_name=self.name,
                    success=False,
                    confidence=0.0,
                    iterations=iterations,
                    refine_count=0,
                )
                result.growth = growth_result.to_dict()
            except Exception:
                pass

            # ── P2 复盘：失败也值得复盘 ──
            try:
                from .skill_reflector import schedule_reflection
                schedule_reflection(
                    self.name, False, 0.0, iterations, 0, duration, str(e),
                    sid=ctx.session_id,
                )
            except Exception:
                pass

            return result

    # ─── 子类需要实现的方法 ──────────────────────────────

    def _get_preference_injection(self) -> str:
        """获取用户偏好注入文本（用于构建prompt时调整输出风格）
        
        子类可以在_build_prompt中调用此方法，让技能输出贴合用户偏好。
        """
        try:
            from ..preference_learner import get_preference_learner
            return get_preference_learner().get_skill_prompt_injection()
        except Exception:
            return ""

    def _get_growth_injection(self) -> str:
        """获取成长经验注入文本（自有技巧 + 跨技能经验迁移）

        子类可以在构建 system prompt 时调用此方法，让技能输出
        融合从过去执行中学到的经验，以及其他技能侧面总结的经验。
        """
        try:
            engine = self._get_growth_engine()
            return engine.get_optimized_prompt(self.name, "").strip()
        except Exception:
            return ""
    
    # ─── 进化系统 ──────────────────────────────────────
    
    def _get_evolution_stages(self) -> list:
        """定义技能的进化阶段（子类覆盖）
        
        返回 EvolutionStage 列表，按阶段顺序排列（从低到高）。
        默认：只有一个阶段，不进化。
        """
        from .skill_growth import EvolutionStage
        return [
            EvolutionStage(
                stage=1,
                name=self.display_name,
                icon=self.icon,
                unlock_level=1,
                title="初学者",
                description="刚刚掌握这项技能",
                abilities=["基础能力"],
            )
        ]
    
    def get_current_stage(self):
        """获取当前进化阶段"""
        stages = self._get_evolution_stages()
        engine = self._get_growth_engine()
        level = engine.get_level(self.name)
        current_level = level.level if level else 1
        
        current = stages[0]
        for stage in stages:
            if current_level >= stage.unlock_level:
                current = stage
            else:
                break
        current.unlocked = True  # 当前阶段一定是已解锁的
        return current
    
    def get_evolution_path(self) -> list:
        """获取完整进化路径（带解锁状态）"""
        stages = self._get_evolution_stages()
        engine = self._get_growth_engine()
        level = engine.get_level(self.name)
        current_level = level.level if level else 1
        
        result = []
        for stage in stages:
            stage.unlocked = current_level >= stage.unlock_level
            result.append(stage)
        return result
    
    def _get_evolution_injection(self) -> str:
        """获取当前进化阶段的能力注入文本（用于构建prompt）"""
        stage = self.get_current_stage()
        if not stage or not stage.abilities:
            return ""
        
        abilities_text = "\n".join(f"- {a}" for a in stage.abilities)
        return f"""你当前的进化阶段：{stage.name}（{stage.title}）
你已解锁的能力：
{abilities_text}
请充分运用这些能力来完成任务。"""
    
    def check_evolution(self, level_before: int, level_after: int):
        """检查升级后是否触发了进化"""
        from .skill_growth import EvolutionResult
        stages = self._get_evolution_stages()
        
        stage_before = stages[0]
        for stage in stages:
            if level_before >= stage.unlock_level:
                stage_before = stage
            else:
                break
        
        stage_after = stages[0]
        for stage in stages:
            if level_after >= stage.unlock_level:
                stage_after = stage
            else:
                break
        
        if stage_before.stage != stage_after.stage:
            return EvolutionResult(
                evolved=True,
                new_stage=stage_after,
                previous_stage=stage_before,
                message=f"✨ {stage_before.name} 进化为 {stage_after.name}！解锁新能力：{', '.join(stage_after.abilities[:3])}",
            )
        
        return None
    
    async def _execute(self, ctx: SkillContext, **params) -> SkillResult:
        """
        技能的核心执行逻辑
        子类必须实现这个方法
        """
        raise NotImplementedError(f"{self.name} skill not implemented")

    async def _verify(self, ctx: SkillContext, result: SkillResult, **params) -> dict:
        """
        验证执行结果（自循环的 Check 阶段）
        
        返回: {
            "passed": bool,           # 是否通过验证
            "score": float,           # 评分 0~1
            "feedback": str,          # 反馈意见（用于修正）
            "issues": list[str],      # 具体问题列表
        }
        
        默认实现：直接通过
        子类可以重写来实现更严格的验证
        """
        return {
            "passed": result.success,
            "score": result.confidence,
            "feedback": "" if result.success else "执行失败，需要修正",
            "issues": [] if result.success else ["执行出错"],
        }

    async def _refine(
        self, ctx: SkillContext, prev_result: SkillResult, feedback: str,
        iteration: int, **params
    ) -> SkillResult:
        """
        根据验证反馈修正结果（自循环的 Act 阶段）
        
        默认实现：重新执行一次
        子类可以重写来实现更智能的修正策略
        """
        # 把反馈加入上下文，让 _execute 知道要修正什么
        ctx.extra["refine_feedback"] = feedback
        ctx.extra["refine_iteration"] = iteration
        ctx.extra["prev_result"] = prev_result
        return await self._execute(ctx, **params)

    # ─── 工具方法 ──────────────────────────────────────

    def can_handle(self, task_description: str) -> float:
        """
        判断这个技能能否处理某个任务
        返回匹配度 0~1
        
        默认用关键词匹配，子类可以重写为更智能的匹配方式
        """
        desc = task_description.lower()
        score = 0.0

        # 标签匹配
        for tag in self.tags:
            if tag.lower() in desc:
                score += 0.2

        # 名称匹配
        if self.display_name in task_description:
            score += 0.3
        if self.name.lower() in desc:
            score += 0.2

        # 描述中的关键词匹配
        for keyword in self.description.lower().split():
            if len(keyword) > 2 and keyword in desc:
                score += 0.05

        return min(1.0, score)

    def get_info(self) -> dict:
        """获取技能信息（用于展示和 LLM 选择）"""
        return {
            "name": self.name,
            "display_name": self.display_name,
            "description": self.description,
            "icon": self.icon,
            "category": self.category,
            "version": self.version,
            "tags": self.tags,
            "params_schema": self.params_schema,
            "max_iterations": self.max_iterations,
            "need_verification": self.need_verification,
        }
