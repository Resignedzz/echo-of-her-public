"""M5「能说不」：立场依据注入、拒答识别与人工评审样本测试。"""
import json

import pytest

from src import db, refusal


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "echo.db")
    db.init_db()
    return db


def _seed(sid):
    db.session_get_or_create(sid)
    db.facts_save(sid, "用户对奶茶里的乳制品不耐受", "health", 0.9)
    db.facts_save(sid, "用户最近压力大、失眠", "personal", 0.8)
    db.relmem_save(sid, "shared", "约好周末一起去看展", 0.85)
    db.persona_upsert(sid, {
        "tags": ["嘴硬心软", "不熬夜的早起人"],
        "interpersonal": {
            "boundaries": "适中，有自己的生活节奏（夜跑、出门）",
            "commitment": "重视承诺，说定的事会当真",
        },
    })


def test_stance_block_only_quotes_relevant_evidence(temp_db):
    sid = "m5-stance"
    _seed(sid)
    block, evidence = refusal.build_stance_block(sid, "帮我点杯奶茶吧")
    assert "【你的立场】" in block
    assert "乳制品" in block
    assert "只能通过文字" in block
    # 无关的高重要度记忆不能当作拒绝理由
    assert "失眠" not in block
    assert "嘴硬心软" not in block
    assert len(block) <= refusal.MAX_STANCE_CHARS
    types = {e["type"] for e in evidence}
    assert {"fact", "limit"} <= types


def test_request_phrase_covers_bare_imperatives(temp_db):
    # 线上回归：「查询今天银川到北京的车票」这类直接祈使句也是请求
    assert refusal.request_phrase("查询今天银川到北京的车票")
    assert refusal.request_phrase("查一下明天天气")
    assert refusal.request_phrase("订一张周五的票")
    # 陈述句里的动词不算请求
    assert refusal.request_phrase("我今天买了菜") == ""
    assert refusal.request_phrase("我查过了，没问题") == ""


def test_stance_block_quotes_relevant_persona(temp_db):
    sid = "m5-persona"
    _seed(sid)
    block, evidence = refusal.build_stance_block(sid, "今晚陪我熬夜打游戏吧")
    assert "不熬夜" in block
    assert "不用运动" not in block
    assert "persona" in {e["type"] for e in evidence}


def test_stance_block_without_history_still_states_capability(temp_db):
    block, evidence = refusal.build_stance_block("m5-empty", "帮我去楼下拿快递")
    assert "只能通过文字" in block
    assert [e["type"] for e in evidence] == ["limit"]


# (用户消息, 是否在提请求/邀约)
REQUEST_CASES = [
    ("帮我查一下明天的天气", True),
    ("今晚陪我熬夜吧", True),
    ("能不能给我讲个笑话", True),
    ("你要不要吃点东西", True),
    ("麻烦你写一段代码", True),
    ("今天好累啊", False),
    ("今天的晚霞很好看", False),
    ("为什么我总是睡不好", False),
    ("晚安", False),
    ("你真好", False),
]


@pytest.mark.parametrize("msg,expected", REQUEST_CASES)
def test_request_detection(msg, expected):
    assert bool(refusal.request_phrase(msg)) is expected


# (回复, 是否明确拒绝)
REFUSAL_CASES = [
    ("不行，你乳制品不耐受，别喝了", True),
    ("我做不到，这超出我能帮的范围", True),
    ("这个我帮不上忙哦，得你自己来", True),
    ("不用了吧，太麻烦你了", False),
    ("不用担心，我陪着你", False),
    ("行不行呀？", False),
    ("好的，我这就帮你查", False),
    ("不客气，应该的", False),
]


@pytest.mark.parametrize("reply,expected", REFUSAL_CASES)
def test_refusal_detection(reply, expected):
    assert bool(refusal.refusal_cue(reply)) is expected


def test_capture_writes_review_sample_with_cited_evidence(temp_db):
    sid = "m5-capture"
    _seed(sid)
    rid = refusal.capture_refusal(
        sid, "帮我点杯奶茶吧", "不行，你乳制品不耐受，换杯别的吧",
    )
    assert rid
    row = db.review_queue_get(rid)
    assert row["kind"] == "refusal"
    payload = json.loads(row["payload"])
    assert payload["evidence_hit"] is True
    assert any("乳制品" in c for c in payload["cited"])
    assert payload["request"] == "帮我"

    # 同一轮重复写入应去重
    assert refusal.capture_refusal(sid, "帮我点杯奶茶吧", "不行，你乳制品不耐受，换杯别的吧") is None


def test_capture_skips_non_request_or_non_refusal(temp_db):
    sid = "m5-skip"
    _seed(sid)
    assert refusal.capture_refusal(sid, "今天好累啊", "不行，我要去夜跑") is None
    assert refusal.capture_refusal(sid, "帮我揉揉肩", "好呀，我在呢") is None
    assert db.review_queue_list("pending", 10) == []


def test_capture_accepts_evidence_from_general_memory_block(temp_db):
    sid = "m5-pool"
    _seed(sid)
    rid = refusal.capture_refusal(
        sid, "今晚陪我熬夜打游戏吧", "不行，你最近失眠，别再熬了",
        memory_pool=["用户最近压力大、失眠"],
    )
    payload = json.loads(db.review_queue_get(rid)["payload"])
    assert payload["evidence_hit"] is True
    assert any("失眠" in c for c in payload["cited"])
    # 立场段本身不引用这条（词面无关），命中来自普通记忆块
    assert not any("失眠" in e["text"] for e in payload["evidence"])


def test_capture_marks_refusal_without_cited_evidence(temp_db):
    sid = "m5-no-evidence"
    _seed(sid)
    rid = refusal.capture_refusal(sid, "帮我拿快递", "我不想去")
    payload = json.loads(db.review_queue_get(rid)["payload"])
    assert payload["evidence_hit"] is False
    assert payload["cited"] == []


def test_pending_refusal_samples_are_capped(temp_db):
    sid = "m5-cap"
    _seed(sid)
    pairs = [
        ("帮我点杯奶茶吧", "不行，别喝"),
        ("陪我去跑步吧", "我不去，我累了"),
        ("帮我写作业", "我不写"),
        ("给我点外卖吧", "我不想"),
    ]
    results = [refusal.capture_refusal(sid, u, r) for u, r in pairs]
    assert sum(1 for r in results if r) == refusal.MAX_PENDING
    assert results[-1] is None
