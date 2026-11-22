"""搜索源降级与 refine 触发条件测试。"""
import asyncio

from src.skills import search_tools as st
from src.skills import skill_growth
from src.skills.base_skill import SkillContext, SkillResult
from src.skills.skills import researcher as researcher_module
from src.skills.skills.researcher import ResearcherSkill


def _run(coro):
    return asyncio.run(coro)


def _hit(title, url):
    return st.SearchResult(title=title, snippet="摘要", url=url, source="test")


def test_google_redirect_links_are_not_citable_sources():
    assert st._is_google_redirect("https://www.google.com/goto?url=CAES")
    assert not st._is_google_redirect("https://developer.mozilla.org/en-US/docs/Web/HTTP")


def _patch(monkeypatch, provider, fn):
    monkeypatch.setattr(provider, "search", classmethod(fn))


def test_fills_up_from_next_source_when_first_returns_one(monkeypatch):
    async def serp(cls, query, limit=5):
        return st.SearchResponse(
            query=query,
            results=[_hit("A", "https://a.example/1")],
            source="SerpAPI (Google)",
            error="SerpAPI 网络错误",
        )

    def local(cls, query, limit=5):
        return st.SearchResponse(
            query=query,
            results=[_hit("B", "https://b.example/2"), _hit("C", "https://c.example/3")],
            source="本地知识库",
        )

    async def wiki(cls, query, limit=5):
        raise AssertionError("已够 3 条，不应继续访问维基百科")

    _patch(monkeypatch, st.SerpAPISearch, serp)
    _patch(monkeypatch, st.LocalKnowledgeBase, local)
    _patch(monkeypatch, st.WikipediaSearch, wiki)

    resp = _run(
        st.web_search(
            "降级合并测试-唯一A", limit=5, sources=["serpapi", "local_kb", "wikipedia"]
        )
    )

    assert len(resp.results) == 3
    assert len({r.url for r in resp.results}) == 3


def test_stops_when_first_source_is_enough(monkeypatch):
    async def serp(cls, query, limit=5):
        return st.SearchResponse(
            query=query,
            results=[_hit(f"T{i}", f"https://a.example/{i}") for i in range(4)],
            source="SerpAPI (Google)",
        )

    async def local(cls, query, limit=5):
        raise AssertionError("首个源已够，不应继续降级")

    _patch(monkeypatch, st.SerpAPISearch, serp)
    _patch(monkeypatch, st.LocalKnowledgeBase, local)

    resp = _run(
        st.web_search("降级合并测试-唯一B", limit=5, sources=["serpapi", "local_kb"])
    )

    assert len(resp.results) == 4


def test_merges_without_duplicating_urls(monkeypatch):
    async def serp(cls, query, limit=5):
        return st.SearchResponse(
            query=query, results=[_hit("A", "https://dup.example/x")], source="SerpAPI"
        )

    def local(cls, query, limit=5):
        return st.SearchResponse(
            query=query,
            results=[
                _hit("A again", "https://dup.example/x"),
                _hit("B", "https://b.example/2"),
            ],
            source="本地知识库",
        )

    async def wiki(cls, query, limit=5):
        return st.SearchResponse(query=query, results=[], source="维基百科")

    _patch(monkeypatch, st.SerpAPISearch, serp)
    _patch(monkeypatch, st.LocalKnowledgeBase, local)
    _patch(monkeypatch, st.WikipediaSearch, wiki)

    resp = _run(
        st.web_search(
            "降级合并测试-唯一C", limit=5, sources=["serpapi", "local_kb", "wikipedia"]
        )
    )

    assert [r.url for r in resp.results] == ["https://dup.example/x", "https://b.example/2"]


def test_all_sources_fail_returns_error(monkeypatch):
    async def serp(cls, query, limit=5):
        return st.SearchResponse(query=query, results=[], source="SerpAPI", error="超时")

    def local(cls, query, limit=5):
        return st.SearchResponse(query=query, results=[], source="本地知识库")

    _patch(monkeypatch, st.SerpAPISearch, serp)
    _patch(monkeypatch, st.LocalKnowledgeBase, local)

    resp = _run(
        st.web_search("降级合并测试-唯一D", limit=5, sources=["serpapi", "local_kb"])
    )

    assert resp.results == []
    assert "超时" in resp.error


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


def _install_search(monkeypatch, results):
    async def fake_search(query, limit=5, sources=None):
        return st.SearchResponse(query=query, results=list(results), source="test")

    monkeypatch.setattr(researcher_module, "web_search", fake_search)


def test_refine_without_new_material_skips_synthesis(monkeypatch):
    calls = {"synth": 0}
    results = [_hit("只此一条", "https://only.example/x")]
    _install_search(monkeypatch, results)

    skill = _make_skill()

    async def fake_synth(**kwargs):
        calls["synth"] += 1
        return f"回答{calls['synth']}"

    monkeypatch.setattr(skill, "_synthesize_answer", fake_synth)

    ctx = SkillContext(user_input="对比生成器和列表推导式", extra={})
    first = _run(skill._execute(ctx, query="对比生成器和列表推导式"))
    assert first.output == "回答1"
    assert calls["synth"] == 1

    ctx.extra["prev_result"] = first
    ctx.extra["refine_feedback"] = "信息来源较少，可能不够全面。请补充更多细节和信息来源。"

    second = _run(skill._execute(ctx, query="对比生成器和列表推导式"))

    assert second is first
    assert calls["synth"] == 1


def test_numeric_feedback_still_synthesizes_without_new_material(monkeypatch):
    """数值缺失属于表达问题，素材不变也要允许重写，不能被来源类拦截挡住。"""
    calls = {"synth": 0}
    results = [_hit("天气预报", "https://weather.example.com/a")]
    _install_search(monkeypatch, results)

    skill = _make_skill()

    async def fake_synth(**kwargs):
        calls["synth"] += 1
        return f"回答{calls['synth']}"

    monkeypatch.setattr(skill, "_synthesize_answer", fake_synth)

    ctx = SkillContext(user_input="明天天气怎么样", extra={})
    first = _run(skill._execute(ctx, query="明天天气怎么样"))

    ctx.extra["prev_result"] = first
    ctx.extra["refine_feedback"] = "需要改进：主源给出了具体数值，但回答里没有写出数值或区间。"

    second = _run(skill._execute(ctx, query="明天天气怎么样"))

    assert second.output == "回答2"
    assert calls["synth"] == 2


def test_refine_with_new_material_still_synthesizes(monkeypatch):
    calls = {"synth": 0}
    rounds = [[_hit("旧", "https://old.example/x")]]

    async def fake_search(query, limit=5, sources=None):
        return st.SearchResponse(query=query, results=list(rounds[0]), source="test")

    monkeypatch.setattr(researcher_module, "web_search", fake_search)

    skill = _make_skill()

    async def fake_synth(**kwargs):
        calls["synth"] += 1
        return f"回答{calls['synth']}"

    monkeypatch.setattr(skill, "_synthesize_answer", fake_synth)

    ctx = SkillContext(user_input="对比生成器和列表推导式", extra={})
    first = _run(skill._execute(ctx, query="对比生成器和列表推导式"))

    rounds[0] = [
        _hit("旧", "https://old.example/x"),
        _hit("新", "https://new.example/y"),
    ]
    ctx.extra["prev_result"] = first
    ctx.extra["refine_feedback"] = "信息来源较少，可能不够全面。"

    second = _run(skill._execute(ctx, query="对比生成器和列表推导式"))

    assert second.output == "回答2"
    assert calls["synth"] == 2
