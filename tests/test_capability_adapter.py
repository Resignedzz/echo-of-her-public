"""能力适配器：manifest 装配、授权、密钥、限流、超时与审计。"""
import asyncio
import json

import pytest

from src import capability, capability_adapters as adapters, db, ticket_extract


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "echo.db")
    db.init_db()
    adapters._RATE.clear()
    return db


def test_ticket_manifest_is_read_only_public_web(temp_db):
    cap = capability.get_capability("ticket.realtime")
    manifest = cap["manifest"]
    assert manifest["adapter"] == "ticket_public_info"
    assert manifest["realtime"] is False
    assert manifest["auth"] == "none"
    assert "不是实时余票" in manifest["disclosure"]


def test_match_granted_hits_common_ticket_phrasing(temp_db):
    """线上回归：已授权后说「查询银川到北京的车票」必须能路由到票务能力。"""
    db.capability_upsert("m-ticket", "ticket.realtime", status="granted")
    assert adapters.match_granted("m-ticket", "查询银川到北京的车票")["name"] == "ticket.realtime"
    assert adapters.match_granted("m-ticket", "查一下今天的高铁")["name"] == "ticket.realtime"


def test_match_granted_ignores_single_generic_keyword(temp_db):
    db.capability_upsert("m-ticket2", "ticket.realtime", status="granted")
    assert adapters.match_granted("m-ticket2", "这张发票怎么开") is None
    assert adapters.match_granted("m-ticket2", "今天好累") is None


def test_match_granted_requires_granted_status(temp_db):
    assert adapters.match_granted("m-missing", "查询银川到北京的车票") is None


def test_invoke_requires_grant(temp_db):
    out = asyncio.run(adapters.invoke("ticket.realtime", {"query": "上海到北京"}, sid="s1"))
    assert out["ok"] is False
    assert out["error_kind"] == "not_granted"


def test_invoke_uses_manifest_adapter_and_writes_audit(temp_db, monkeypatch):
    async def fake(query, params):
        return {"query": query, "results": [{"title": "时刻表", "url": "https://example.com"}]}

    monkeypatch.setitem(adapters.ADAPTERS, "ticket_public_info", fake)
    db.capability_upsert("s2", "ticket.realtime", status="granted")

    out = asyncio.run(adapters.invoke("ticket.realtime", {"query": "上海到北京"}, sid="s2"))
    assert out["ok"] is True
    assert out["data"]["results"][0]["title"] == "时刻表"
    assert out["realtime"] is False
    assert "不是实时余票" in out["disclosure"]

    rows = db.tool_invocations_recent("capability:ticket.realtime")
    assert len(rows) == 1 and rows[0]["ok"] == 1


def test_ticket_adapter_retries_with_targeted_query_and_merges(temp_db, monkeypatch):
    from src.skills import search_tools

    calls = []

    async def fake_search(query, limit=5, sources=None):
        calls.append(query)
        if len(calls) == 1:
            results = [search_tools.SearchResult(
                title="D1058 银川到清河", url="https://a",
                snippet="D1058 次 14:24 发车，20:42 到")]
        else:
            results = [search_tools.SearchResult(
                title="K1178 银川到北京西", url="https://b",
                snippet="K1178 次 13:56 发车，次日 09:07 到，19 小时 11 分，硬卧 280.5 元")]
        return search_tools.SearchResponse(
            query=query, results=results, total=len(results), source="fake")

    monkeypatch.setattr(search_tools, "web_search", fake_search)
    db.capability_upsert("s10", "ticket.realtime", status="granted")
    ticket_extract.clear_cache()

    out = asyncio.run(adapters.invoke(
        "ticket.realtime", {"query": "银川到北京的车票"}, sid="s10"))

    assert len(calls) == 2
    assert "车次 时刻表 票价" in calls[1]
    trains = {t["code"]: t for t in out["data"]["trains"]}
    assert set(trains) == {"D1058", "K1178"}
    assert trains["K1178"]["duration"] == "19小时11分"
    assert trains["K1178"]["prices"] == ["硬卧 280.5 元"]


