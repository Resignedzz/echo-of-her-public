"""MCP stdio 适配器：安装、发现、调用、停用、卸载。"""
import asyncio
import sys
from pathlib import Path

import pytest

from src import db, mcp_client, tool_registry

FAKE = str(Path(__file__).parent / "fake_mcp_server.py")


def run(coro):
    """每个用例只用一个事件循环，并在同一循环里关闭子进程。"""
    async def _main():
        try:
            return await coro
        finally:
            await mcp_client.close_all()
    return asyncio.run(_main())


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "echo.db")
    db.init_db()
    return db


def test_add_server_discovers_tools(temp_db):
    row = run(mcp_client.add_server("fake", sys.executable, [FAKE]))
    assert row["enabled"] is True
    assert [t["name"] for t in row["tools"]] == ["echo"]

    assert [s["name"] for s in mcp_client.list_servers()] == ["fake"]
    specs = mcp_client.list_tool_specs()
    assert specs[0]["name"] == "mcp.fake.echo"
    assert specs[0]["params_schema"]["text"]["required"] is True


def test_tool_registry_lists_and_invokes_mcp(temp_db):
    async def scenario():
        await mcp_client.add_server("fake", sys.executable, [FAKE])
        entry = next(t for t in tool_registry.list_tools() if t["name"] == "mcp.fake.echo")
        out = await tool_registry.invoke("mcp.fake.echo", {"text": "你好"}, sid="s1")
        return entry, out

    entry, out = run(scenario())
    assert entry["source"] == "mcp"
    assert entry["risk"] == "medium"
    assert out["ok"] is True
    assert "echo: 你好" in out["output"]
    assert out["data"]["text"] == "你好"


def test_missing_required_param_is_blocked_before_spawn(temp_db):
    async def scenario():
        await mcp_client.add_server("fake", sys.executable, [FAKE])
        return await tool_registry.invoke("mcp.fake.echo", {}, sid="s2")

    out = run(scenario())
    assert out["ok"] is False
    assert out["error_kind"] == "missing_param"


def test_server_disable_hides_and_blocks_tools(temp_db):
    async def scenario():
        await mcp_client.add_server("fake", sys.executable, [FAKE])
        assert await mcp_client.set_enabled("fake", False) is True
        names = [t["name"] for t in tool_registry.list_tools()]
        out = await tool_registry.invoke("mcp.fake.echo", {"text": "x"}, sid="s3")
        return names, out

    names, out = run(scenario())
    assert "mcp.fake.echo" not in names
    assert out["ok"] is False
    assert out["error_kind"] == "unknown_tool"


def test_tool_level_disable_is_respected(temp_db):
    async def scenario():
        await mcp_client.add_server("fake", sys.executable, [FAKE])
        assert tool_registry.set_enabled("mcp.fake.echo", False) is True
        return await tool_registry.invoke("mcp.fake.echo", {"text": "x"}, sid="s4")

    out = run(scenario())
    assert out["error_kind"] == "disabled"


def test_remove_server_drops_tools(temp_db):
    async def scenario():
        await mcp_client.add_server("fake", sys.executable, [FAKE])
        return await mcp_client.remove_server("fake")

    assert run(scenario()) is True
    assert db.mcp_server_get("fake") is None
    assert not mcp_client.list_tool_specs()


def test_invalid_or_failed_install_is_not_saved(temp_db):
    with pytest.raises(mcp_client.McpError):
        run(mcp_client.add_server("bad.name", sys.executable, [FAKE]))
    with pytest.raises(mcp_client.McpError):
        run(mcp_client.add_server(
            "broken", sys.executable, ["-c", "import sys; sys.exit(1)"]
        ))
    assert db.mcp_server_get("broken") is None
