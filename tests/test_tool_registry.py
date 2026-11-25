"""统一工具层：注册、校验、权限、超时、启停与审计。"""
import asyncio

import pytest

from src import db, tool_registry
from src.skills import skill_manager
from src.skills.base_skill import Skill, SkillResult


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "echo.db")
    db.init_db()
    return db


@pytest.fixture
def fake_tool(temp_db):
    class FakeSkill(Skill):
        name = "fake"
        display_name = "测试工具"
        description = "测试用"
        params_schema = {"query": {"type": "string", "required": True}}

        async def _execute(self, ctx, **params):
            return SkillResult(success=True, output=f"echo:{params.get('query', '')}")

    skill_manager.register(FakeSkill())
    yield "fake"
    skill_manager.unregister("fake")


def test_registry_lists_schema_timeout_and_health(temp_db, fake_tool):
    tools = {t["name"]: t for t in tool_registry.list_tools()}
    assert fake_tool in tools
    entry = tools[fake_tool]
    assert entry["params_schema"]["query"]["required"] is True
    assert entry["timeout"] == tool_registry.DEFAULT_TIMEOUT
    assert entry["enabled"] is True
    assert entry["health"]["calls"] == 0


def test_invoke_unknown_tool_is_audited(temp_db):
    out = asyncio.run(tool_registry.invoke("nope", {"query": "x"}))
    assert out["ok"] is False
    assert out["error_kind"] == "unknown_tool"
    rows = db.tool_invocations_recent("nope")
    assert len(rows) == 1 and rows[0]["error_kind"] == "unknown_tool"


def test_invoke_rejects_missing_required_param_without_executing(temp_db, fake_tool, monkeypatch):
    called = []

    async def fake_execute(skill_name, ctx, **params):
        called.append(skill_name)
        return SkillResult(success=True, output="ok")

    monkeypatch.setattr(skill_manager, "execute_skill", fake_execute)
    out = asyncio.run(tool_registry.invoke(fake_tool, {}))
    assert out["error_kind"] == "missing_param"
    assert called == []


def test_invoke_success_writes_audit_and_health(temp_db, fake_tool):
    out = asyncio.run(tool_registry.invoke(fake_tool, {"query": "天气"}, sid="s1"))
    assert out["ok"] is True
    assert out["output"] == "echo:天气"
    rows = db.tool_invocations_recent(fake_tool)
    assert len(rows) == 1
    assert rows[0]["ok"] == 1 and rows[0]["source"] == "api"
    assert tool_registry.health(fake_tool)["success_rate"] == 1.0


def test_invoke_returns_empty_kind_for_blank_output(temp_db, fake_tool, monkeypatch):
    async def fake_execute(skill_name, ctx, **params):
        return SkillResult(success=True, output="   ")

    monkeypatch.setattr(skill_manager, "execute_skill", fake_execute)
    out = asyncio.run(tool_registry.invoke(fake_tool, {"query": "x"}))
    assert out["ok"] is True
    assert out["error_kind"] == "empty"


def test_invoke_timeout_is_structured(temp_db, fake_tool, monkeypatch):
    async def slow_execute(skill_name, ctx, **params):
        await asyncio.sleep(0.2)
        return SkillResult(success=True, output="late")

    monkeypatch.setattr(skill_manager, "execute_skill", slow_execute)
    out = asyncio.run(tool_registry.invoke(fake_tool, {"query": "x"}, timeout=0.05))
    assert out["ok"] is False
    assert out["error_kind"] == "timeout"
    assert db.tool_invocations_recent(fake_tool)[0]["error_kind"] == "timeout"


def test_tool_can_be_disabled_and_re_enabled(temp_db, fake_tool):
    assert tool_registry.set_enabled(fake_tool, False) is True
    out = asyncio.run(tool_registry.invoke(fake_tool, {"query": "x"}))
    assert out["error_kind"] == "disabled"

    assert tool_registry.set_enabled(fake_tool, True) is True
    out = asyncio.run(tool_registry.invoke(fake_tool, {"query": "x"}))
    assert out["ok"] is True


def test_grant_scope_l2_blocks_invoke(temp_db, fake_tool, monkeypatch):
    monkeypatch.setitem(tool_registry.TOOL_DEFAULTS, fake_tool,
                        {"grant_scope": "fake.scope"})
    out = asyncio.run(tool_registry.invoke(fake_tool, {"query": "x"}))
    assert out["error_kind"] == "permission"

    db.grants_upsert("fake.scope", "L1")
    out = asyncio.run(tool_registry.invoke(fake_tool, {"query": "x"}))
    assert out["ok"] is True
