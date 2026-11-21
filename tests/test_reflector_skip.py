"""复盘跳过测试：验收/重放批次不再生成 tip。"""
from src.skills import skill_reflector


def test_should_reflect_skips_validation_batches():
    for sid in ("replay-20261121-01", "m2-causal-01", "p2-live-20261121-01"):
        assert skill_reflector.should_reflect(sid) is False
    for sid in ("", "default", "user-001", "chat-abc123"):
        assert skill_reflector.should_reflect(sid) is True


def test_reflect_skips_before_calling_llm(monkeypatch):
    called = []
    monkeypatch.setattr(
        skill_reflector, "reflect_execution",
        lambda *a, **k: called.append(1) or [],
    )

    skill_reflector.reflect_after_execution(
        "researcher", True, 0.9, 1, 0, 5.0, "", sid="replay-20261121-01",
    )

    assert called == []


def test_reflect_runs_for_real_session(monkeypatch):
    called = []
    monkeypatch.setattr(skill_reflector.db, "skill_tips_list", lambda **k: [])
    monkeypatch.setattr(
        skill_reflector, "reflect_execution",
        lambda *a, **k: called.append(1) or [],
    )

    skill_reflector.reflect_after_execution(
        "researcher", True, 0.9, 1, 0, 5.0, "", sid="user-001",
    )

    assert called == [1]
