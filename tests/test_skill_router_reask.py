"""P0 重问识别与失败归因测试。

20 组人工标注对（10 重问 / 10 换话题）用于验收识别率；
另用临时库验证归因落库、换话题不误判、重复归因去重。
"""
import pytest

from src import db
from src.skills.skill_router import is_reask, mark_reask, reask_score

# (上一轮用户消息, 本轮用户消息, 是否重问)
LABELED_PAIRS = [
    # ── 重问：近似原句 ──
    ("帮我查一下 Python 3.13 的新特性", "帮我查一下 Python 3.13 的新特性", True),
    ("查一下今天北京的天气", "查一下今天北京天气怎么样？", True),
    ("Python 3.13 有什么新特性", "Python 3.13 的新特性有哪些", True),
    ("怎么注册微信开放平台账号", "微信开放平台账号怎么注册", True),
    ("写一份周报模板", "周报模板再写一份", True),
    ("翻译这段文字成英文", "把这段文字翻译成英文", True),
    # ── 重问：换说法 + 重问口癖 ──
    ("帮我查一下胃溃疡吃什么药", "你还没回答我，胃溃疡吃什么药", True),
    ("怎么做番茄炒蛋", "我问的是番茄炒蛋怎么做", True),
    ("Rust 的所有权机制是什么", "重新解释一下 Rust 所有权", True),
    ("推荐几部科幻电影", "重新推荐几部科幻电影", True),
    # ── 换话题：不应判重问 ──
    ("帮我查一下 Python 3.13 的新特性", "今天好累啊", False),
    ("查一下今天北京的天气", "你觉得我该不该换工作", False),
    ("帮我搜一下最新的 AI 新闻", "晚安啦", False),
    ("写一份周报模板", "陪我聊会儿天吧", False),
    ("翻译这段文字成英文", "你为什么这么可爱", False),
    ("Rust 的所有权机制是什么", "周末打算宅在家", False),
    ("怎么注册微信开放平台账号", "我有点难过", False),
    ("帮我查一下胃溃疡吃什么药", "今天心情超好哈哈哈", False),
    ("推荐几部科幻电影", "在吗", False),
    ("怎么做番茄炒蛋", "抱抱", False),
]


@pytest.mark.parametrize("prev,cur,expected", LABELED_PAIRS)
def test_reask_labeled_pairs(prev, cur, expected):
    assert is_reask(prev, cur) is expected, (
        f"prev={prev!r} cur={cur!r} score={reask_score(prev, cur):.3f}"
    )


def test_reask_accuracy_meets_gate():
    hits = sum(1 for prev, cur, expected in LABELED_PAIRS if is_reask(prev, cur) is expected)
    accuracy = hits / len(LABELED_PAIRS)
    assert accuracy >= 0.8, f"重问识别率 {accuracy:.0%} 未达 80% 门禁"


def test_new_task_with_reword_cue_is_not_reask():
    """带"重新"的新任务（相似度低）不应被误判成重问。"""
    assert not is_reask("写一份周报模板", "帮我重新写一份简历")


def test_short_or_empty_messages_are_not_reask():
    assert not is_reask("帮我查一下天气", "在吗")
    assert not is_reask("", "帮我查一下天气")
    assert reask_score("", "帮我查一下天气") == 0.0


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "echo.db")
    db.init_db()
    return db


def _seed_skill_turn(sid, reply="抱歉，我没查到相关资料，只翻到几个不相关的页面。"):
    db.messages_save(sid, "user", "帮我查一下 Python 3.13 的新特性")
    db.messages_save(sid, "assistant", reply)
    db.learning_journal_save(sid, "route", "skill", "researcher", "调用 researcher：5 条素材", 1)


def test_mark_reask_writes_fail_attribution(temp_db):
    sid = "test-reask"
    _seed_skill_turn(sid)
    db.messages_save(sid, "user", "Python 3.13 的新特性有哪些")
    mark_reask(sid, "Python 3.13 的新特性有哪些")
    rows = db.learning_journal_list(sid=sid)
    fails = [r for r in rows if r["scope"] == "fail"]
    assert len(fails) == 1
    assert fails[0]["input_range"] == "researcher"
    assert "重问" in fails[0]["output_summary"]


def test_mark_reask_ignores_topic_switch(temp_db):
    sid = "test-reask-switch"
    _seed_skill_turn(sid)
    db.messages_save(sid, "user", "今天好累啊")
    mark_reask(sid, "今天好累啊")
    rows = db.learning_journal_list(sid=sid)
    assert not any(r["scope"] == "fail" for r in rows)


def test_mark_reask_does_not_duplicate_attribution(temp_db):
    sid = "test-reask-twice"
    _seed_skill_turn(sid)
    db.messages_save(sid, "user", "Python 3.13 的新特性有哪些")
    mark_reask(sid, "Python 3.13 的新特性有哪些")
    mark_reask(sid, "Python 3.13 的新特性有哪些")
    rows = db.learning_journal_list(sid=sid)
    assert sum(1 for r in rows if r["scope"] == "fail") == 1


def test_mark_reask_requires_previous_skill_run(temp_db):
    sid = "test-reask-no-skill"
    db.messages_save(sid, "user", "帮我查一下 Python 3.13 的新特性")
    db.messages_save(sid, "user", "Python 3.13 的新特性有哪些")
    mark_reask(sid, "Python 3.13 的新特性有哪些")
    rows = db.learning_journal_list(sid=sid)
    assert not any(r["scope"] == "fail" for r in rows)


def test_mark_reask_skips_when_previous_reply_succeeded(temp_db):
    """线上回归：上一轮技能已正常回答，用户只是再问一遍，不能记成失败。"""
    sid = "test-reask-success"
    _seed_skill_turn(sid, reply="我查到了：Python 3.13 新增了 JIT、自由线程等特性。")
    db.messages_save(sid, "user", "Python 3.13 的新特性有哪些")
    mark_reask(sid, "Python 3.13 的新特性有哪些")
    rows = db.learning_journal_list(sid=sid)
    assert not any(r["scope"] == "fail" for r in rows)


def test_mark_reask_capability_uses_invocation_outcome(temp_db):
    """能力类：以工具调用结果为准，成功调用后的重复提问不记失败。"""
    sid_ok = "test-reask-cap-ok"
    db.messages_save(sid_ok, "user", "帮我查询今天银川到北京的车票")
    db.learning_journal_save(sid_ok, "route", "skill", "capability:ticket.realtime", "已查到", 1)
    db.tool_invocation_add(sid_ok, "capability:ticket.realtime", "capability", ok=True)
    mark_reask(sid_ok, "查询银川到北京的车票")
    assert not any(r["scope"] == "fail" for r in db.learning_journal_list(sid=sid_ok))

    sid_fail = "test-reask-cap-fail"
    db.messages_save(sid_fail, "user", "帮我查询今天银川到北京的车票")
    db.learning_journal_save(sid_fail, "route", "skill", "capability:ticket.realtime", "空结果", 1)
    db.tool_invocation_add(sid_fail, "capability:ticket.realtime", "capability",
                           ok=False, error_kind="empty")
    mark_reask(sid_fail, "查询银川到北京的车票")
    fails = [r for r in db.learning_journal_list(sid=sid_fail) if r["scope"] == "fail"]
    assert len(fails) == 1 and fails[0]["input_range"] == "capability:ticket.realtime"
