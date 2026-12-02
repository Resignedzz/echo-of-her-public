"""
研究员技能 — Researcher Skill
她的"研究"侧面：搜索信息、整理资料、回答知识性问题
"""
from __future__ import annotations

import asyncio
import logging
import re
from urllib.parse import urlparse

from ..base_skill import Skill, SkillContext, SkillResult
from ..search_tools import (
    MIN_USEFUL_RESULTS,
    SearchResponse,
    SearchResult,
    SerpAPISearch,
    _wants_fresh,
    build_gap_queries,
    enrich_sources,
    is_comparison_query,
    web_search,
)
from ... import llm

log = logging.getLogger(__name__)


OFFICIAL_DOMAIN_HINTS = (
    "docs.python.org", "python.org", "developer.mozilla.org", "mdn",
    "who.int", "w3.org", "react.dev", "nodejs.org",
)
OFFICIAL_SOURCE_SIGNALS = ("官方", "official", "documentation", "developer docs")
OFFICIAL_SOURCE_KEYWORDS = (
    "官方来源", "官方文档", "官方链接", "官方出处", "官方", "出处", "链接", "引用",
)

_QUERY_PREFIX = re.compile(
    r"^(?:帮我|请|麻烦|我想|能帮我|可以帮我)?\s*"
    r"(?:查一下|查一查|搜一下|搜一搜|搜索一下|搜索|查询|检索|找一下|找找)\s*"
)


def _search_query(text: str) -> str:
    """去掉「查一下/搜索」这类口语前缀，避免污染检索词。"""
    q = _QUERY_PREFIX.sub("", (text or "").strip())
    q = re.sub(r"[？?！!。]+$", "", q).strip()
    return q or (text or "").strip()

# 查询里点名这些站点时，即使只说"给出来源"也要做官方补查。
OFFICIAL_SITE_HINTS = (
    (("mdn", "mozilla"), "developer.mozilla.org"),
    (("docs.python", "python 官方", "python官方", "python 文档", "python文档"), "docs.python.org"),
    (("who.int", "世界卫生组织", "世卫"), "who.int"),
    (("w3c",), "w3.org"),
    (("react.dev",), "react.dev"),
    (("nodejs", "node.js 文档"), "nodejs.org"),
)

# Google 对"长句 + site:"会忽略站点限定，官方补查只能带技术关键词。
_FOLLOWUP_NOISE = {
    "mdn", "mozilla", "python", "who", "w3c", "react", "node", "nodejs",
    "the", "and", "vs", "difference", "differences",
}
_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9.+_\-]{1,30}")

# 中文提问里的提问用语，抽关键词时应当剥掉
_FOLLOWUP_CN_NOISE = (
    "查一下", "查查", "对比一下", "比较一下", "对比", "比较", "帮我", "给我",
    "请", "官方文档", "官方来源", "官方链接", "官方", "文档", "来源", "出处",
    "链接", "引用", "重点说明", "说明", "给出", "的区别", "区别", "差异", "一下",
    "里的", "中的", "里面",
)


def _official_domain_for(query: str) -> str | None:
    lowered = (query or "").lower()
    for hints, domain in OFFICIAL_SITE_HINTS:
        if any(h in lowered for h in hints):
            return domain
    return None


def user_requires_official_source(query: str) -> bool:
    if any(k in (query or "") for k in OFFICIAL_SOURCE_KEYWORDS):
        return True
    return _official_domain_for(query) is not None


def is_official_result(result) -> bool:
    url = (getattr(result, "url", "") or "").lower()
    host = urlparse(url).netloc.lower()
    # 只认官方域名/URL，避免第三方页面标题写“官方文档”却冒充官方来源。
    return any(hint in host or hint in url for hint in OFFICIAL_DOMAIN_HINTS)


def has_official_source(results: list) -> bool:
    return any(is_official_result(r) for r in (results or []))


