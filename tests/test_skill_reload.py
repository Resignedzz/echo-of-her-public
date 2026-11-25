"""技能热加载：新增、覆盖同名、坏文件隔离、忽略下划线文件。"""
import asyncio
import sys

from src.skills.skill_manager import skill_manager

_SKILL_TMPL = '''
from src.skills.base_skill import Skill, SkillContext, SkillResult


class {cls}(Skill):
    name = "{name}"
    display_name = "临时技能"
    description = "reload test"

    async def _execute(self, ctx: SkillContext, **params) -> SkillResult:
        return SkillResult(success=True, output="ok")
'''


def _write(tmp_path, filename, cls, name):
    (tmp_path / filename).write_text(
        _SKILL_TMPL.format(cls=cls, name=name), encoding="utf-8"
    )


def _cleanup(*names):
    for n in names:
        skill_manager.unregister(n)
        sys.modules.pop(f"src.skills.skills.{n}", None)


def test_reload_adds_then_updates(tmp_path):
    _write(tmp_path, "tmp_reload_a.py", "TmpReloadA", "tmp_reload_a")
    try:
        first = asyncio.run(skill_manager.reload_skills(tmp_path))
        assert first["added"] == ["tmp_reload_a"]
        assert first["errors"] == []
        assert skill_manager.get_skill("tmp_reload_a") is not None

        second = asyncio.run(skill_manager.reload_skills(tmp_path))
        assert second["updated"] == ["tmp_reload_a"]
        assert second["added"] == []
    finally:
        _cleanup("tmp_reload_a")


def test_broken_file_does_not_block_others(tmp_path):
    _write(tmp_path, "tmp_reload_b.py", "TmpReloadB", "tmp_reload_b")
    (tmp_path / "tmp_reload_bad.py").write_text("def broken(:\n", encoding="utf-8")
    try:
        result = asyncio.run(skill_manager.reload_skills(tmp_path))
        assert result["added"] == ["tmp_reload_b"]
        assert [e["file"] for e in result["errors"]] == ["tmp_reload_bad.py"]
    finally:
        _cleanup("tmp_reload_b")


def test_underscore_files_are_ignored(tmp_path):
    (tmp_path / "_hidden.py").write_text("def broken(:\n", encoding="utf-8")
    result = asyncio.run(skill_manager.reload_skills(tmp_path))
    assert result == {"added": [], "updated": [], "errors": []}


def test_missing_directory_reports_error(tmp_path):
    result = asyncio.run(skill_manager.reload_skills(tmp_path / "nope"))
    assert result["errors"] and "目录不存在" in result["errors"][0]["error"]
