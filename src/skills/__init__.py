"""
她的技能系统 — Skill System
每个技能都是她的一个能力侧面，统一在她的人格之下
"""
from .base_skill import Skill, SkillResult, SkillContext
from .skill_manager import skill_manager

__all__ = ["Skill", "SkillResult", "SkillContext", "skill_manager"]