def _official_keywords(query: str) -> str:
    """抽技术关键词：剥掉括号/冒号等标点，去掉品牌名与泛词。"""
    tokens: list[str] = []
    lowered_seen: set[str] = set()
    for raw in _TOKEN_RE.findall(query or ""):
        token = raw.strip("._-+")
        low = token.lower()
        if len(token) < 2 or low in _FOLLOWUP_NOISE or low in lowered_seen:
            continue
        lowered_seen.add(low)
        tokens.append(token)
    return " ".join(tokens[:6])


def _cn_fallback_keywords(query: str) -> str:
    """纯中文提问的兜底：保留品牌名作主题锚点，去掉提问用语。"""
    text = query or ""
    for noise in _FOLLOWUP_CN_NOISE:
        text = text.replace(noise, " ")
    text = re.sub(r"[^\w\u4e00-\u9fff]+", " ", text)
    return " ".join(text.split())[:40].strip()


def build_official_followup_query(query: str) -> str:
    q = (query or "").strip()
    domain = _official_domain_for(q)
    if domain is None:
        # 没点名站点时按主题推断（保持原有兜底行为）
        lowered = q.lower()
        if any(k in lowered for k in ("list.", "sorted", "generator", "comprehension")):
            domain = "docs.python.org"
        elif any(k in lowered for k in ("cache", "no-cache", "no-store", "http")):
            domain = "developer.mozilla.org"
        elif "who" in lowered or "世界卫生" in q or "世卫" in q:
            domain = "who.int"
    if domain:
        # 纯中文提问没有 ASCII 关键词，只给 site: 会退化成站点首页列表
        keywords = _official_keywords(q) or _cn_fallback_keywords(q)
        return f"{keywords} site:{domain}".strip()
    return f"{q} 官方文档 官方来源"


