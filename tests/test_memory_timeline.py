"""情景记忆 V1：来源原话、时间线排序、编辑、置顶与忘记。"""
import pytest

from src import db


@pytest.fixture
def mem_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "timeline.db")
    db.init_db()
    return tmp_path


def _row(fact_id):
    conn = db.get_db()
    try:
        return dict(conn.execute(
            "SELECT * FROM memory_facts WHERE id=?", (fact_id,)
        ).fetchone())
    finally:
        conn.close()


def test_save_persists_source_and_event_type(mem_db):
    db.facts_save(
        "s1", "我下周要面试", category="work",
        source_excerpt="我下周三要去面试", event_type="event", event_at="2026-12-09",
    )

    items = db.facts_timeline("s1")
    assert len(items) == 1
    assert items[0]["source_excerpt"] == "我下周三要去面试"
    assert items[0]["event_type"] == "event"
    assert items[0]["event_at"] == "2026-12-09"
    assert items[0]["pinned"] == 0


def test_batch_derives_event_type_and_source(mem_db):
    db.facts_save_batch(
        "s1",
        [
            {"fact": "上周去了杭州", "category": "experience"},
            {"fact": "喜欢喝美式", "category": "preference"},
            {"fact": "下周三要面试", "category": "work", "event_at": "2026-12-09"},
        ],
        source_excerpt="我上周去杭州玩了，平时喜欢喝美式",
    )

    items = {item["fact"]: item for item in db.facts_timeline("s1")}
    assert items["上周去了杭州"]["event_type"] == "event"
    assert items["喜欢喝美式"]["event_type"] == "fact"
    assert items["喜欢喝美式"]["source_excerpt"] == "我上周去杭州玩了，平时喜欢喝美式"
    assert items["下周三要面试"]["event_at"] == "2026-12-09"


def test_timeline_orders_pinned_first(mem_db):
    db.facts_save("s1", "记忆 A")
    db.facts_save("s1", "记忆 B")

    items = db.facts_timeline("s1")
    assert [item["fact"] for item in items] == ["记忆 B", "记忆 A"]

    assert db.facts_update("s1", items[1]["id"], pinned=True)
    items = db.facts_timeline("s1")
    assert items[0]["fact"] == "记忆 A"
    assert items[0]["pinned"] == 1


def test_update_content_category_and_importance(mem_db):
    db.facts_save("s1", "旧内容")
    fact_id = db.facts_timeline("s1")[0]["id"]

    assert db.facts_update(
        "s1", fact_id,
        fact="新内容", category="preference", importance=0.9, pinned=True,
    )

    row = _row(fact_id)
    assert row["fact"] == "新内容"
    assert row["category"] == "preference"
    assert row["importance"] == pytest.approx(0.9)
    assert row["pinned"] == 1


def test_update_rejects_empty_content_and_unknown_id(mem_db):
    db.facts_save("s1", "内容")
    fact_id = db.facts_timeline("s1")[0]["id"]

    assert db.facts_update("s1", fact_id, fact="   ") is False
    assert db.facts_update("s1", 99999, fact="不存在") is False
    assert _row(fact_id)["fact"] == "内容"


def test_forget_hides_from_timeline_and_load(mem_db):
    db.facts_save("s1", "会淡出的记忆")
    fact_id = db.facts_timeline("s1")[0]["id"]

    assert db.facts_forget("s1", fact_id)
    assert db.facts_timeline("s1") == []
    assert all(item["id"] != fact_id for item in db.facts_load("s1"))
    assert db.facts_search("s1", ["淡出"]) == []
    assert db.facts_stats("s1")["total"] == 0
    assert _row(fact_id)["status"] == "faded"
    assert db.facts_forget("s1", fact_id) is False


def test_old_rows_get_safe_defaults(mem_db):
    import time

    conn = db.get_db()
    try:
        conn.execute(
            "INSERT OR IGNORE INTO sessions (id, name, created_at, last_active) VALUES ('s1','她',?,?)",
            (time.time(), time.time()),
        )
        conn.execute(
            "INSERT INTO memory_facts (session_id, fact, category, importance, ref_count, ts) "
            "VALUES ('s1','旧记忆','general',0.5,1,?)",
            (time.time(),),
        )
        conn.commit()
    finally:
        conn.close()

    item = db.facts_timeline("s1")[0]
    assert item["source_excerpt"] == ""
    assert item["pinned"] == 0
    assert item["event_type"] == "fact"
    assert item["event_at"] == ""


def test_extract_facts_parses_event_at(monkeypatch):
    from src import llm

    captured = {}

    def fake_chat(messages, **kwargs):
        captured["prompt"] = messages[0]["content"]
        return (
            '[{"fact":"下周三面试","category":"work","event_at":"2026-12-09"},'
            '{"fact":"喜欢美式","category":"preference","event_at":"不是日期"}]'
        )

    monkeypatch.setattr(llm, "chat_once", fake_chat)
    facts = llm.extract_facts("我下周三面试", "加油")

    assert facts[0]["event_at"] == "2026-12-09"
    assert "event_at" not in facts[1]
    assert "今天是" in captured["prompt"]


def test_timeline_api_and_actions(mem_db):
    from fastapi.testclient import TestClient

    from src.server import app

    db.facts_save("s1", "接口记忆", source_excerpt="用户原话")
    client = TestClient(app)

    body = client.get("/api/timeline", params={"sid": "s1"}).json()
    assert body["ok"] is True
    fact_id = body["items"][0]["id"]

    resp = client.post("/api/facts/update", json={
        "sid": "s1", "id": fact_id, "fact": "改过的记忆", "pinned": True,
    })
    assert resp.status_code == 200
    assert client.get("/api/timeline", params={"sid": "s1"}).json()["items"][0]["fact"] == "改过的记忆"

    resp = client.post("/api/facts/forget", json={"sid": "s1", "id": fact_id})
    assert resp.status_code == 200
    assert client.get("/api/timeline", params={"sid": "s1"}).json()["items"] == []

    assert client.post("/api/facts/forget", json={"sid": "s1", "id": 99999}).status_code == 404
