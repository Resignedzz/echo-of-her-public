"""researcher 数值保留校验测试。"""
import asyncio

from src.skills.base_skill import SkillContext, SkillResult
from src.skills.search_tools import SearchResult
from src.skills.skills.researcher import ResearcherSkill


def _run(coro):
    return asyncio.run(coro)


def _sources(snippet):
    return [
        SearchResult(
            title="天气预报", snippet=snippet, url="https://weather.example.com/a", source="示例"
        ).to_dict()
    ]


def _result(answer, snippet="7.7℃~14.6℃"):
    return SkillResult(
        success=True,
        output=answer,
        data={"sources": _sources(snippet)},
        confidence=0.8,
    )


def _verify(answer, snippet="7.7℃~14.6℃", query="明天天气怎么样"):
    skill = ResearcherSkill()
    ctx = SkillContext(user_input=query, extra={})
    return _run(skill._verify(ctx, _result(answer, snippet), query=query, depth="brief"))


def test_main_source_numbers_missing_fails():
    answer = "明天白天偏凉，早晚温差比较大，建议穿薄外套，中午可以适当减少衣物。" * 2

    verdict = _verify(answer)

    assert verdict["dimensions"]["numeric_required"] is True
    assert verdict["dimensions"]["numeric_ok"] is False
    assert verdict["passed"] is False
    assert verdict["score"] <= 0.5
    assert "数值" in verdict["feedback"]


def test_citation_digits_do_not_count_as_values():
    verdict = _verify("天气情况见 [1]，整体偏凉，注意添衣。" * 4)

    assert verdict["dimensions"]["numeric_ok"] is False
    assert verdict["passed"] is False


def test_numbers_in_answer_pass():
    answer = (
        "明天 7.7℃~14.6℃[1]，早晚偏凉，中午回暖。白天以多云为主，风不大，"
        "适合正常出行，但早上和夜里记得加一件薄外套，避免着凉。" * 2
    )

    verdict = _verify(answer)

    assert verdict["dimensions"]["numeric_required"] is True
    assert verdict["dimensions"]["numeric_ok"] is True
    assert verdict["passed"] is True


def test_no_numbers_in_source_skips_check():
    verdict = _verify("明天多云，气温适中，适合出门散步。" * 3, snippet="多云转晴，气温舒适")

    assert verdict["dimensions"]["numeric_required"] is False
    assert verdict["dimensions"]["numeric_ok"] is True