class ResearcherSkill(Skill):
    """研究员技能"""

    name = "researcher"
    display_name = "研究员"
    description = "搜索信息、整理资料、回答知识性问题、进行文献调研"
    icon = "🔍"
    category = "research"
    version = "1.1.0"

    tags = [
        "搜索", "研究", "调研", "资料", "信息", "知识", "问答",
        "查找", "整理", "总结", "归纳", "分析", "查阅", "查一下",
        "什么是", "为什么", "怎么", "如何", "解释",
    ]

    params_schema = {
        "query": {"type": "string", "description": "要研究的问题或主题", "required": True},
        "depth": {"type": "string", "description": "研究深度: brief/standard/deep", "default": "standard"},
        "language": {"type": "string", "description": "输出语言", "default": "中文"},
        "search_sources": {"type": "array", "description": "搜索源列表（默认：有SerpAPI时优先真实搜索，否则本地→维基）", "default": None},
    }

    max_iterations = 3
    need_verification = True

    def __init__(self):
        super().__init__()

    def _get_evolution_stages(self) -> list:
        from ..skill_growth import EvolutionStage
        return [
            EvolutionStage(
                stage=1, name="研究员", icon="🔍", unlock_level=1,
                title="探索者",
                description="刚刚接触信息检索，能做基础的搜索和摘要。",
                abilities=["基础搜索", "结果摘要", "引用标注"],
                color="#64b5f6",
            ),
            EvolutionStage(
                stage=2, name="资深研究员", icon="🔬", unlock_level=3,
                title="分析者",
                description="能对多个信息源进行交叉验证和对比分析。",
                abilities=["基础搜索", "结果摘要", "引用标注", "多源对比", "信息交叉验证"],
                color="#42a5f5",
            ),
            EvolutionStage(
                stage=3, name="学术顾问", icon="📚", unlock_level=6,
                title="研究者",
                description="能进行深度调研，产出结构化的研究报告。",
                abilities=["基础搜索", "结果摘要", "引用标注", "多源对比", "信息交叉验证", "深度调研模式", "结构化报告生成"],
                color="#1e88e5",
            ),
            EvolutionStage(
                stage=4, name="知识大师", icon="👑", unlock_level=10,
                title="智者",
                description="拥有构建知识图谱的能力，能产出学术级分析。",
                abilities=["基础搜索", "结果摘要", "引用标注", "多源对比", "信息交叉验证", "深度调研模式", "结构化报告生成", "知识图谱构建", "学术级分析"],
                color="#1565c0",
            ),
        ]

    async def _execute(self, ctx: SkillContext, **params) -> SkillResult:
        """执行研究任务"""
        query = _search_query(params.get("query", ctx.user_input))
        depth = params.get("depth", "standard")
        language = params.get("language", "中文")
        # 不指定 sources 时，使用 web_search 的动态默认优先级
        # （配置了 SerpAPI 则优先真实搜索，否则本地知识库→维基百科）
        search_sources = params.get("search_sources", None)

        # 修正迭代的上下文
        prev_result = ctx.extra.get("prev_result")
        feedback = ctx.extra.get("refine_feedback", "")
        iteration = ctx.extra.get("refine_iteration", 1)

        # ── P3 能力解锁：等级达到阶段2（≥3级）才解锁多轮交叉验证 ──
        # 低等级保持原有单轮搜索行为，完全不变
        stage = self.get_current_stage()
        multi_round = stage.stage >= 2 and depth != "brief"

        # Step 1: 首轮搜索
        _ts = asyncio.get_running_loop().time()
        search_results = await web_search(query, limit=5 if depth != "brief" else 3, sources=search_sources)
        print(f"[researcher] search {asyncio.get_running_loop().time() - _ts:.2f}s hits={len(search_results.results)}", flush=True)

        require_official = (
            user_requires_official_source(query) or bool(params.get("require_official_source"))
        )
        official_lookup_done = bool(ctx.extra.get("official_lookup_done"))

        if not search_results.results:
            return SkillResult(
                success=False,
                error=f"没有找到关于「{query}」的相关资料",
                confidence=0.0,
            )

        official_found = has_official_source(search_results.results)
        if require_official and not official_lookup_done and not official_found:
            ctx.extra["official_lookup_done"] = True
            followup = SearchResponse(query=query, source="official-followup")
            try:
                # 维基百科提供不了官方页面；带上它只会白等一次超时
                base_sources = search_sources
                if base_sources is None:
                    base_sources = (
                        ["serpapi", "local_kb", "wikipedia"]
                        if SerpAPISearch.is_available()
                        else ["local_kb", "wikipedia"]
                    )
                official_sources = [s for s in base_sources if s != "wikipedia"]
                followup = await web_search(
                    build_official_followup_query(query),
                    limit=3,
                    sources=official_sources or None,
                )
            except Exception as e:
                log.warning(f"官方来源补查失败（{query}）: {e}")
            official_hits = [r for r in followup.results if is_official_result(r)]
            if official_hits:
                seen = {getattr(r, "url", "") or r.title for r in search_results.results}
                merged = []
                for r in official_hits:
                    key = getattr(r, "url", "") or r.title
                    if key not in seen:
                        seen.add(key)
                        merged.append(r)
                search_results.results = merged + search_results.results
                official_found = True

        research_rounds = 1
        follow_up_queries: list[str] = []
        multi_hop = None

        # Step 1.4（多跳检索）：首轮素材不足或对比类问题，基于信息缺口补查一次。
        # 首轮 + 补充 = 2 跳；与 LLM 交叉验证互斥，避免叠加多次检索。
        if (not multi_round) and (not require_official) and (not _wants_fresh(query)):
            insufficient = len(search_results.results) < MIN_USEFUL_RESULTS
            if insufficient or is_comparison_query(query):
                gap_queries = build_gap_queries(query, search_results.results, max_queries=2)[:1]
                extra_results = []
                for gq in gap_queries:
                    try:
                        r = await web_search(gq, limit=3, sources=search_sources)
                        extra_results.extend(r.results or [])
                    except Exception as e:
                        log.warning(f"多跳补查失败（{gq}）: {e}")
                if extra_results:
                    seen = {getattr(r, "url", "") or r.title for r in search_results.results}
                    merged = list(search_results.results)
                    added = 0
                    for r in extra_results:
                        key = getattr(r, "url", "") or r.title
                        if key and key not in seen:
                            seen.add(key)
                            merged.append(r)
                            added += 1
                    if added:
                        search_results.results = merged
                        research_rounds = 2
                        follow_up_queries = gap_queries
                        multi_hop = {
                            "enabled": True,
                            "queries": gap_queries,
                            "added_sources": added,
                        }

        # Step 1.5（多轮交叉验证，阶段2+ 解锁）：
        # 从首轮结果中提取关键论断/疑点 → 生成验证查询 → 二次搜索 → 合并来源
        cross_validation = None
        # 时效性查询不做交叉验证：多轮搜索反而引入不同日期的数值，制造矛盾
        if multi_round and not _wants_fresh(query):
            follow_up_queries = await self._extract_follow_up_queries(
                query=query,
                search_results=search_results.results,
                language=language,
            )
            if follow_up_queries:
                # 只验证最关键的一条：多轮搜索按次计费，全量交叉验证性价比低
                follow_up_queries = follow_up_queries[:1]
                extra_results = []
                for q in follow_up_queries:
                    try:
                        r = await web_search(q, limit=3, sources=search_sources)
                        if r.results:
                            extra_results.extend(r.results)
                    except Exception as e:
                        log.warning(f"交叉验证搜索失败（{q}）: {e}")

                if extra_results:
                    research_rounds = 2
                    # 合并去重（按 URL / 标题）
                    seen = set()
                    merged = list(search_results.results)
                    for r in search_results.results:
                        seen.add(getattr(r, "url", "") or r.title)
                    for r in extra_results:
                        key = getattr(r, "url", "") or r.title
                        if key not in seen:
                            seen.add(key)
                            merged.append(r)
                    search_results.results = merged
                    cross_validation = {
                        "enabled": True,
                        "follow_up_queries": follow_up_queries,
                        "extra_sources": len(extra_results),
                    }

        # 修正轮如果没拿到任何新素材，重复合成只会再烧一次 LLM，且回答不会变好。
        # 只拦截来源类反馈，深度/结构类反馈仍允许在原有素材上重写。
        signature = tuple(
            sorted((getattr(r, "url", "") or r.title) for r in search_results.results)
        )
        prev_signature = ctx.extra.get("search_signature")
        ctx.extra["search_signature"] = signature
        if (
            prev_result is not None
            and prev_signature is not None
            and signature == prev_signature
            and ("官方来源" in feedback or "信息来源较少" in feedback or "不够全面" in feedback)
        ):
            return prev_result

        # Step 2: 综合搜索结果生成回答
        _ts = asyncio.get_running_loop().time()
        answer = await self._synthesize_answer(
            query=query,
            search_results=search_results.results,
            depth=depth,
            language=language,
            prev_result=prev_result,
            feedback=feedback,
            iteration=iteration,
            cross_validated=bool(cross_validation),
            require_official_source=require_official,
            official_found=official_found,
        )
        print(f"[researcher] synthesize {asyncio.get_running_loop().time() - _ts:.2f}s len={len(answer or '')}", flush=True)

        # Step 3: 计算置信度
        confidence = self._calc_confidence(answer, search_results.results, depth)
        if cross_validation:
            # 多轮交叉验证过的结果更可信
            confidence = min(1.0, confidence + 0.05)

        return SkillResult(
            success=True,
            output=answer,
            data={
                "query": query,
                "depth": depth,
                "search_source": search_results.source,
                "sources_count": len(search_results.results),
                "sources": [r.to_dict() for r in search_results.results],
                "official_source_required": require_official,
                "official_source_found": official_found,
                # P3：可观测的能力差异
                "research_rounds": research_rounds,
                "follow_up_queries": follow_up_queries,
                "cross_validation": cross_validation,
                "multi_hop": multi_hop,
                "fulltext_sources": sum(
                    1 for r in search_results.results if getattr(r, "content", "")
                ),
                "evolution_stage": stage.stage,
                "evolution_name": stage.name,
            },
            confidence=confidence,
        )

    async def _extract_follow_up_queries(
        self, query: str, search_results: list, language: str = "中文",
    ) -> list[str]:
        """（阶段2+ 能力）从首轮搜索结果中提取疑点/关键论断，生成交叉验证查询

        返回 1~2 个用于二次搜索的查询字符串。失败时返回空列表（降级为单轮）。
        """
        import json as _json

        snippets = ""
        for i, src in enumerate(search_results[:5]):
            snippets += f"[{i+1}] {src.title}: {src.snippet[:200]}\n"

        prompt = f"""你在对一个问题做交叉验证研究。原始问题：{query}

首轮搜索得到的信息：
{snippets}

请找出其中**最需要验证的关键论断、可能存在争议或信息不足的点**，并生成 1~2 个用于二次搜索的验证查询。
要求：
- 每个查询应针对一个具体的论断或疑点
- 查询要具体、可搜索，不要重复原始问题
- 用{language}输出

只输出 JSON 数组，例如：["查询1", "查询2"]"""

        try:
            raw = await self._collect_stream(
                [{"role": "user", "content": prompt}], temperature=0.3)
            m = re.search(r"\[[\s\S]*\]", raw)
            if not m:
                return []
            queries = _json.loads(m.group(0))
            queries = [q.strip() for q in queries if isinstance(q, str) and q.strip()]
            return queries[:3]
        except Exception as e:
            log.warning(f"提取交叉验证查询失败，降级为单轮搜索: {e}")
            return []

    @staticmethod
    async def _collect_stream(messages: list[dict], temperature: float) -> str:
        """用流式接口收完整回复。

        非流式接口（chat_once/urllib）在实测中会间歇性卡在"等响应头"上，
        长尾 7~25s；而流式接口（aiohttp 长连接）首字节稳定在 1s 内。
        前台合成必须走流式，否则这段会被用户直接感知到。
        """
        parts = []
        async for chunk in llm.chat_stream(messages, temperature=temperature):
            parts.append(chunk)
        return "".join(parts).strip()

    async def _verify(self, ctx: SkillContext, result: SkillResult, **params) -> dict:
        """
        验证研究结果质量（自循环的 Check 阶段）
        
        多维度验证：
        1. 信息完整性：是否覆盖了问题的主要方面
        2. 来源支撑：是否有足够的来源支撑结论
        3. 逻辑一致性：回答是否自洽
        4. 长度/深度匹配：是否达到了要求的深度
        """
        query = params.get("query", ctx.user_input)
        depth = params.get("depth", "standard")
        answer = result.output
        sources = result.data.get("sources", [])

        issues = []
        score = result.confidence

        # 维度 1：基础长度检查
        depth_min_len = {"brief": 100, "standard": 300, "deep": 600}
        min_len = depth_min_len.get(depth, 300)
        if len(answer) < min_len:
            issues.append(f"回答太短（{len(answer)}字），可能不够深入")
            score -= 0.15

        # 维度 2：来源支撑
        if not sources:
            issues.append("没有信息来源支撑，可信度不足")
            score -= 0.2
        elif len(sources) < 2 and depth != "brief":
            issues.append("信息来源较少，可能不够全面")
            score -= 0.05

        # 维度 3：问题关键词覆盖度
        query_lower = query.lower()
        answer_lower = answer.lower()
        query_keywords = set(re.findall(r'[\w\u4e00-\u9fff]+', query_lower))
        query_keywords = {w for w in query_keywords if len(w) >= 2}
        if query_keywords:
            covered = sum(1 for kw in query_keywords if kw in answer_lower)
            coverage = covered / len(query_keywords)
            if coverage < 0.5:
                issues.append("回答可能没有充分覆盖问题中的关键概念")
                score -= 0.1

        # 维度 4：结构完整性（是否有分点/分段）
        has_structure = bool(re.search(r'(^## |^### |^\d+\. |^- |•)', answer, re.MULTILINE))
        if not has_structure and len(answer) > 200:
            # 长回答但没有结构，扣一点分
            score -= 0.05

        # 维度 5：引用标记
        has_citations = bool(re.search(r'\[\d+\]', answer))
        if sources and not has_citations:
            issues.append("回答中没有标注信息来源的引用")
            score -= 0.05

        # 维度 6：官方来源约束（用户明确要求时才启用）
        official_required = (
            user_requires_official_source(query) or bool(params.get("require_official_source"))
        )
        official_ok = has_official_source(sources) if sources else False
        if official_required and not official_ok:
            issues.append("用户要求官方来源，但未检索到官方来源")
            score = min(score, 0.4)

        # 维度 7：主源有明确数值时，回答不能只给定性描述
        main_source = sources[0] if sources and isinstance(sources[0], dict) else {}
        main_text = " ".join(
            str(v) for v in main_source.values() if isinstance(v, (str, int, float))
        )
        numeric_required = bool(re.search(
            r"\d+(?:\.\d+)?\s*(?:℃|°C|%|％|元|美元|岁|公里|km|米|万|亿|次|天|小时)",
            main_text,
        ))
        numeric_ok = (not numeric_required) or bool(
            re.search(r"\d", re.sub(r"\[\d+\]", "", answer))
        )
        numeric_missing = numeric_required and not numeric_ok
        if numeric_missing:
            issues.append("主源有明确数值，回答里却没有写出任何数值或区间")
            score = min(score, 0.5)

        # 最终判断
        score = max(0.0, min(1.0, score))
        passed = score >= 0.6  # 及格线

        feedback = ""
        if not passed:
            if official_required and not official_ok:
                feedback = "需要改进：用户要求官方来源，但当前只有二手资料。请针对官方域名或具体官方章节定向补查，不要用二手资料冒充官方来源。"
            elif numeric_missing:
                feedback = (
                    "需要改进：主源给出了具体数值，但回答里没有写出数值或区间。"
                    "请直接引用主源数字，不要只给定性描述。"
                )
            elif issues:
                feedback = "需要改进：" + "；".join(issues[:3]) + "。请补充更多细节和信息来源，让回答更全面深入。"
            else:
                feedback = "结果质量还不够理想，请进一步完善回答的深度和广度。"

        return {
            "passed": passed,
            "score": score,
            "feedback": feedback,
            "issues": issues,
            "dimensions": {
                "length_ok": len(answer) >= min_len,
                "sources_ok": len(sources) >= 1,
                "coverage": round(coverage if query_keywords else 1.0, 2),
                "has_structure": has_structure,
                "has_citations": has_citations,
                "official_source_required": official_required,
                "official_source_ok": official_ok,
                "numeric_required": numeric_required,
                "numeric_ok": numeric_ok,
            },
        }

    async def _refine(
        self, ctx: SkillContext, prev_result: SkillResult, feedback: str,
        iteration: int, **params
    ) -> SkillResult:
        """
        根据验证反馈修正结果
        
        策略：
        - 如果是来源不足：扩大搜索范围，尝试更多搜索源
        - 如果是深度不够：增加搜索结果数量，要求更详细的回答
        - 如果是结构问题：明确要求结构化输出
        """
        ctx.extra["refine_feedback"] = feedback
        ctx.extra["refine_iteration"] = iteration
        ctx.extra["prev_result"] = prev_result

        # 根据反馈调整搜索策略
        if "官方来源" in feedback:
            params["require_official_source"] = True
            ctx.extra.pop("official_lookup_done", None)
        elif "来源" in feedback or "不够全面" in feedback:
            # 加深深度，搜索源使用默认优先级（自动包含 SerpAPI 如已配置）
            params.pop("search_sources", None)  # 清除自定义源，使用默认
            params["depth"] = "deep" if params.get("depth") == "standard" else params.get("depth", "standard")

        return await self._execute(ctx, **params)

    # ─── 内部方法 ──────────────────────────────────

    async def _synthesize_answer(
        self,
        query: str,
        search_results: list,
        depth: str,
        language: str,
        prev_result: SkillResult | None = None,
        feedback: str = "",
        iteration: int = 1,
        cross_validated: bool = False,
        require_official_source: bool = False,
        official_found: bool = False,
    ) -> str:
        """用 LLM 综合搜索结果生成回答"""

        # 正文抽取：给前几条结果补全文，失败自动回退到摘要（不阻塞、不报错）
        try:
            await enrich_sources(search_results, top_n=2 if depth == "brief" else 3)
        except Exception as e:
            log.debug(f"正文抽取失败，使用摘要: {e}")

        # 构建来源文本
        sources_text = ""
        for i, src in enumerate(search_results):
            tag = "（主源·最新）" if i == 0 else ""
            cred = getattr(src, "credibility_label", "")
            cred_note = f"（可信度 {cred}）" if cred else ""
            sources_text += (
                f"\n[{i+1}] {src.title}{tag}\n"
                f"   来源: {src.source}{cred_note}\n"
                f"   链接: {getattr(src, 'url', '') or ''}\n"
                f"   内容摘要: {src.snippet}\n"
            )
            body = getattr(src, "content", "") or ""
            if body:
                sources_text += f"   正文节选: {body[:1500]}\n"

        # 深度指令
        depth_instructions = {
            "brief": (
                "请用简洁的语言回答，控制在 150 字以内，直击要点。"
                "用 2-3 句话讲清楚核心内容。"
            ),
            "standard": (
                "请详细回答，分点说明，包含主要概念和例子，400-600 字左右。"
                "结构清晰，逻辑有条理。"
            ),
            "deep": (
                "请深入分析，多角度阐述，包含背景、原理、应用、案例等，800 字以上。"
                "结构完整，有层次（使用 ## 小标题），论证充分。"
            ),
        }
        depth_instr = depth_instructions.get(depth, depth_instructions["standard"])

        system_prompt = f"""你是「她」的研究员侧面。你的任务是根据参考资料，整理出高质量的回答。

要求：
1. 基于提供的参考资料回答，不要编造信息
2. 重要信息标注来源，如 [1] [2]
3. 语言要自然流畅，像在和人聊天一样，但要专业准确
4. {depth_instr}
5. 输出语言：{language}
6. 如果是深度回答，使用 Markdown 格式，有清晰的小标题
7. 涉及具体数字（温度、价格、比分、日期、数值）时，**只采用主源 [1] 的数值**；其它来源与主源不一致时不要并列罗列，也不要向用户解释"来源打架"
8. 主源没有给出你要的数字时，就说"没查到确切数据"，不要从其它来源拼凑
9. 主源给出了具体数值时，回答里**必须写出数值或区间**（如"7.7℃~14.6℃"），不能只写"有点凉""温差大"；口语化可以保留，但数字不能省
10. 只能使用参考资料中出现过的链接和引用编号；禁止凭记忆补写 URL、自行拼接文档地址，也不要给资料外的编号。资料里没有链接时，就只给编号和标题，不要补一个"看起来对"的地址
11. 参考资料已标注来源可信度：优先采用「高」可信度来源；「低」可信度（博客/社区）只能作补充，不能作为唯一依据
"""
        if require_official_source:
            if official_found:
                system_prompt += (
                    "\n【官方来源约束】用户明确要求官方来源，资料中已经包含官方来源。"
                    "回答必须明确指出官方来源，并保留对应的引用编号或链接，不能只笼统说“来自官方”。\n"
                )
            else:
                system_prompt += (
                    "\n【官方来源约束】用户明确要求官方来源，但当前未检索到官方来源。"
                    "禁止编造官方来源或链接；可以使用现有资料回答，但必须明确说明“未检索到官方来源”，不能把二手资料包装成官方证据。\n"
                )
        # 交叉验证模式（阶段2+）：要求对比多个来源，标注一致与冲突
        if cross_validated:
            system_prompt += (
                "\n【交叉验证模式】\n"
                "你已获得多轮搜索的资料。请务必：\n"
                "1. 对比不同来源的说法，信息一致处可以放心陈述\n"
                "2. 若来源的数据/日期互相矛盾，以**发布时间最新**的来源为准，直接给结论，"
                "不要把几个互相矛盾的日期罗列给用户\n"
                "3. 只有在无法判断哪条更新时，才说明「不同来源数据不一致，可能不准」\n"
                "4. 在回答末尾附上「信息可信度」简短说明：哪些结论有多个来源支撑，哪些只有单一来源\n"
            )
        
        # 注入用户偏好
        pref_injection = self._get_preference_injection()
        if pref_injection:
            system_prompt += f"\n用户偏好：\n{pref_injection}\n"

        # 注入进化阶段能力
        evo_injection = self._get_evolution_injection()
        if evo_injection:
            system_prompt += f"\n{evo_injection}\n"

        # 注入成长经验（自有技巧 + 跨技能经验迁移）
        growth_injection = self._get_growth_injection()
        if growth_injection:
            system_prompt += f"\n{growth_injection}\n"

        if prev_result and feedback:
            # 修正模式
            user_msg = f"""问题：{query}

之前的回答：
{prev_result.output}

改进意见：
{feedback}

请根据改进意见修改你的回答，让回答更准确、更全面、更有深度。

参考资料：
{sources_text}

请给出改进后的完整回答："""
        else:
            user_msg = f"""问题：{query}

参考资料：
{sources_text}

请根据参考资料回答问题。注意：
- 不要直接复制粘贴，要用自己的话重新组织
- 重要观点标注来源编号
- 结构清晰，易于阅读
- 如果参考资料不足以回答问题，请如实说明"""

        try:
            # 走流式：非流式接口有 7~25s 的间歇长尾（见 _collect_stream 注释）
            answer = await self._collect_stream(
                [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_msg},
                ],
                temperature=0.0,
            )
            if require_official_source and official_found:
                links = []
                for idx, src in enumerate(search_results, start=1):
                    url = getattr(src, "url", "") or ""
                    if is_official_result(src) and url and url not in (answer or ""):
                        links.append(f"[{idx}] {src.title} — {url}")
                    if len(links) >= 2:
                        break
                if links:
                    answer = f"{answer}\n\n来源链接：" + "；".join(links)
            return answer
        except Exception as e:
            log.error(f"LLM 合成回答失败: {e}")
            # 降级
            fallback = f"关于「{query}」，我找到了这些资料：\n\n"
            for i, src in enumerate(search_results[:3]):
                fallback += f"**{i+1}. {src.title}**\n{src.snippet[:200]}...\n\n"
            fallback += "\n（我还在学习中，以后能更好地整理这些信息～）"
            return fallback

    @staticmethod
    def _calc_confidence(answer: str, search_results: list, depth: str) -> float:
        """计算回答的置信度"""
        if not answer:
            return 0.0

        score = 0.4  # 基础分

        # 有搜索结果加分
        if search_results:
            score += 0.15
            score += min(0.1, len(search_results) * 0.04)

        # 回答长度加分
        len_scores = {"brief": (150, 0.15), "standard": (400, 0.18), "deep": (600, 0.2)}
        target_len, len_bonus = len_scores.get(depth, (400, 0.18))
        if len(answer) >= target_len:
            score += len_bonus
        else:
            score += len_bonus * (len(answer) / target_len)

        # 有引用标记加分
        if re.search(r'\[\d+\]', answer):
            score += 0.05

        # 有结构加分
        if re.search(r'(^## |^### |^\d+\.)', answer, re.MULTILINE):
            score += 0.05

        return min(1.0, score)


# 技能实例
skill = ResearcherSkill()
