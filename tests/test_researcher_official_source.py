"""researcher 官方来源补查与 verify/refine 行为测试。"""
import asyncio

import pytest

from src.skills import skill_growth
from src.skills.base_skill import SkillContext, SkillResult
from src.skills.search_tools import SearchResponse, SearchResult
from src.skills.skills import researcher as researcher_module
from src.skills.skills.researcher import (
    ResearcherSkill,
    build_official_followup_query,
    has_official_source,
    is_official_result,
    user_requires_official_source,
)


def _run(coro):
    return asyncio.run(coro)


def _result(url, title="title", source="source", snippet="snippet"):
    return SearchResult(title=title, url=url, source=source, snippet=snippet)


def _make_skill():
    skill = ResearcherSkill()
    skill.get_current_stage = lambda: skill_growth.EvolutionStage(
        stage=1, name="r", icon="🔍", unlock_level=1, title="t",
        description="d", abilities=[], color="#fff",
    )
    skill._get_evolution_injection = lambda: ""
    skill._get_preference_injection = lambda: ""
    skill._get_growth_injection = lambda: ""
    return skill


@pytest.mark.parametrize("query,expected", [
    ("list.sort 和 sorted 区别，给出官方来源", True),
    ("比较 no-store 和 no-cache，给 MDN 引用", True),
    ("查一下 Python 列表推导式官方文档", True),
    ("今天北京天气怎么样", False),
    ("随便聊聊 Python", False),
])
def test_user_requires_official_source(query, expected):
    assert user_requires_official_source(query) is expected


def test_is_official_result_accepts_known_domains():
    assert is_official_result(_result("https://docs.python.org/3/tutorial/datastructures.html"))
    assert is_official_result(_result("https://developer.mozilla.org/en-US/docs/Web/HTTP"))
    assert not is_official_result(_result("https://blog.example.com/python-sort"))


def test_is_official_result_rejects_title_only_official_signal():
    result = _result(
        "https://docs.qq.com/python-official",
        title="Python 官方文档整理",
        source="腾讯文档",
    )
    assert not is_official_result(result)


def test_has_official_source_detects_mixed_results():
    results = [
        _result("https://blog.example.com/a"),
        _result("https://docs.python.org/3/library/stdtypes.html"),
    ]
    assert has_official_source(results)


@pytest.mark.parametrize("query,site", [
    ("list.sort 和 sorted 区别，给出官方来源", "site:docs.python.org"),
    ("比较 no-store 和 no-cache，给 MDN 引用", "site:developer.mozilla.org"),
    ("查 WHO 建议时长 官方来源", "site:who.int"),
    ("查一下北京地铁票价 官方来源", "官方文档 官方来源"),
])
def test_build_official_followup_query(query, site):
    assert site in build_official_followup_query(query)


def test_official_followup_strips_natural_language():
    """长句 + site: 会被 Google 忽略站点限定，补查必须只剩技术关键词。"""
    query = "查一下 MDN 对 HTTP 缓存中 Cache-Control: no-store 与 no-cache 的解释，比较二者区别并给出来源。"
    assert user_requires_official_source(query) is True
    assert (
        build_official_followup_query(query)
        == "HTTP Cache-Control no-store no-cache site:developer.mozilla.org"
    )


def test_official_followup_strips_call_parentheses():
    query = "查一下 Python 官方文档中 list.sort() 与 sorted() 的区别，给出官方文档来源。"
    assert build_official_followup_query(query) == "list.sort sorted site:docs.python.org"


def test_execute_merges_official_followup(monkeypatch):
    _run(_run_execute_merges_official_followup(monkeypatch))


async def _run_execute_merges_official_followup(monkeypatch):
    async def fake_search(query, limit=5, sources=None, **kwargs):
        if "site:docs.python.org" in query:
            return SearchResponse(
                query=query,
                results=[_result("https://docs.python.org/3/tutorial/datastructures.html", source="Python Docs")],
                source="serpapi",
            )
        return SearchResponse(
            query=query,
            results=[_result("https://blog.example.com/sort", source="博客")],
            source="serpapi",
        )

    monkeypatch.setattr(researcher_module, "web_search", fake_search)
    skill = _make_skill()
    skill._synthesize_answer = _async_return("回答 [1]")

    ctx = SkillContext(user_input="list.sort 和 sorted 区别，给出官方来源", extra={})
    result = await skill._execute(
        ctx, query="list.sort 和 sorted 区别，给出官方来源", depth="brief"
    )

    assert result.data["official_source_required"] is True
    assert result.data["official_source_found"] is True
    assert "docs.python.org" in result.data["sources"][0]["url"]


def test_execute_marks_missing_official_without_fabrication(monkeypatch):
    _run(_run_execute_marks_missing_official_without_fabrication(monkeypatch))


