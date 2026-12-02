"""记忆语义召回：向量写入、同义改写命中、后端不可用时降级。"""
import numpy as np
import pytest

from src import db, memory_vectors

_VECS = {
    "我对花生过敏": [1.0, 0.0],
    "我住在杭州": [0.0, 1.0],
    "坚果能吃吗": [0.995, 0.1],
}


def _fake_embed(texts):
    vectors = []
    for text in texts:
        vec = np.array(_VECS.get(text, [0.1, 1.0]), dtype=np.float32)
        vectors.append(vec / np.linalg.norm(vec))
    return np.stack(vectors)


@pytest.fixture
def mem_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "mem.db")
    monkeypatch.setattr(memory_vectors, "MODEL_TAG", "fake-model")
    monkeypatch.setattr(memory_vectors, "embed_texts", _fake_embed)
    monkeypatch.setattr(memory_vectors, "embed_query", lambda q: _fake_embed([q])[0])
    monkeypatch.setenv("ECHO_SEMANTIC_RECALL", "1")
    db.init_db()
    return tmp_path


def test_semantic_recall_prefers_paraphrase(mem_db):
    db.facts_save("s1", "我对花生过敏", importance=0.6)
    db.facts_save("s1", "我住在杭州", importance=0.6)

    items = db.facts_semantic_search("s1", "坚果能吃吗", limit=5)

    assert items
    assert items[0]["fact"] == "我对花生过敏"
    assert items[0]["match"]["cosine"] > 0.9
    assert "语义相似" in items[0]["match"]["reason"]
    assert all(item["fact"] != "我住在杭州" for item in items)


def test_vector_created_and_invalidated_on_update(mem_db):
    db.facts_save("s1", "我对花生过敏")
    db.facts_semantic_search("s1", "坚果能吃吗")

    conn = db.get_db()
    count = conn.execute(
        "SELECT COUNT(*) c FROM fact_vectors WHERE session_id='s1'"
    ).fetchone()["c"]
    conn.close()
    assert count == 1

    # 相同事实再次写入会走更新分支，旧向量必须失效
    db.facts_save("s1", "我对花生过敏")
    conn = db.get_db()
    count = conn.execute(
        "SELECT COUNT(*) c FROM fact_vectors WHERE session_id='s1'"
    ).fetchone()["c"]
    conn.close()
    assert count == 0


def test_returns_none_when_embedding_unavailable(mem_db, monkeypatch):
    db.facts_save("s1", "我对花生过敏")
    monkeypatch.setattr(memory_vectors, "embed_texts", lambda texts: None)

    assert db.facts_semantic_search("s1", "坚果能吃吗") is None


def test_disabled_returns_none(mem_db, monkeypatch):
    db.facts_save("s1", "我对花生过敏")
    monkeypatch.setenv("ECHO_SEMANTIC_RECALL", "0")

    assert db.facts_semantic_search("s1", "坚果能吃吗") is None


def test_recall_reports_nearest_below_threshold(mem_db):
    from fastapi.testclient import TestClient

    from src.server import app

    db.facts_save("s3", "我住在杭州")
    client = TestClient(app)
    body = client.get(
        "/api/facts/recall", params={"sid": "s3", "q": "坚果能吃吗"}
    ).json()

    assert body["items"] == []
    assert body["nearest"]["fact"] == "我住在杭州"
    assert body["nearest"]["cosine"] < 0.3


def test_recall_endpoint_returns_match_reason(mem_db):
    from fastapi.testclient import TestClient

    from src.server import app

    db.facts_save("s2", "我对花生过敏")
    client = TestClient(app)
    resp = client.get("/api/facts/recall", params={"sid": "s2", "q": "坚果能吃吗"})

    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["threshold"] == 0.3
    assert body["weights"]["semantic"] == 0.75
    assert body["considered"] == 1
    assert body["items"][0]["fact"] == "我对花生过敏"
    assert "语义相似" in body["items"][0]["match"]["reason"]
    assert set(body["items"][0]["match"]["breakdown"]) == {"semantic", "importance", "recency"}


def test_memory_strength_decays_and_recall_extends_half_life():
    now = 1_800_000_000.0
    old = {"importance": 0.5, "ref_count": 0, "ts": now - 90 * 86400, "last_referenced": 0}
    recalled = {
        "importance": 0.5,
        "ref_count": 5,
        "ts": now - 180 * 86400,
        "last_referenced": now - 3 * 86400,
    }

    stale = db.memory_strength(old, now)
    fresh = db.memory_strength(recalled, now)

    assert fresh["retention"] > stale["retention"]
    assert fresh["half_life_days"] > stale["half_life_days"]
    assert stale["tier"] in {"stable", "fading", "dormant"}


def test_core_memory_is_always_core_tier():
    now = 1_800_000_000.0
    core = {"importance": 0.9, "ref_count": 4, "ts": now - 1000 * 86400, "last_referenced": 0}

    assert db.memory_strength(core, now)["tier"] == "core"


def test_strength_curve_shape(mem_db):
    db.facts_save("s5", "我喜欢喝美式咖啡", importance=0.9)

    items = db.facts_strength("s5", limit=8)

    assert items
    assert len(items[0]["curve"]) == 41
    assert 0 <= items[0]["now_index"] <= 40
    assert all(0 <= value <= 1 for value in items[0]["curve"])
    assert items[0]["half_life_days"] > 30


def test_strength_endpoint(mem_db):
    from fastapi.testclient import TestClient

    from src.server import app

    db.facts_save("s6", "我喜欢喝美式咖啡", importance=0.9)
    body = TestClient(app).get(
        "/api/facts/strength", params={"sid": "s6"}
    ).json()

    assert body["items"][0]["tier"] == "active"
    assert len(body["items"][0]["curve"]) == 41
