"""P4 技能编排：草案 L2 待审、批准≠执行、变量替换与失败中止。"""
import asyncio

import pytest
from types import SimpleNamespace

from src import db
from src.skills import skill_orchestrator as orch


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "echo.db")
    db.init_db()
    return db


def _spec():
    return {
        "kind": "skill_orchestration",
        "version": 1,
        "name": "research_then_write",
        "query": "HTTP 缓存",
        "steps": [
            {"id": "s1", "skill": "researcher", "input": "${query}",
             "params": {"query": "${query}"}},
            {"id": "s2", "skill": "writer", "input": "根据资料写成短文：${s1.output}",
             "params": {"topic": "HTTP 缓存", "length": "short", "materials": "${s1.output}"}},
        ],
    }


def _ok(output):
    return SimpleNamespace(success=True, output=output, error="")


def test_validate_accepts_legal_spec():
    assert orch.validate_spec(_spec()) == []


def test_validate_rejects_unregistered_skill_and_forward_ref():
    bad = _spec()
    bad["steps"] = [{"id": "s1", "skill": "shell", "input": "${s9.output}"}]
    errors = orch.validate_spec(bad)
    assert any("未注册" in e for e in errors)
    assert any("非法引用" in e for e in errors)


def test_validate_rejects_missing_required_params():
    bad = _spec()
    bad["steps"][1]["params"] = {"length": "short"}
    errors = orch.validate_spec(bad)
    assert any("params.topic" in e for e in errors)


def test_validate_rejects_wrong_kind_and_empty_steps():
    assert orch.validate_spec({"kind": "x", "version": 1, "steps": []})
    assert orch.validate_spec(dict(_spec(), version=2))


def test_create_draft_enters_pending_queue(temp_db):
    result = orch.create_draft("s1", _spec())
    assert result["ok"] and result["status"] == "pending"
    row = orch._load_review(result["id"])
    assert row["kind"] == "skill_orchestration"
    assert row["payload"]["name"] == "research_then_write"


def test_create_draft_rejects_invalid_spec(temp_db):
    result = orch.create_draft("s1", {"kind": "x"})
    assert not result["ok"] and result["errors"]


def test_create_draft_respects_l0_grant(temp_db):
    db.grants_upsert("skill.orchestrate", "L0")
    result = orch.create_draft("s1", _spec())
    assert not result["ok"]


def test_run_rejects_pending_draft(temp_db):
    rid = orch.create_draft("s1", _spec())["id"]
    result = asyncio.run(orch.run_approved(rid))
    assert not result["ok"] and "未批准" in result["error"]


def test_run_executes_approved_steps_in_order(temp_db, monkeypatch):
    calls = []

    async def fake(skill, ctx, **params):
        calls.append((skill, ctx.user_input, params))
        return _ok("资料A" if skill == "researcher" else "短文B")

    monkeypatch.setattr(orch.skill_manager, "execute_skill", fake)
    rid = orch.create_draft("s1", _spec())["id"]
    db.review_queue_resolve(rid, "approved")

    result = asyncio.run(orch.run_approved(rid))
    assert result["ok"] and result["output"] == "短文B"
    assert calls[0][0] == "researcher"
    assert calls[0][2]["query"] == "HTTP 缓存"
    assert calls[1][0] == "writer"
    assert "资料A" in calls[1][1]
    assert calls[1][2]["materials"] == "资料A"
    assert calls[1][2]["topic"] == "HTTP 缓存"
    journal = db.learning_journal_list(limit=10)
    assert sum(1 for r in journal if r["kind"] == "orchestration") == 2


def test_run_aborts_on_failed_step(temp_db, monkeypatch):
    calls = []

    async def fake(skill, ctx, **params):
        calls.append(skill)
        return SimpleNamespace(success=False, output="", error="检索失败")

    monkeypatch.setattr(orch.skill_manager, "execute_skill", fake)
    rid = orch.create_draft("s1", _spec())["id"]
    db.review_queue_resolve(rid, "approved")

    result = asyncio.run(orch.run_approved(rid))
    assert not result["ok"] and "s1" in result["error"]
    assert calls == ["researcher"]  # 第二步不再执行
    journal = db.learning_journal_list(limit=5)
    assert any(r["kind"] == "orchestration" and "编排步骤失败" in (r["output_summary"] or "")
               for r in journal)


def test_run_rejects_unknown_id(temp_db):
    result = asyncio.run(orch.run_approved(9999))
    assert not result["ok"]


# ── P4.3 聊天入口：复合意图识别（纯函数） ──

def test_suggest_matches_compound_intent():
    spec = orch.suggest_for_message("帮我查一下 HTTP 缓存的最新实践，然后整理成一篇文章")
    assert spec is not None
    assert [s["skill"] for s in spec["steps"]] == ["researcher", "writer"]
    assert orch.validate_spec(spec) == []


def test_suggest_matches_reversed_order():
    assert orch.suggest_for_message("先调研一下竞品动态再写个总结") is not None


def test_suggest_ignores_single_skill_query():
    assert orch.suggest_for_message("HTTP 缓存是什么") is None
    assert orch.suggest_for_message("帮我查一下明天天气") is None


def test_suggest_ignores_chitchat():
    assert orch.suggest_for_message("今天好累啊") is None
    assert orch.suggest_for_message("") is None


def test_suggest_ignores_overlong_message():
    assert orch.suggest_for_message("查一下资料然后写个总结" + "嗯" * 130) is None


def test_suggest_does_not_enqueue(temp_db):
    orch.suggest_for_message("查一下 HTTP 缓存然后整理成文")
    pending = [r for r in db.review_queue_list(status="pending", limit=50)
               if r["kind"] == "skill_orchestration"]
    assert pending == []
