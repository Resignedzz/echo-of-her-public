"""
技能管理器 — 注册、发现、匹配、调度
"""
from __future__ import annotations

import importlib.util
import logging
import sys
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

    @staticmethod
    def _instantiate(module) -> Skill | None:
        """从模块里找技能实例：优先 skill 变量，其次第一个 Skill 子类。"""
        if hasattr(module, "skill") and isinstance(module.skill, Skill):
            return module.skill
        for attr_name in dir(module):
            attr = getattr(module, attr_name)
            if (
                isinstance(attr, type)
                and issubclass(attr, Skill)
                and attr is not Skill
            ):
                return attr()
        return None

    def _load_module(self, py_file: Path, module_name: str):
        """按文件路径加载模块：重新执行源码，不依赖 import 缓存。"""
        spec = importlib.util.spec_from_file_location(module_name, py_file)
        if spec is None or spec.loader is None:
            raise ImportError(f"无法加载 {py_file.name}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        try:
            spec.loader.exec_module(module)
        except Exception:
            sys.modules.pop(module_name, None)
            raise
        return module

    async def reload_skills(self, skills_dir: str | Path | None = None) -> dict:
        """重新扫描技能目录：新增或覆盖同名技能，失败的单个文件不影响其他文件。

        只扫描指定目录里的 .py，不接收任意路径之外的代码，也不执行网络安装。
        """
        skills_dir = Path(skills_dir) if skills_dir else Path(__file__).parent / "skills"
        added: list[str] = []
        updated: list[str] = []
        errors: list[dict] = []

        if not skills_dir.exists():
            return {
                "added": added,
                "updated": updated,
                "errors": [{"file": str(skills_dir), "error": "目录不存在"}],
            }

        for py_file in sorted(skills_dir.glob("*.py")):
            if py_file.name.startswith("_"):
                continue
            module_name = f"{__package__}.skills.{py_file.stem}"
            try:
                module = self._load_module(py_file, module_name)
                instance = self._instantiate(module)
                if instance is None:
                    errors.append({"file": py_file.name, "error": "未找到 Skill 子类或 skill 实例"})
                    continue
                await instance.initialize()
                existed = instance.name in self._skills
                self.register(instance)
                (updated if existed else added).append(instance.name)
            except Exception as e:
                log.error(f"加载技能 {py_file.name} 失败: {e}")
                errors.append({"file": py_file.name, "error": f"{type(e).__name__}: {e}"})

        self._loaded = True
        log.info(
            f"扫描 {skills_dir}：新增 {len(added)}，更新 {len(updated)}，失败 {len(errors)}"
        )
        return {"added": added, "updated": updated, "errors": errors}

    async def load_skills_from_dir(self, skills_dir: str | Path) -> int:
        """启动时加载技能目录，返回成功注册的数量。"""
        result = await self.reload_skills(skills_dir)
        return len(result["added"]) + len(result["updated"])


# 全局单例
skill_manager = SkillManager()
