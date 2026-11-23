"""M3 坏 tip 自动降级：只依据真实使用的注入/结果事件，不碰小样本分数。"""
import pytest

from src import db
from src.learning_scheduler import demote_bad_tips
from src.skills.skill_router import mark_reask, mark_rejection


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "echo.db")
    db.init_db()
    return db


def _make_tip(skill="researcher"):
    return db.skill_tips_save(skill, "查资料", "先给结论再列来源", status="active")


def _inject(tip_id, turns, sid="s1", skill="researcher"):
    for i in range(turns):
        db.tip_events_save_injected(f"t{i}", sid, skill, [tip_id])


def test_demotes_persistently_failing_tip(temp_db):
    tip_id = _make_tip()
    _inject(tip_id, 5)
    for t in ("t0", "t1", "t2"):
        db.tip_events_save_outcome(t, 0.0, "用户否定")
    assert demote_bad_tips() == [tip_id]
    row = db.skill_tips_get(tip_id)
    assert row["status"] == "draft"
    assert abs(row["confidence"] - 0.3) < 1e-6
    journal = db.learning_journal_list(limit=10)
    assert any("自动降级" in (r["output_summary"] or "") for r in journal)


def test_not_demoted_without_enough_injections(temp_db):
    tip_id = _make_tip()
    _inject(tip_id, 4)
    for t in ("t0", "t1", "t2"):
        db.tip_events_save_outcome(t, 0.0, "用户否定")
    assert demote_bad_tips() == []
    assert db.skill_tips_get(tip_id)["status"] == "active"


def test_not_demoted_with_good_scores(temp_db):
    tip_id = _make_tip()
    _inject(tip_id, 5)
    db.tip_events_save_outcome("t0", 0.0, "用户否定")
    db.tip_events_save_outcome("t1", 0.0, "用户否定")
    db.tip_events_save_outcome("t2", 0.9, "采纳")
    assert demote_bad_tips() == []
    assert db.skill_tips_get(tip_id)["status"] == "active"


def test_demote_is_idempotent(temp_db):
    tip_id = _make_tip()
    _inject(tip_id, 5)
    for t in ("t0", "t1", "t2"):
        db.tip_events_save_outcome(t, 0.0, "用户否定")
    demote_bad_tips()
    before = len(db.learning_journal_list(limit=100))
    assert demote_bad_tips() == []
    assert len(db.learning_journal_list(limit=100)) == before


def test_replay_sessions_do_not_count(temp_db):
    """小样本 A/B 重放的注入与低分不参与自动降级。"""
    tip_id = _make_tip()
    _inject(tip_id, 5, sid="replay-ab-1")
    for t in ("t0", "t1", "t2"):
        db.tip_events_save_outcome(t, 0.0, "重放低分")
    assert demote_bad_tips() == []
    assert db.skill_tips_get(tip_id)["status"] == "active"


def test_mark_rejection_records_tip_outcome(temp_db):
    sid = "s-reject"
    tip_id = _make_tip()
    db.tip_events_save_injected("turn1", sid, "researcher", [tip_id])
    db.learning_journal_save(sid, "route", "skill", "researcher", "调用 researcher", 1)
    mark_rejection(sid, "不对，这不是我要的")
    outcomes = [e for e in db.tip_events_turn("turn1") if e["event"] == "outcome"]
    assert len(outcomes) == 1
    assert outcomes[0]["score"] == 0.0


def test_mark_reask_records_tip_outcome(temp_db):
    sid = "s-reask"
    tip_id = _make_tip()
    db.messages_save(sid, "user", "帮我查一下 Python 3.13 的新特性")
    db.tip_events_save_injected("turn2", sid, "researcher", [tip_id])
    db.learning_journal_save(sid, "route", "skill", "researcher", "调用 researcher", 1)
    db.messages_save(sid, "user", "Python 3.13 的新特性有哪些")
    mark_reask(sid, "Python 3.13 的新特性有哪些")
    outcomes = [e for e in db.tip_events_turn("turn2") if e["event"] == "outcome"]
    assert len(outcomes) == 1
    assert outcomes[0]["score"] == 0.0
    assert "重问" in outcomes[0]["detail"]
