"""P2.4 低分样本生成 draft 候选 tip 的边界测试。"""
import json

import pytest

import src.db as db
from src import llm
from src.tools import tip_candidates


@pytest.fixture()
def temp_db(tmp_path, monkeypatch):
    path = tmp_path / "echo.db"
    monkeypatch.setattr(db, "DB_PATH", path)
    db.init_db()
    return path


def _add_low_score():
    payload = {
        "skill": "coder",
        "turn_id": "turn-1",
        "user_msg": "写一个单词统计脚本",
        "reply": "可以使用字典统计，需要我贴代码吗？",
        "reference": "完整代码",
        "score": 0.4,
        "issues": ["没有交付完整代码"],
        "feedback": "应直接给出可运行代码",
    }
    return db.review_queue_add("real-user", "low_score_trace", payload), payload


def test_low_score_prompt_uses_defect_not_execution_metrics(monkeypatch):
    captured = {}

    def fake_chat_once(messages, **kwargs):
        captured["prompt"] = messages[0]["content"]
        return '{"tips":[{"situation":"用户要求代码时","tip":"直接交付完整可运行代码","confidence":0.8}]}'

    monkeypatch.setattr(llm, "chat_once", fake_chat_once)
    tips = llm.reflect_low_score_review({
        "skill": "coder",
        "user_msg": "写代码",
        "reply": "只讲思路",
        "issues": ["缺少代码"],
        "score": 0.4,
    })

    assert tips[0]["confidence"] == 0.8
    assert "写代码" in captured["prompt"]
    assert "缺少代码" in captured["prompt"]
    assert "迭代次数：" not in captured["prompt"]
    assert "耗时：" not in captured["prompt"]


def test_candidate_is_draft_and_source_review_is_untouched(temp_db, monkeypatch):
    case_id, original = _add_low_score()
    monkeypatch.setattr(tip_candidates, "reflect_low_score_review", lambda *a, **k: [{
        "situation": "用户要求写代码",
        "tip": "直接交付完整可运行代码，不用追问替代交付",
        "confidence": 0.8,
    }])

    result = tip_candidates.generate_candidate(case_id)

    assert result["status"] == "draft"
    assert db.skill_tips_get(result["tip_id"])["status"] == "draft"
    assert db.skill_tips_load_active("coder") == []
    source = db.review_queue_get(case_id)
    assert source["status"] == "pending"
    assert json.loads(source["payload"]) == original
    queued = json.loads(db.review_queue_get(result["review_id"])["payload"])
    assert queued["source_review_id"] == case_id
    assert queued["source_turn_id"] == "turn-1"
    assert queued["candidate_only"] is True


def test_same_source_does_not_generate_duplicate_candidate(temp_db, monkeypatch):
    case_id, _ = _add_low_score()
    monkeypatch.setattr(tip_candidates, "reflect_low_score_review", lambda *a, **k: [{
        "situation": "用户要求写代码",
        "tip": "直接交付完整可运行代码",
        "confidence": 0.8,
    }])

    first = tip_candidates.generate_candidate(case_id)
    second = tip_candidates.generate_candidate(case_id)

    assert second == {"case_id": case_id, "status": "duplicate", "review_id": first["review_id"]}
    assert len(db.skill_tips_list()) == 1


def test_no_tip_leaves_no_candidate_rows(temp_db, monkeypatch):
    case_id, _ = _add_low_score()
    monkeypatch.setattr(tip_candidates, "reflect_low_score_review", lambda *a, **k: [])

    assert tip_candidates.generate_candidate(case_id)["status"] == "no_tip"
    assert db.skill_tips_list() == []
    assert len(db.review_queue_list()) == 1
