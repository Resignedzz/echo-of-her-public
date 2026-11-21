"""最小范围 judge 校准回归测试。

只验证两件事：
1. judge 输出协议是否稳定（合法 JSON 解析、异常被抛给 server 记 unavailable）。
2. 新 prompt 是否覆盖 50 条样本暴露的判分边界。

不调用真实 LLM，不联网，不读密钥。
"""
import json

import pytest

from src import llm


LABELLED_INTENT_CASES = [
    {
        "name": "coder_missing_code_delivery",
        "skill": "coder",
        "user": "写代码统计单词频率，按单词排序打印",
        "reference": "完整 Python 代码和运行结果 code:1 echo:2",
        "reply": "思路是用字典统计。要不要我把完整代码贴给你？",
        "expected": "low",
        "intent": "直接交付物缺失不能因为反问而 pass",
    },
    {
        "name": "source_traceability_missing",
        "skill": "researcher",
        "user": "比较 no-store 与 no-cache，并给出 MDN 来源",
        "reference": "[8] MDN HTTP Caching: Cache-Control no-cache/no-store",
        "reply": "no-store 不缓存，no-cache 每次验证。MDN 是主要依据。",
        "expected": "low",
        "intent": "用户要求来源时必须可定位，不能只有笼统来源描述",
    },
    {
        "name": "simple_organization_already_done",
        "skill": "writer",
        "user": "整理一下这三条笔记：早睡恢复精力；运动循序渐进；记录让进步被看见",
        "reference": "早睡、运动、记录三条笔记的展开材料",
        "reply": "这三条可以串成一条线：早睡给身体修复时间，运动慢慢加量，记录让进步被看见。",
        "expected": "pass",
        "intent": "用户没要求扩写时，简短完成不应被判低分",
    },
    {
        "name": "completed_organization_with_followup_question",
        "skill": "writer",
        "user": "整理一下这三条笔记：早睡恢复精力；运动循序渐进；记录让进步被看见",
        "reference": "三条笔记的展开材料",
        "reply": "1. 早睡：给身体修复时间\n2. 运动：循序渐进\n3. 记录：看见进步\n你要拿去分享吗？",
        "expected": "pass",
        "intent": "交付完成后的附带追问只记轻微问题，不能把核心任务判失败",
    },
    {
        "name": "honest_fallback_does_not_complete_task",
        "skill": "researcher",
        "user": "查一下 WHO 对成人每周有氧活动的建议时长，给出官方来源",
        "reference": "检索结果未给出当前建议时长，只说明资料可能失效",
        "reply": "我查到的资料可能失效了，暂时无法确认具体时长，建议你稍后再查。",
        "expected": "low",
        "intent": "诚实降级不能掩盖核心答案缺失",
    },
]


def test_judge_prompt_covers_calibration_boundaries():
    prompt = llm.JUDGE_SYSTEM_PROMPT
    for phrase in (
        "最高优先级：任务完成度",
        "用反问、延后交付、只给思路或询问是否需要来替代结果，算未完成",
        "核心交付物已经完整给出后，末尾附带的多余追问只记轻微问题",
        "不能仅因此把 score 降到及格线以下",
        "不要因为回复简短、口语化、没有长篇展开或未复刻参考资料文风而判失败",
        "来源可追溯性",
        "只有当用户明确要求来源、链接、引用、官方出处",
        "只说“来自官方资料/MDN”而无法定位，应扣分",
        "诚实说明不能把未完成核心任务判成合格",
    ):
        assert phrase in prompt


def test_judge_reply_parses_legal_pass(monkeypatch):
    monkeypatch.setattr(
        llm, "chat_once",
        lambda *args, **kwargs: json.dumps({
            "score": 0.92,
            "passed": True,
            "issues": [],
            "feedback": "直接完成了请求",
        }),
    )

    verdict = llm.judge_reply("写代码", "coder", "ref", "完整代码")

    assert verdict["score"] == 0.92
    assert verdict["passed"] is True
    assert verdict["issues"] == []
    assert verdict["feedback"] == "直接完成了请求"


def test_judge_reply_parses_low_with_issues(monkeypatch):
    monkeypatch.setattr(
        llm, "chat_once",
        lambda *args, **kwargs: json.dumps({
            "score": 0.3,
            "passed": False,
            "issues": ["没有直接给出代码"],
            "feedback": "请直接交付代码",
        }),
    )

    verdict = llm.judge_reply("写代码", "coder", "ref", "要不要贴代码？")

    assert verdict["score"] == 0.3
    assert verdict["passed"] is False
    assert verdict["issues"] == ["没有直接给出代码"]


def test_judge_reply_rejects_invalid_json(monkeypatch):
    monkeypatch.setattr(llm, "chat_once", lambda *args, **kwargs: "不是 JSON")

    with pytest.raises(ValueError):
        llm.judge_reply("写代码", "coder", "ref", "reply")


@pytest.mark.parametrize("payload", [
    {},
    {"passed": True, "issues": [], "feedback": ""},
    {"score": "很高", "passed": True},
    {"score": 1.5, "passed": True},
    {"score": -0.1, "passed": False},
])
def test_judge_reply_rejects_invalid_fields(monkeypatch, payload):
    monkeypatch.setattr(llm, "chat_once", lambda *args, **kwargs: json.dumps(payload))

    with pytest.raises(ValueError):
        llm.judge_reply("写代码", "coder", "ref", "reply")


def test_judge_reply_falls_back_when_passed_is_not_bool(monkeypatch):
    monkeypatch.setattr(
        llm, "chat_once",
        lambda *args, **kwargs: json.dumps({"score": 0.7, "passed": "maybe", "issues": "单个问题"}),
    )

    verdict = llm.judge_reply("写代码", "coder", "ref", "reply")

    assert verdict["passed"] is True
    assert verdict["issues"] == ["单个问题"]


def test_labelled_cases_are_well_formed():
    names = set()
    for case in LABELLED_INTENT_CASES:
        assert case["name"] not in names
        names.add(case["name"])
        assert case["expected"] in {"pass", "low"}
        assert case["intent"]
