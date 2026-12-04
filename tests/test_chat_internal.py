"""内部调用（主动消息 / 事件提醒）不应污染用户历史与学习链路。"""
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    from src import db
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "echo.db")
    db.init_db()
    return db


def test_internal_chat_does_not_save_user_message(temp_db, monkeypatch):
    import src.server as server
    from src import llm

    seen = {}

    async def fake_stream(messages, **kwargs):
        # 内部指令只作为临时上下文发给模型，不写入数据库
        seen["last"] = messages[-1]
        yield "好呀"

    async def fake_extract(*args, **kwargs):
        seen["extracted"] = True

    monkeypatch.setattr(llm, "chat_stream", fake_stream)
    monkeypatch.setattr(server, "_extract_and_save_facts", fake_extract)

    client = TestClient(server.app)
    resp = client.post("/api/chat", json={
        "sid": "internal-test",
        "message": "你现在要主动提醒对方：明天有件事——去牙医复诊。",
        "system_prompt": "你是她。",
        "internal": True,
    })
    assert resp.status_code == 200
    assert "好呀" in resp.text

    # 指令送到了模型，但没有落成用户消息
    assert seen["last"]["role"] == "user"
    assert "主动提醒" in seen["last"]["content"]
    rows = temp_db.messages_load_recent("internal-test", limit=10)
    assert [r["role"] for r in rows] == ["assistant"]
    assert "extracted" not in seen
