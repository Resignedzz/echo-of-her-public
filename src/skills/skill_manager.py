"""
技能管理器 — 注册、发现、匹配、调度
"""
from __future__ import annotations

import importlib
import logging
from pathlib import Path
from typing import Optional

from .base_skill import Skill, SkillContext, SkillResult

log = logging.getLogger(__name__)


class SkillManager:
    """
    技能管理器
    
    负责：
    - 技能的注册与发现
    - 根据任务描述匹配合适的技能
    - 技能的统一调用入口
    """

    def __init__(self):
        self._skills: dict[str, Skill] = {}
        self._loaded = False

    # ─── 注册与发现 ──────────────────────────────────

    def register(self, skill: Skill) -> None:
        """注册一个技能"""
        if skill.name in self._skills:
            log.warning(f"技能 {skill.name} 已存在，将被覆盖")
        self._skills[skill.name] = skill
        log.info(f"✅ 注册技能: {skill.icon} {skill.display_name} ({skill.name})")

    def unregister(self, skill_name: str) -> None:
        """注销一个技能"""
        if skill_name in self._skills:
            del self._skills[skill_name]
            log.info(f"注销技能: {skill_name}")

    def get_skill(self, name: str) -> Optional[Skill]:
        """根据名称获取技能"""
        return self._skills.get(name)

    def list_skills(self) -> list[dict]:
        """列出所有技能的信息"""
        return [s.get_info() for s in self._skills.values()]

    def list_skill_names(self) -> list[str]:
        """列出所有技能名称"""
        return list(self._skills.keys())

    # ─── 技能匹配 ──────────────────────────────────

    def match_skills(self, task_description: str, top_k: int = 5) -> list[tuple[Skill, float]]:
        """
        根据任务描述匹配最合适的技能
        
        返回: [(skill, score), ...] 按分数降序排列
        """
        scores = []
        for skill in self._skills.values():
            score = skill.can_handle(task_description)
            if score > 0:
                scores.append((skill, score))

        # 按分数降序排列
        scores.sort(key=lambda x: x[1], reverse=True)
        return scores[:top_k]

    def best_match(self, task_description: str) -> Optional[Skill]:
        """找到最匹配的单个技能"""
        matches = self.match_skills(task_description, top_k=1)
        return matches[0][0] if matches else None

    # ─── 技能执行 ──────────────────────────────────

    async def execute_skill(
        self, skill_name: str, ctx: SkillContext, **params
    ) -> SkillResult:
        """执行指定技能"""
        skill = self._skills.get(skill_name)
        if not skill:
            return SkillResult(
                success=False,
                error=f"技能 '{skill_name}' 不存在",
            )
        return await skill.execute(ctx, **params)

    # ─── 自动加载 ──────────────────────────────────

    async def load_skills_from_dir(self, skills_dir: str | Path) -> int:
        """
        从目录自动加载技能
        
        目录中每个 .py 文件（除了 __init__.py）都应该包含一个技能类，
        技能类应该是 Skill 的子类，并且模块中有一个 skill 实例。
        """
        skills_dir = Path(skills_dir)
        if not skills_dir.exists():
            log.warning(f"技能目录不存在: {skills_dir}")
            return 0

        count = 0
        for py_file in skills_dir.glob("*.py"):
            if py_file.name.startswith("_"):
                continue

            module_name = py_file.stem
            try:
                # 动态导入模块
                module_path = f"src.skills.skills.{module_name}"
                module = importlib.import_module(module_path)

                # 查找技能实例（优先找 skill 变量）
                if hasattr(module, "skill") and isinstance(module.skill, Skill):
                    await module.skill.initialize()
                    self.register(module.skill)
                    count += 1
                else:
                    # 找 Skill 的子类
                    for attr_name in dir(module):
                        attr = getattr(module, attr_name)
                        if (
                            isinstance(attr, type)
                            and issubclass(attr, Skill)
                            and attr is not Skill
                        ):
                            skill_instance = attr()
                            await skill_instance.initialize()
                            self.register(skill_instance)
                            count += 1
                            break

            except Exception as e:
                log.error(f"加载技能 {module_name} 失败: {e}")

        log.info(f"从 {skills_dir} 加载了 {count} 个技能")
        self._loaded = True
        return count


# 全局单例
skill_manager = SkillManager()
