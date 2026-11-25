"""P2 tip 注入追踪与归因报告测试。"""
import asyncio
import time

import pytest

import src.db as db
from src import tip_tracking
from src.skills import skill_router, skill_manager
from src.skills.base_skill import Skill, SkillResult
from src.tools.tip_audit import build_report


@pytest.fixture()
def temp_db(tmp_path, monkeypatch):
    path = tmp_path / "echo.db"
    monkeypatch.setattr(db, "DB_PATH", path)
    db.init_db()
    return path


def test_injected_events_are_idempotent(temp_db):
    assert db.tip_events_save_injected("t1", "s1", "writer", [1, 2, 2]) == 2
    assert db.tip_events_save_injected("t1", "s1", "writer", [1, 2]) == 0

    events = db.tip_events_turn("t1")
    assert len(events) == 2
    assert {e["tip_id"] for e in events} == {1, 2}
    assert all(e["event"] == "injected" for e in events)


def test_outcome_only_for_injected_tips(temp_db):
    db.tip_events_save_injected("t1", "s1", "writer", [1, 2])
    db.tip_events_save_injected("t2", "s1", "writer", [3])

    assert db.tip_events_save_outcome("t1", 0.8, "pass") == 2
    assert db.tip_events_save_outcome("t1", 0.8, "pass") == 0

    outcomes = [e for e in db.tip_events_turn("t1") if e["event"] == "outcome"]
    assert {e["tip_id"] for e in outcomes} == {1, 2}
    assert all(e["score"] == 0.8 for e in outcomes)
    assert [e for e in db.tip_events_turn("t2") if e["event"] == "outcome"] == []


def test_record_injection_requires_bound_turn(temp_db):
    assert tip_tracking.record_injection("writer", [{"id": 1}]) == 0
    assert db.tip_events_turn("t1") == []


def test_record_injection_uses_bound_turn(temp_db):
    token = tip_tracking.bind_turn("t1", "s1", "writer")
    try:
        # 技能不匹配时不记录
        assert tip_tracking.record_injection("researcher", [{"id": 9}]) == 0
        assert tip_tracking.record_injection("writer", [{"id": 1}, {"id": 2}]) == 2
    finally:
        tip_tracking.reset_turn(token)

    assert tip_tracking.current_turn() is None
    assert {e["tip_id"] for e in db.tip_events_turn("t1")} == {1, 2}


def test_route_and_run_binds_turn_for_injection(temp_db, monkeypatch):
    """turn_id 能穿过 route_and_run → registry → 技能执行，注入事件落到本轮。"""
    async def fake_execute(skill_name, ctx, **params):
        tip_tracking.record_injection(skill_name, [{"id": 7}])
        return SkillResult(success=True, output="ok")

    class FakeResearcher(Skill):
        name = "researcher"
        display_name = "研究员"
        params_schema = {"query": {"type": "string", "required": True}}

        async def _execute(self, ctx, **params):
            return await fake_execute(self.name, ctx, **params)

    # 统一工具层需要技能已注册；测试不跑 lifespan，这里补一个最小技能
    skill_manager.register(FakeResearcher())
    monkeypatch.setattr(skill_manager, "execute_skill", fake_execute)
    try:
        routed = asyncio.run(
            skill_router.route_and_run("s1", "帮我查一下北京天气", turn_id="t1")
        )
    finally:
        skill_manager.unregister("researcher")

    assert routed["skill"] == "researcher"
    assert {e["tip_id"] for e in db.tip_events_turn("t1")} == {7}


def test_check_writes_outcome_for_injected_tips(temp_db, monkeypatch):
    """判分结束后，本轮注入过的 tip 会补写 outcome 事件。"""
    import src.server as server

    db.tip_events_save_injected("t1", "s1", "writer", [1])

    async def fake_run_background(fn, *args, **kwargs):
        return {"score": 0.75, "passed": True, "issues": [], "feedback": ""}

    monkeypatch.setattr(server.llm, "run_background", fake_run_background)
    asyncio.run(
        server._check_and_trace("s1", "t1", "写点东西", "writer", "", "回复")
    )

    outcomes = [e for e in db.tip_events_turn("t1") if e["event"] == "outcome"]
    assert len(outcomes) == 1
    assert outcomes[0]["score"] == 0.75
    assert outcomes[0]["detail"] == "pass"


def test_report_aggregates_injection_and_baseline(temp_db):
    tip_id = db.skill_tips_save("writer", "写作", "先自检再交付", 0.8, status="active")
    db.tip_events_save_injected("t1", "s1", "writer", [tip_id])
    db.tip_events_save_outcome("t1", 0.9, "pass")
    db.tip_events_save_injected("t2", "s1", "writer", [tip_id])
    db.tip_events_save_outcome("t2", 0.4, "low")

    conn = db.get_db()
    conn.execute(
        "INSERT INTO thought_trace "
        "(turn_id, sid, step, kind, ref, content, score, created_at) "
        "VALUES (?,?,?,?,?,?,?,?)",
        ("t3", "s1", 5, "check", "writer", "{}", 0.7, time.time()),
    )
    conn.commit()
    conn.close()

    report = build_report(temp_db, days=30)
    item = report["tips"][0]

    assert item["id"] == tip_id
    assert item["injected_turns"] == 2
    assert item["outcome_turns"] == 2
    assert item["pass_rate"] == 0.5
    assert item["avg_score"] == 0.65
    assert report["baseline_by_skill"]["writer"]["turns"] == 1
    assert report["zero_injection"] == []
    assert report["zero_pass"] == []


