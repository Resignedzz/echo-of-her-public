"""M4：开口前需求预测与下一句对照的测试。"""
import time

import pytest

from src import db
from src import need_predict as np


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "echo.db")
    db.init_db()
    return db


# (消息, 期望需求)
LABELED = [
    ("帮我查一下明天的天气", "advice"),
    ("这件事该怎么办", "advice"),
    ("推荐几本科幻小说", "advice"),
    ("Python 排序怎么写", "advice"),
    ("今天好累啊", "company"),
    ("我有点难过", "company"),
    ("陪我聊会儿吧", "company"),
    ("在吗", "company"),
    ("晚安", "company"),
    ("我睡不着", "company"),
    ("谢谢你听我说", "company"),
    ("嗯嗯", "neutral"),
    ("今天星期二", "neutral"),
    ("我去洗澡了", "neutral"),
    ("番茄鸡蛋面听起来不错", "neutral"),
    ("", "unknown"),
]


@pytest.mark.parametrize("msg,expected", LABELED)
def test_classify_need(msg, expected):
    assert np.classify_need(msg) == expected


def _seed(sid, messages):
    db.session_get_or_create(sid)
    for m in messages:
        db.messages_save(sid, "user", m)
        db.messages_save(sid, "assistant", "嗯，我在。")


def test_predicts_continuation_of_advice(temp_db):
    sid = "m4-predict-advice"
    _seed(sid, ["帮我查一下天气", "帮我再查查明天"])
    pred = np.predict_next_need(sid, "t1", hour=15)
    assert pred and pred["need"] == "advice"
    assert "任务" in pred["basis"]
    assert 0.5 <= pred["confidence"] <= 0.8


def test_predicts_continuation_of_company(temp_db):
    sid = "m4-predict-company"
    _seed(sid, ["今天好累啊", "我有点难过"])
    pred = np.predict_next_need(sid, "t1", hour=15)
    assert pred and pred["need"] == "company"
    assert "情绪" in pred["basis"]


def test_late_night_neutral_prefers_company(temp_db):
    sid = "m4-predict-late"
    _seed(sid, ["今天星期二", "我去洗澡了"])
    late = np.predict_next_need(sid, "t1", hour=2)
    assert late["need"] == "company" and "深夜" in late["basis"]

    # 上一条预测还没等到下一句，不会重复写
    assert np.predict_next_need(sid, "t1", hour=15) is None


def test_daytime_neutral_stays_neutral(temp_db):
    sid = "m4-predict-neutral"
    _seed(sid, ["今天星期二", "我去洗澡了"])
    pred = np.predict_next_need(sid, "t1", hour=15)
    assert pred["need"] == "neutral"
    assert "中性" in pred["basis"]


def test_resolve_matches_and_unknown(temp_db):
    sid = "m4-resolve"
    _seed(sid, ["帮我查一下资料"])
    pred = np.predict_next_need(sid, "t1", hour=15)
    row = np.resolve_pending(sid, "推荐几本书", "t2")
    assert row["actual"] == "advice" and row["matched"] == 1
    assert row["resolved_at"]
    # 没有待对照的预测时，再调用不应报错
    assert np.resolve_pending(sid, "今天好累", "t3") is None

    pred2 = np.predict_next_need(sid, "t3", hour=15)
    row2 = np.resolve_pending(sid, "嗯嗯", "t4")
    assert row2["actual"] == "neutral" and row2["matched"] == 0

    pred3 = np.predict_next_need(sid, "t5", hour=15)
    row3 = np.resolve_pending(sid, "", "t6")
    assert row3["actual"] == "unknown" and row3["matched"] is None
    assert len({pred["id"], pred2["id"], pred3["id"]}) == 3


def test_production_flag_excludes_test_sessions(temp_db):
    sid_test = "m4-test-flag"
    _seed(sid_test, ["帮我查一下资料"])
    np.predict_next_need(sid_test, "t1", hour=15)
    assert db.need_prediction_list(sid=sid_test)[0]["production"] == 0

    sid_real = "user-real-flag"
    _seed(sid_real, ["帮我查一下资料"])
    np.predict_next_need(sid_real, "t1", hour=15)
    assert db.need_prediction_list(sid=sid_real)[0]["production"] == 1


def test_metrics_counts_only_production_and_evaluable(temp_db):
    # 真实会话：一命中、一无法分类
    sid = "user-metrics"
    _seed(sid, ["帮我查一下资料"])
    db.need_prediction_add(sid, "t1", "advice", 0.6, "test", production=1)
    db.need_prediction_resolve(db.need_prediction_list(sid=sid)[0]["id"], "advice")
    db.need_prediction_add(sid, "t2", "neutral", 0.4, "test", production=1)
    db.need_prediction_resolve(db.need_prediction_list(sid=sid)[0]["id"], "unknown")

    # v1 旧口径：保留审计，但不计入 v2 指标
    db.need_prediction_add(sid, "t0", "company", 0.5, "test",
                          production=1, label_version=1)
    db.need_prediction_resolve(db.need_prediction_list(sid=sid)[0]["id"], "company")

    # 受控测试会话：不计入
    db.need_prediction_add("m4-metrics", "t3", "company", 0.5, "test", production=0)
    db.need_prediction_resolve(db.need_prediction_list(sid="m4-metrics")[0]["id"], "advice")

    m = np.metrics(days=1)
    assert m["total"] == 2
    assert m["resolved"] == 2
    assert m["unknown"] == 1
    assert m["evaluable"] == 1
    assert m["hits"] == 1
    assert m["accuracy"] == 1.0
    assert m["binary_evaluable"] == 1
    assert m["binary_accuracy"] == 1.0
    assert m["company_share"] == 0.0
    assert m["predicted"] == {"advice": 1, "company": 0, "neutral": 1}


def test_no_prediction_without_user_message(temp_db):
    db.session_get_or_create("m4-empty")
    assert np.predict_next_need("m4-empty", "t1") is None