def test_ticket_adapter_skips_retry_when_fields_are_complete(temp_db, monkeypatch):
    from src.skills import search_tools

    calls = []

    async def fake_search(query, limit=5, sources=None):
        calls.append(query)
        results = [search_tools.SearchResult(
            title=f"G{i} 银川到北京", url=f"https://x{i}",
            snippet=f"G{i} 次 08:0{i} 发车，12:0{i} 到，4 小时，二等座 100 元")
            for i in range(1, 4)]
        return search_tools.SearchResponse(
            query=query, results=results, total=len(results), source="fake")

    monkeypatch.setattr(search_tools, "web_search", fake_search)
    db.capability_upsert("s11", "ticket.realtime", status="granted")
    ticket_extract.clear_cache()

    out = asyncio.run(adapters.invoke(
        "ticket.realtime", {"query": "银川到北京的车票"}, sid="s11"))

    assert len(calls) == 1
    assert len(out["data"]["trains"]) == 3


def test_ticket_adapter_skips_retry_when_budget_is_short(monkeypatch):
    """剩余预算不够时不再补检索，避免整个能力调用超时。"""
    from src.skills import search_tools

    calls = []

    async def fake_search(query, limit=5, sources=None):
        calls.append(query)
        results = [search_tools.SearchResult(
            title="D1058", url="https://a",
            snippet="D1058 次 14:24 发车，20:42 到")]
        return search_tools.SearchResponse(
            query=query, results=results, total=1, source="fake")

    monkeypatch.setattr(search_tools, "web_search", fake_search)
    ticket_extract.clear_cache()

    out = asyncio.run(adapters._ticket_public_info(
        "银川到北京", {"_budget": 0.01}))

    assert len(calls) == 1
    assert out["trains"][0]["code"] == "D1058"


def test_stored_old_manifest_adapter_does_not_override_code(temp_db):
    """旧授权记录里存过旧 adapter，升级后必须按新实现走。"""
    db.capability_upsert("s9", "ticket.realtime", status="granted",
                         manifest={"adapter": "web_public_info"})
    cap = capability.get_capability("ticket.realtime", "s9")
    assert cap["manifest"]["adapter"] == "ticket_public_info"
    assert cap["manifest"]["realtime"] is False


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

    monkeypatch.setitem(adapters.ADAPTERS, "ticket_public_info", fake)
    db.capability_upsert(
        "s5", "ticket.realtime", status="granted",
        manifest={"adapter": "ticket_public_info", "rate_limit": 1},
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
        manifest={"adapter": "ticket_public_info", "timeout": 0.05},
    )
    monkeypatch.setitem(adapters.ADAPTERS, "ticket_public_info", slow)
    out = asyncio.run(adapters.invoke("ticket.realtime", {"query": "a"}, sid="s6"))
    assert out["error_kind"] == "timeout"

    async def empty(query, params):
        return {"results": []}

    monkeypatch.setitem(adapters.ADAPTERS, "ticket_public_info", empty)
    db.capability_upsert(
        "s7", "ticket.realtime", status="granted",
        manifest={"adapter": "ticket_public_info"},
    )
    out = asyncio.run(adapters.invoke("ticket.realtime", {"query": "a"}, sid="s7"))
    assert out["ok"] is False and out["error_kind"] == "empty"


def test_missing_query_and_blocked(temp_db):
    db.capability_upsert("s8", "ticket.realtime", status="granted")
    out = asyncio.run(adapters.invoke("ticket.realtime", {}, sid="s8"))
    assert out["error_kind"] == "missing_param"

    out = asyncio.run(adapters.invoke("presence.physical", {"query": "来我家"}, sid="s8"))
    assert out["error_kind"] == "unavailable"