def test_learning_tips_process_switch(temp_db, tmp_path, monkeypatch):
    """对照进程禁用全部学习经验，且不改 tip 状态、不写注入事件。"""
    from src.skills.skill_growth import SkillGrowthEngine

    tip_id = db.skill_tips_save("coder", "写代码", "直接交付完整代码", 0.9, status="active")
    engine = SkillGrowthEngine(tmp_path / "growth")

    monkeypatch.setenv("ECHO_LEARNING_TIPS", "0")
    token = tip_tracking.bind_turn("off", "s1", "coder")
    try:
        assert engine.get_optimized_prompt("coder", "base") == "base"
    finally:
        tip_tracking.reset_turn(token)
    assert db.tip_events_turn("off") == []

    monkeypatch.setenv("ECHO_LEARNING_TIPS", "1")
    token = tip_tracking.bind_turn("on", "s1", "coder")
    try:
        prompt = engine.get_optimized_prompt("coder", "base")
    finally:
        tip_tracking.reset_turn(token)
    assert "直接交付完整代码" in prompt
    assert {e["tip_id"] for e in db.tip_events_turn("on")} == {tip_id}
    assert db.skill_tips_get(tip_id)["status"] == "active"


def test_tip_merge_combines_evidence_and_checks_skill(temp_db):
    keep_id = db.skill_tips_save("researcher", "官方来源", "优先检索官方资料", 0.9, status="active")
    drop_id = db.skill_tips_save("researcher", "引用", "保留同轮引用编号", 0.8, status="active")
    other_id = db.skill_tips_save("coder", "代码", "直接交付完整代码", 0.7, status="active")

    with pytest.raises(ValueError, match="同技能"):
        db.skill_tips_merge(keep_id, other_id, "无效合并")

    merged = db.skill_tips_merge(keep_id, drop_id, "合并后来源与引用规则", "检索并引用")

    assert merged["id"] == keep_id
    assert merged["tip"] == "合并后来源与引用规则"
    assert merged["situation"] == "检索并引用"
    assert merged["confidence"] == 0.9
    assert merged["evidence_count"] == 2
    assert db.skill_tips_get(drop_id)["status"] == "retired"
    assert [row["id"] for row in db.skill_tips_load_active("researcher")] == [keep_id]


def test_active_tip_injection_limit_is_centralized(temp_db):
    texts = ["先列提纲再写作", "核对事实与来源", "控制段落长度", "提供完整示例", "检查结尾是否自然"]
    ids = [
        db.skill_tips_save("writer", "写作", text, confidence, status="active")
        for text, confidence in zip(texts, (0.9, 0.8, 0.7, 0.6, 0.5))
    ]

    rows = db.skill_tips_load_active("writer", limit=5)

    assert len(rows) == db.MAX_TIP_INJECTIONS_PER_SKILL == 3
    assert [row["id"] for row in rows] == ids[:3]


def test_convergence_preserves_review_and_tip_events(temp_db):
    from src.tools.tip_converge import apply_convergence

    keep_id = db.skill_tips_save("researcher", "官方来源", "优先定位官方文档", 0.9, status="active")
    drop_id = db.skill_tips_save("researcher", "引用", "保留本轮引用与链接", 0.9, status="active")
    retire_id = db.skill_tips_save("coder", "代码", "输出可运行代码", 0.9, status="active")
    review_id = db.review_queue_add("real-user", "low_score_trace", {
        "skill": "researcher", "turn_id": "turn-1", "score": 0.4,
    })
    original_review = db.review_queue_get(review_id)
    db.tip_events_save_injected("turn-1", "real-user", "researcher", [drop_id])
    db.tip_events_save_outcome("turn-1", 0.8, "pass")

    kwargs = {
        "keep_id": keep_id,
        "drop_id": drop_id,
        "merged_tip": "合并后来源规则",
        "merged_situation": "需要来源的检索任务",
        "retire_ids": [retire_id],
        "reason": "内容重叠，减少 prompt 污染",
    }
    preview = apply_convergence(**kwargs, dry_run=True)
    assert preview["dry_run"] is True
    assert preview["after"] is None
    assert db.skill_tips_get(drop_id)["status"] == "active"
    assert db.skill_tips_get(retire_id)["status"] == "active"

    report = apply_convergence(**kwargs)

    assert db.skill_tips_get(keep_id)["evidence_count"] == 2
    assert db.skill_tips_get(drop_id)["status"] == "retired"
    assert db.skill_tips_get(retire_id)["status"] == "retired"
    assert db.review_queue_get(review_id) == original_review
    assert len(db.tip_events_turn("turn-1")) == 2
    journals = [row for row in db.learning_journal_list(limit=10) if row["kind"] == "converge"]
    assert len(journals) == 2
    assert len(report["before"]) == len(report["after"]) == 3