async def _run_execute_marks_missing_official_without_fabrication(monkeypatch):
    async def fake_search(query, limit=5, sources=None, **kwargs):
        return SearchResponse(
            query=query, results=[_result("https://blog.example.com/sort", source="博客")], source="serpapi"
        )

    monkeypatch.setattr(researcher_module, "web_search", fake_search)
    skill = _make_skill()
    skill._synthesize_answer = _async_return("未检索到官方来源，现有资料说明如下。")

    ctx = SkillContext(user_input="list.sort 和 sorted 区别，给出官方来源", extra={})
    result = await skill._execute(
        ctx, query="list.sort 和 sorted 区别，给出官方来源", depth="brief"
    )

    assert result.data["official_source_required"] is True
    assert result.data["official_source_found"] is False


def test_verify_fails_when_official_source_required_but_missing():
    _run(_run_verify_fails_when_official_source_required_but_missing())


async def _run_verify_fails_when_official_source_required_but_missing():
    skill = ResearcherSkill()
    result = SkillResult(
        success=True,
        output="二手资料说明了区别，但未检索到官方来源。",
        data={"sources": [_result("https://blog.example.com/sort", source="博客").to_dict()]},
        confidence=0.8,
    )
    ctx = SkillContext(user_input="list.sort 和 sorted 区别，给出官方来源", extra={})

    verdict = await skill._verify(
        ctx, result, query="list.sort 和 sorted 区别，给出官方来源", depth="brief"
    )

    assert verdict["passed"] is False
    assert verdict["score"] <= 0.5
    assert verdict["dimensions"]["official_source_required"] is True
    assert verdict["dimensions"]["official_source_ok"] is False
    assert "官方来源" in verdict["feedback"]


def test_refine_sets_official_followup_flag(monkeypatch):
    _run(_run_refine_sets_official_followup_flag(monkeypatch))


async def _run_refine_sets_official_followup_flag(monkeypatch):
    skill = ResearcherSkill()
    captured = {}

    async def fake_execute(self, ctx, **params):
        captured.update(params)
        return SkillResult(success=True, output="done", data={}, confidence=0.7)

    monkeypatch.setattr(ResearcherSkill, "_execute", fake_execute)
    ctx = SkillContext(user_input="list.sort 区别，给出官方来源", extra={})

    await skill._refine(
        ctx,
        SkillResult(success=True, output="old", data={}, confidence=0.7),
        "需要改进：用户要求官方来源，但当前只有二手资料。",
        iteration=2,
        query="list.sort 区别，给出官方来源",
    )

    assert captured["require_official_source"] is True


def test_synthesize_keeps_official_source_url():
    _run(_run_synthesize_keeps_official_source_url())


async def _run_synthesize_keeps_official_source_url():
    skill = _make_skill()
    skill._collect_stream = _async_return("官方文档说明了区别 [1]。")
    results = [
        _result("https://docs.python.org/3/howto/sorting.html", title="Sorting HOW TO", source="Python Docs"),
        _result("https://blog.example.com/sort", source="博客"),
    ]

    answer = await skill._synthesize_answer(
        query="list.sort 和 sorted 区别，给出官方来源",
        search_results=results,
        depth="brief",
        language="中文",
        require_official_source=True,
        official_found=True,
    )

    assert "来源链接：" in answer
    assert "https://docs.python.org/3/howto/sorting.html" in answer
    assert "blog.example.com" not in answer


def test_official_followup_keeps_chinese_topic_keywords():
    """纯中文提问没有 ASCII 关键词，补查不能退化成只有 site: 的站点首页列表。"""
    query = "对比一下 Python 官方文档里的生成器表达式与列表推导式，重点说明内存和求值方式差异，给出官方来源。"
    out = build_official_followup_query(query)
    assert out.endswith("site:docs.python.org")
    assert out != "site:docs.python.org"
    assert "生成器表达式" in out
    assert "列表推导式" in out


def test_official_followup_skips_wikipedia(monkeypatch):
    _run(_run_official_followup_skips_wikipedia(monkeypatch))


async def _run_official_followup_skips_wikipedia(monkeypatch):
    seen = {}

    async def fake_search(query, limit=5, sources=None, **kwargs):
        if "site:docs.python.org" in query:
            seen["followup_sources"] = sources
            return SearchResponse(
                query=query,
                results=[_result("https://docs.python.org/3/tutorial/datastructures.html")],
                source="serpapi",
            )
        return SearchResponse(
            query=query,
            results=[_result("https://blog.example.com/sort")],
            source="serpapi",
        )

    monkeypatch.setattr(researcher_module, "web_search", fake_search)
    skill = _make_skill()
    skill._synthesize_answer = _async_return("回答")

    ctx = SkillContext(user_input="list.sort 和 sorted 区别，给出官方来源", extra={})
    await skill._execute(
        ctx,
        query="list.sort 和 sorted 区别，给出官方来源",
        depth="brief",
        search_sources=["serpapi", "wikipedia"],
    )

    assert seen["followup_sources"] == ["serpapi"]


def _async_return(value):
    async def _inner(*args, **kwargs):
        return value
    return _inner


