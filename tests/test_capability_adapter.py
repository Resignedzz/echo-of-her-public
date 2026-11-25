"""能力适配器：manifest 装配、授权、密钥、限流、超时与审计。"""
import asyncio
import json

import pytest

from src import capability, capability_adapters as adapters, db


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "echo.db")
    db.init_db()
    adapters._RATE.clear()
    return db


def test_ticket_manifest_is_read_only_public_web(temp_db):
    cap = capability.get_capability("ticket.realtime")
    manifest = cap["manifest"]
    assert manifest["adapter"] == "web_public_info"
    assert manifest["realtime"] is False
    assert manifest["auth"] == "none"
    assert "不是实时余票" in manifest["disclosure"]


def test_invoke_requires_grant(temp_db):
    out = asyncio.run(adapters.invoke("ticket.realtime", {"query": "上海到北京"}, sid="s1"))
    assert out["ok"] is False
    assert out["error_kind"] == "not_granted"


def test_invoke_uses_manifest_adapter_and_writes_audit(temp_db, monkeypatch):
    async def fake(query, params):
        return {"query": query, "results": [{"title": "时刻表", "url": "https://example.com"}]}

    monkeypatch.setitem(adapters.ADAPTERS, "web_public_info", fake)
    db.capability_upsert("s2", "ticket.realtime", status="granted")

    out = asyncio.run(adapters.invoke("ticket.realtime", {"query": "上海到北京"}, sid="s2"))
    assert out["ok"] is True
    assert out["data"]["results"][0]["title"] == "时刻表"
    assert out["realtime"] is False
    assert "不是实时余票" in out["disclosure"]

    rows = db.tool_invocations_recent("capability:ticket.realtime")
    assert len(rows) == 1 and rows[0]["ok"] == 1


def test_adapter_missing_is_honest(temp_db):
    db.capability_upsert("s3", "booking.purchase", status="granted")
    out = asyncio.run(adapters.invoke("booking.purchase", {"query": "订一张票"}, sid="s3"))
    assert out["ok"] is False
    assert out["error_kind"] == "adapter_missing"


def test_auth_missing_blocks_invoke(temp_db):
    db.capability_upsert(
        "s4", "ticket.realtime", status="granted",
        manifest={"adapter": "web_public_info", "auth": "env:ECHO_NO_SUCH_KEY"},
    )
    out = asyncio.run(adapters.invoke("ticket.realtime", {"query": "票价"}, sid="s4"))
    assert out["ok"] is False
    assert out["error_kind"] == "auth_missing"


def test_rate_limit(temp_db, monkeypatch):
    async def fake(query, params):
        return {"results": [{"title": "ok"}]}

    monkeypatch.setitem(adapters.ADAPTERS, "web_public_info", fake)
    db.capability_upsert(
        "s5", "ticket.realtime", status="granted",
        manifest={"adapter": "web_public_info", "rate_limit": 1},
    )
    first = asyncio.run(adapters.invoke("ticket.realtime", {"query": "a"}, sid="s5"))
    second = asyncio.run(adapters.invoke("ticket.realtime", {"query": "b"}, sid="s5"))
    assert first["ok"] is True
    assert second["error_kind"] == "rate_limited"


def test_timeout_and_empty_results(temp_db, monkeypatch):
    async def slow(query, params):
        await asyncio.sleep(0.2)
        return {"results": [{"title": "late"}]}

    db.capability_upsert(
        "s6", "ticket.realtime", status="granted",
        manifest={"adapter": "web_public_info", "timeout": 0.05},
    )
    monkeypatch.setitem(adapters.ADAPTERS, "web_public_info", slow)
    out = asyncio.run(adapters.invoke("ticket.realtime", {"query": "a"}, sid="s6"))
    assert out["error_kind"] == "timeout"

    async def empty(query, params):
        return {"results": []}

    monkeypatch.setitem(adapters.ADAPTERS, "web_public_info", empty)
    db.capability_upsert(
        "s7", "ticket.realtime", status="granted",
        manifest={"adapter": "web_public_info"},
    )
    out = asyncio.run(adapters.invoke("ticket.realtime", {"query": "a"}, sid="s7"))
    assert out["ok"] is False and out["error_kind"] == "empty"


def test_missing_query_and_blocked(temp_db):
    db.capability_upsert("s8", "ticket.realtime", status="granted")
    out = asyncio.run(adapters.invoke("ticket.realtime", {}, sid="s8"))
    assert out["error_kind"] == "missing_param"

    out = asyncio.run(adapters.invoke("presence.physical", {"query": "来我家"}, sid="s8"))
    assert out["error_kind"] == "unavailable"
