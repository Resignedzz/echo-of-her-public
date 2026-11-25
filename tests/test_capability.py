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

