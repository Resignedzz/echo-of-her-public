"""检索升级测试：正文抽取 / 来源可信度 / 多跳补查。"""
import asyncio

from src.skills import search_tools as st
from src.skills import skill_growth
from src.skills.base_skill import SkillContext
from src.skills.search_tools import (
    SearchResponse,
    SearchResult,
    build_gap_queries,
    enrich_sources,
    fetch_page_text,
    is_comparison_query,
    score_credibility,
)
from src.skills.skills import researcher as researcher_module
from src.skills.skills.researcher import ResearcherSkill


def _run(coro):
    return asyncio.run(coro)


# ─── 来源可信度 ─────────────────────────────────────


def test_credibility_tiers():
    assert score_credibility("https://docs.python.org/3/tutorial/")[1] == "高"
    assert score_credibility("https://www.gov.cn/zhengce/")[1] == "高"
    assert score_credibility("https://zh.wikipedia.org/wiki/量子计算")[1] == "高"
    assert score_credibility("https://blog.csdn.net/x/article")[1] == "低"
    assert score_credibility("https://random-site.io/a") == (0.5, "中")


def test_kb_sources_are_reliable():
    score, label = score_credibility("kb://人工智能/大语言模型")
    assert score >= 0.8 and label == "高"


# ─── 正文抽取 ───────────────────────────────────────


def test_html_to_text_drops_scripts_and_nav():
    html = """
    <html><head><title>标题</title><style>.a{color:red}</style></head>
    <body>
      <nav>首页 登录 注册</nav>
      <article>
        <h1>量子计算</h1>
        <script>alert('xss')</script>
        <p>量子比特可以同时处于 0 和 1 的叠加态，这是量子计算的核心原理之一。</p>
        <p>量子纠缠让两个量子比特相互关联，测量其中一个会立即影响另一个的状态。</p>
      </article>
      <footer>版权所有 2026</footer>
    </body></html>
    """
    text = st._html_to_text(html)
    assert "量子比特" in text and "量子纠缠" in text
    assert "alert" not in text
    assert "版权所有" not in text
    assert ".a{" not in text


def test_fetch_page_text_skips_reserved_hosts():
    # 保留域名不联网，直接返回空串，避免单测触网
    assert _run(fetch_page_text("https://a.example/1")) == ""
    assert _run(fetch_page_text("kb://人工智能/AI")) == ""


def test_enrich_sources_fills_content(monkeypatch):
    async def fake_fetch(url, timeout=3.0, max_chars=4000):
        return "这句话是抓取到的网页正文，用来验证正文抽取结果会写回来源。" * 3

    monkeypatch.setattr(st, "fetch_page_text", fake_fetch)
    results = [
        SearchResult("网页", "摘要", "https://news.io/a"),
        SearchResult("本地", "摘要", "kb://人工智能/AI"),
    ]

    filled = _run(enrich_sources(results))

    assert filled == 1
    assert results[0].content
    assert results[1].content == ""


# ─── 多跳查询生成 ───────────────────────────────────


def test_is_comparison_query():
    assert is_comparison_query("对比生成器和列表推导式")
    assert is_comparison_query("Redis 与 Memcached 的区别")
    assert not is_comparison_query("今天北京天气怎么样")


def test_build_gap_queries_splits_comparison_entities():
    results = [SearchResult("无关内容", "摘要", "https://a.example/1")]
    queries = build_gap_queries("对比生成器和列表推导式", results)

    assert queries
    assert any("生成器" in q for q in queries)
    assert any("列表推导式" in q for q in queries)
    assert all(q != "对比生成器和列表推导式" for q in queries)


def test_build_gap_queries_uses_uncovered_keywords():
    results = [SearchResult("Python 基础教程", "介绍语法", "https://a.example/1")]
    queries = build_gap_queries("Python GIL 机制", results)

    assert queries
    assert "GIL" in queries[0]


# ─── 搜索结果标注可信度与排序 ───────────────────────


def test_web_search_marks_and_boosts_credibility(monkeypatch):
    async def serp(cls, query, limit=5):
        return SearchResponse(
            query=query,
            results=[
                SearchResult("博客文章", "s", "https://blog.csdn.net/a", relevance=1.0),
                SearchResult("官方文档", "s", "https://docs.python.org/3/a", relevance=1.0),
            ],
            source="SerpAPI",
        )

    monkeypatch.setattr(st.SerpAPISearch, "search", classmethod(serp))

    resp = _run(st.web_search("唯一查询-可信度排序A", limit=5, sources=["serpapi"]))

    assert resp.results[0].url.startswith("https://docs.python.org")
    assert resp.results[0].credibility_label == "高"
    assert resp.results[1].credibility_label == "低"


def test_fresh_query_keeps_time_order(monkeypatch):
    async def serp(cls, query, limit=5):
        return SearchResponse(
            query=query,
            results=[
                SearchResult("实时博客", "s", "https://blog.csdn.net/a", relevance=1.0),
                SearchResult("官方页面", "s", "https://docs.python.org/3/a", relevance=1.0),
            ],
            source="SerpAPI",
        )

    monkeypatch.setattr(st.SerpAPISearch, "search", classmethod(serp))

    resp = _run(st.web_search("今天天气最新情况-唯一B", limit=5, sources=["serpapi"]))

    assert resp.results[0].url == "https://blog.csdn.net/a"
    # 时效查询仍会标注可信度，只是不重排
    assert resp.results[0].credibility_label == "低"


# ─── researcher 多跳补查 ────────────────────────────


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


def _async_return(value):
    async def _inner(*args, **kwargs):
        return value
    return _inner


def test_multi_hop_adds_gap_source(monkeypatch):
    calls = []

    async def fake_search(query, limit=5, sources=None):
        calls.append(query)
        if len(calls) == 1:
            return SearchResponse(
                query=query,
                results=[SearchResult("Alpha 初识", "摘要", "https://a.io/1", source="SerpAPI")],
                source="SerpAPI",
            )
        return SearchResponse(
            query=query,
            results=[SearchResult("Beta 详解", "补充", "https://b.io/2", source="SerpAPI")],
            source="SerpAPI",
        )

    monkeypatch.setattr(researcher_module, "web_search", fake_search)
    skill = _make_skill()
    skill._synthesize_answer = _async_return("回答")

    ctx = SkillContext(user_input="对比 Alpha 和 Beta 的差异", extra={})
    result = _run(skill._execute(ctx, query="对比 Alpha 和 Beta 的差异", depth="standard"))

    assert len(calls) == 2
    assert result.data["research_rounds"] == 2
    assert result.data["multi_hop"]["enabled"] is True
    assert len(result.data["sources"]) == 2


def test_multi_hop_skipped_for_fresh_query(monkeypatch):
    calls = []

    async def fake_search(query, limit=5, sources=None):
        calls.append(query)
        return SearchResponse(
            query=query,
            results=[SearchResult("天气", "摘要", "https://weather.io/a", source="SerpAPI")],
            source="SerpAPI",
        )

    monkeypatch.setattr(researcher_module, "web_search", fake_search)
    skill = _make_skill()
    skill._synthesize_answer = _async_return("回答")

    ctx = SkillContext(user_input="今天天气怎么样", extra={})
    result = _run(skill._execute(ctx, query="今天天气怎么样", depth="standard"))

    assert len(calls) == 1
    assert result.data["research_rounds"] == 1
    assert result.data["multi_hop"] is None
