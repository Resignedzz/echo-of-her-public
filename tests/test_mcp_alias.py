"""MCP 工具别名与参数抽取。"""
import asyncio
import sys
from pathlib import Path

import pytest

from src import db, mcp_client
from src.skills import skill_router

FAKE = str(Path(__file__).parent / "fake_mcp_server.py")


def run(coro):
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


def _write_spec():
    return {
        "name": "mcp.filesystem.write_file", "tool": "write_file",
        "server": "filesystem", "display_name": "write_file",
        "description": "Write content to a file",
        "params_schema": {
            "path": {"type": "string", "required": True},
            "content": {"type": "string", "required": True},
        },
    }


def test_alias_extracts_quoted_content_and_relative_path(tmp_path):
    spec = _write_spec()
    pick = skill_router._match_mcp(
        "记笔记：把「今天很累」记到 note.md", [spec],
        {spec["name"]: {"aliases": ["记笔记"], "base_dir": str(tmp_path)}},
    )
    assert pick["params"]["content"] == "今天很累"
    assert Path(pick["params"]["path"]) == (tmp_path / "note.md").resolve()


def test_path_outside_base_dir_is_rejected(tmp_path):
    spec = _write_spec()
    cfg = {spec["name"]: {"aliases": ["记笔记"], "base_dir": str(tmp_path)}}
    assert skill_router._match_mcp(
        "记笔记：把「x」记到 F:\\secret.md", [spec], cfg
    ) is None


def test_numbers_fill_numeric_params():
    spec = {
        "name": "mcp.everything.get-sum", "tool": "get-sum",
        "server": "everything", "display_name": "get-sum",
        "description": "Sum two numbers",
        "params_schema": {
            "a": {"type": "integer", "required": True},
            "b": {"type": "integer", "required": True},
        },
    }
    pick = skill_router._match_mcp("get-sum 12 和 30", [spec], {})
    assert pick["params"] == {"a": 12, "b": 30}


def test_alias_routes_to_fake_server(temp_db):
    async def scenario():
        await mcp_client.add_server("fake", sys.executable, [FAKE])
        db.mcp_alias_upsert("mcp.fake.echo", ["复述"], "")
        return await skill_router.route_and_run("s1", "复述「你好」")

    routed = run(scenario())
    assert routed["skill"] == "mcp.fake.echo"
    assert "echo: 你好" in routed["injection"]
