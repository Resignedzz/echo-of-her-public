"""已授权能力接入聊天路由：匹配、优先级、失败降级。"""
import asyncio

import pytest

from src import capability_adapters as adapters, db
from src.skills import skill_router


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "echo.db")
    db.init_db()
    adapters._RATE.clear()
    return db


def _fake_adapter(monkeypatch, results):
    async def fake(query, params):
        return {"query": query, "results": results}

    monkeypatch.setitem(adapters.ADAPTERS, "ticket_public_info", fake)


def test_granted_capability_is_used_in_chat(temp_db, monkeypatch):
    _fake_adapter(monkeypatch, [
        {"title": "上海到北京高铁时刻", "snippet": "每日多趟", "url": "https://example.com/a"},
    ])
    db.capability_upsert("s1", "ticket.realtime", status="granted")

    routed = asyncio.run(skill_router.route_and_run("s1", "帮我看看高铁票吧"))
    assert routed["skill"] == "capability:ticket.realtime"
    assert "上海到北京高铁时刻" in routed["injection"]
    assert "不是实时余票" in routed["injection"]
    assert routed["meta"]["confidence"] == 1.0


def test_capability_takes_precedence_over_generic_researcher(temp_db, monkeypatch):
    _fake_adapter(monkeypatch, [{"title": "时刻表", "snippet": "", "url": ""}])
    db.capability_upsert("s1", "ticket.realtime", status="granted")

    routed = asyncio.run(skill_router.route_and_run("s1", "帮我查一下高铁票"))
    assert routed["skill"] == "capability:ticket.realtime"


def test_no_grant_falls_back_to_normal_chat(temp_db):
    assert asyncio.run(skill_router.route_and_run("s2", "高铁票还有吗")) is None


def test_single_keyword_does_not_trigger_capability(temp_db, monkeypatch):
    _fake_adapter(monkeypatch, [{"title": "x", "snippet": "", "url": ""}])
    db.capability_upsert("s3", "ticket.realtime", status="granted")
    assert asyncio.run(skill_router.route_and_run("s3", "发票怎么开")) is None


def test_adapter_failure_falls_back_silently(temp_db, monkeypatch):
    _fake_adapter(monkeypatch, [])
    db.capability_upsert("s4", "ticket.realtime", status="granted")
    assert asyncio.run(skill_router.route_and_run("s4", "帮我看看高铁票吧")) is None


def test_capability_without_adapter_is_not_routed(temp_db):
    db.capability_upsert("s5", "booking.purchase", status="granted")
    assert adapters.match_granted("s5", "帮我订酒店买票") is None
    assert adapters.match_granted("s5", "高铁票") is None
