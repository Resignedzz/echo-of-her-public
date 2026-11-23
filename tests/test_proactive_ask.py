"""P4.2 主动提问：知识空白计数→L2 待审→批准备好→弹出与冷却→拒绝不再问。"""
import pytest

from src import db
from src.learning_scheduler import LearningScheduler


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "echo.db")
    db.init_db()
    return db


@pytest.fixture
def scheduler(temp_db):
    return LearningScheduler()


def _fill_msgs(sid, n=4, start=0):
    for i in range(start, start + n):
        db.messages_save(sid, "user" if i % 2 == 0 else "assistant", f"消息 {i}")


def _distill_with_gaps(monkeypatch, topics):
    def fake(msgs, known):
        return {"facts": [], "patterns": [], "preferences": [],
                "gaps": [{"topic": t, "times": 1} for t in topics]}
    monkeypatch.setattr("src.learning_scheduler.llm.distill_session", fake)


def test_gap_below_threshold_not_queued(scheduler, monkeypatch):
    _distill_with_gaps(monkeypatch, ["苔藓微景观"])
    _fill_msgs("s1")
    scheduler._distill("s1")
    gaps = db.knowledge_gaps_list("s1")
    assert len(gaps) == 1 and gaps[0]["count"] == 1 and gaps[0]["status"] == "open"
    pending = [r for r in db.review_queue_list(status="pending", limit=50)
               if r["kind"] == "proactive_question"]
    assert pending == []


def test_gap_threshold_reached_enters_review(scheduler, monkeypatch):
    _distill_with_gaps(monkeypatch, ["苔藓微景观"])
    _fill_msgs("s1")
    scheduler._distill("s1")
    _fill_msgs("s1", start=4)
    scheduler._distill("s1")
    gaps = db.knowledge_gaps_list("s1")
    assert gaps[0]["count"] == 2 and gaps[0]["status"] == "pending_review"
    assert "苔藓微景观" in gaps[0]["question"]
    pending = [r for r in db.review_queue_list(status="pending", limit=50)
               if r["kind"] == "proactive_question"]
    assert len(pending) == 1
    import json
    payload = pending[0]["payload"]
    if isinstance(payload, str):
        payload = json.loads(payload)
    assert payload["gap_id"] == gaps[0]["id"]


def test_l1_grant_arms_without_review(scheduler, monkeypatch):
    db.grants_upsert("proactive.ask", "L1")
    _distill_with_gaps(monkeypatch, ["苔藓微景观"])
    _fill_msgs("s1")
    scheduler._distill("s1")
    _fill_msgs("s1", start=4)
    scheduler._distill("s1")
    gaps = db.knowledge_gaps_list("s1")
    assert gaps[0]["status"] == "armed"
    pending = [r for r in db.review_queue_list(status="pending", limit=50)
               if r["kind"] == "proactive_question"]
    assert pending == []


def test_pop_armed_returns_once_then_cools_down(scheduler, monkeypatch):
    db.grants_upsert("proactive.ask", "L1")
    _distill_with_gaps(monkeypatch, ["苔藓微景观"])
    _fill_msgs("s1")
    scheduler._distill("s1")
    _fill_msgs("s1", start=4)
    scheduler._distill("s1")
    question = scheduler.pop_proactive_question("s1")
    assert question and "苔藓微景观" in question
    assert db.knowledge_gaps_list("s1")[0]["status"] == "asked"
    assert scheduler.pop_proactive_question("s1") is None  # 已问过+冷却


def test_rejected_gap_never_asked(scheduler, monkeypatch):
    _distill_with_gaps(monkeypatch, ["苔藓微景观"])
    _fill_msgs("s1")
    scheduler._distill("s1")
    _fill_msgs("s1", start=4)
    scheduler._distill("s1")
    gap = db.knowledge_gaps_list("s1")[0]
    # 拒绝路径与 server /api/learning/review/reject 一致：置为 asked
    db.knowledge_gaps_set_status(gap["id"], "asked")
    assert scheduler.pop_proactive_question("s1") is None


def test_few_messages_do_not_distill(scheduler, monkeypatch):
    _distill_with_gaps(monkeypatch, ["苔藓微景观"])
    _fill_msgs("s1", n=2)
    scheduler._distill("s1")
    assert db.knowledge_gaps_list("s1") == []
