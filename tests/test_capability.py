"""能力清单（D）：声明、缺口识别、申请与批准装配。"""
import json

import pytest

from src import capability, db


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "echo.db")
    db.init_db()
    return db


def test_catalog_marks_what_she_can_and_cannot_do(temp_db):
    caps = {c["name"]: c for c in capability.list_capabilities()}
    assert caps["research.web"]["status"] == "available"
    assert caps["ticket.realtime"]["status"] == "missing"
    assert caps["booking.purchase"]["risk"] == "high"
    assert caps["presence.physical"]["category"] == "presence"


def test_detect_capability_gap_for_ticket_request(temp_db):
    cap = capability.detect_gap("帮我看看高铁票吧", "这个我帮不上忙哦，得你自己来")
    assert cap and cap["name"] == "ticket.realtime"


def test_available_skills_are_not_treated_as_gaps(temp_db):
    assert capability.detect_gap("帮我写个代码", "这个我帮不上忙") is None
    assert capability.detect_gap("今天好累啊", "我帮不上忙") is None
    assert capability.detect_gap("帮我看看高铁票吧", "好的，我这就帮你看") is None


def test_capture_request_creates_pending_capability(temp_db):
    sid = "cap-request"
    rid = capability.capture_request(sid, "帮我看看高铁票吧", "这个我帮不上忙哦，得你自己来")
    assert rid
    item = db.review_queue_get(rid)
    assert item["kind"] == "capability_request"
    payload = json.loads(item["payload"])
    assert payload["capability"] == "ticket.realtime"
    assert db.capability_get(sid, "ticket.realtime")["status"] == "pending"

    # 同一能力存在待审申请时不重复写
    assert capability.capture_request(sid, "帮我看看高铁票吧", "这个我帮不上忙哦") is None


def test_capture_request_skips_non_production_session(temp_db):
    assert capability.capture_request("replay-cap", "帮我看看高铁票吧", "我帮不上忙") is None


def test_approve_grants_capability_and_queues_learning(temp_db):
    sid = "cap-approve"
    rid = capability.capture_request(sid, "帮我看看高铁票吧", "这个我帮不上忙哦，得你自己来")
    result = capability.apply_approved(db.review_queue_get(rid))
    assert db.capability_get(sid, "ticket.realtime")["status"] == "granted"
    assert result["learn_topic"]
    assert any(g["topic"] for g in db.knowledge_gaps_list(sid))
    assert "已授权" in result["note"]


def test_presence_cannot_be_granted(temp_db):
    sid = "cap-presence"
    result = capability.apply_approved({
        "sid": sid,
        "kind": "capability_request",
        "payload": {"capability": "presence.physical"},
    })
    assert db.capability_get(sid, "presence.physical")["status"] == "blocked"
    assert result["learn_topic"] == ""
    assert "现实限制" in result["note"]


def test_capability_prompt_says_what_she_can_do_first(temp_db):
    block = capability.build_capability_block("cap-prompt")
    assert "【你的能力清单】" in block
    assert "现在能做" in block
    assert "票务信息查询" in block
    assert "不要只回「帮不上」" in block
    assert len(block) <= capability.MAX_PROMPT_CHARS


def test_capability_prompt_distinguishes_live_granted(temp_db):
    """已授权且装配了适配器的能力，必须被描述成「可直接调用」，且不截断指令。"""
    sid = "cap-live"
    db.capability_upsert(sid, "ticket.realtime", status="granted")
    block = capability.build_capability_block(sid)
    assert "可直接调用" in block
    assert "必须基于资料回答" in block
    assert "不要说「查不了」" in block
    assert not block.endswith("…")


def test_bare_imperative_ticket_query_creates_pending_request(temp_db):
    """线上回归：直接祈使句「查询…车票」被拒后，必须留下待批能力申请。"""
    sid = "cap-imperative"
    message = "查询今天银川到北京的车票"
    reply = ("这个我现在真查不了呀，票务信息查询还没接上数据源，我这边拿不到实时车次和余票。\n\n"
             "我能帮的是：帮你整理查询思路，或者帮你写个提醒清单。要不要我去申请一下票务查询的能力？")
    cap = capability.detect_gap(message, reply)
    assert cap and cap["name"] == "ticket.realtime"
    rid = capability.capture_request(sid, message, reply)
    assert rid
    assert db.capability_get(sid, "ticket.realtime")["status"] == "pending"
    payload = json.loads(db.review_queue_get(rid)["payload"])
    assert payload["capability"] == "ticket.realtime"


def test_reject_returns_capability_to_missing(temp_db):
    sid = "cap-reject"
    capability.capture_request(sid, "帮我看看高铁票吧", "这个我帮不上忙哦")
    capability.mark_rejected(sid, "ticket.realtime")
    assert db.capability_get(sid, "ticket.realtime")["status"] == "missing"


def test_manual_request_grants_and_returns_learning_topic(temp_db):
    sid = "cap-manual"
    result = capability.request_capability(sid, "ticket.realtime")
    assert result["ok"] is True
    assert result["status"] == "granted"
    assert result["learn_topic"]
    assert db.capability_get(sid, "ticket.realtime")["status"] == "granted"


def test_manual_request_is_idempotent(temp_db):
    sid = "cap-manual-dup"
    capability.request_capability(sid, "ticket.realtime")
    again = capability.request_capability(sid, "ticket.realtime")
    assert again["ok"] is True
    assert again["status"] == "granted"
    assert not again.get("learn_topic")


def test_manual_request_rejects_presence_and_unknown(temp_db):
    assert capability.request_capability("cap-manual-p", "presence.physical")["ok"] is False
    assert capability.request_capability("cap-manual-p", "not.exist")["ok"] is False


def test_manual_request_keeps_pending_status(temp_db):
    sid = "cap-manual-pending"
    capability.capture_request(sid, "帮我看看高铁票吧", "这个我帮不上忙哦")
    result = capability.request_capability(sid, "ticket.realtime")
    assert result["ok"] is True
    assert result["status"] == "pending"


def test_api_approve_pending_capability(temp_db):
    """能力页「批准」按钮：直接落地同名待批申请，无待批时返回 404。"""
    from fastapi.testclient import TestClient
    from src.server import app

    client = TestClient(app)
    sid = "cap-api-approve"
    capability.capture_request(sid, "帮我看看高铁票吧", "这个我帮不上忙哦")

    resp = client.post("/api/capabilities/ticket.realtime/approve", json={"sid": sid})
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True and body["status"] == "granted"
    assert db.capability_get(sid, "ticket.realtime")["status"] == "granted"
    # 待批已消费，重复批准返回 404
    again = client.post("/api/capabilities/ticket.realtime/approve", json={"sid": sid})
    assert again.status_code == 404
    # 不影响其他会话
    assert client.post("/api/capabilities/ticket.realtime/approve",
                       json={"sid": "other-sid"}).status_code == 404

