"""
研究员技能 — Researcher Skill
她的"研究"侧面：搜索信息、整理资料、回答知识性问题
"""
from __future__ import annotations

import logging
import re

from ..base_skill import Skill, SkillContext, SkillResult
from ..search_tools import web_search

log = logging.getLogger(__name__)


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
        "什么是", "为什么", "怎么", "如何", "介绍", "解释",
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
        query = params.get("query", ctx.user_input)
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
        search_results = await web_search(query, limit=5 if depth != "brief" else 3, sources=search_sources)

        if not search_results.results:
            return SkillResult(
                success=False,
                error=f"没有找到关于「{query}」的相关资料",
                confidence=0.0,
            )

        research_rounds = 1
        follow_up_queries: list[str] = []

        # Step 1.5（多轮交叉验证，阶段2+ 解锁）：
        # 从首轮结果中提取关键论断/疑点 → 生成验证查询 → 二次搜索 → 合并来源
        cross_validation = None
        if multi_round:
            follow_up_queries = await self._extract_follow_up_queries(
                query=query,
                search_results=search_results.results,
                language=language,
            )
            if follow_up_queries:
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

        # Step 2: 综合搜索结果生成回答
        answer = await self._synthesize_answer(
            query=query,
            search_results=search_results.results,
            depth=depth,
            language=language,
            prev_result=prev_result,
            feedback=feedback,
            iteration=iteration,
            cross_validated=bool(cross_validation),
        )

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
                # P3：可观测的能力差异
                "research_rounds": research_rounds,
                "follow_up_queries": follow_up_queries,
                "cross_validation": cross_validation,
                "evolution_stage": stage.stage,
                "evolution_name": stage.name,
            },
            confidence=confidence,
        )

    async def _extract_follow_up_queries(
        self, query: str, search_results: list, language: str = "中文",
    ) -> list[str]:
        """（阶段2+ 能力）从首轮搜索结果中提取疑点/关键论断，生成交叉验证查询

        返回 2~3 个用于二次搜索的查询字符串。失败时返回空列表（降级为单轮）。
        """
        import json as _json
        from ... import llm

        snippets = ""
        for i, src in enumerate(search_results[:5]):
            snippets += f"[{i+1}] {src.title}: {src.snippet[:200]}\n"

        prompt = f"""你在对一个问题做交叉验证研究。原始问题：{query}

首轮搜索得到的信息：
{snippets}

请找出其中**最需要验证的关键论断、可能存在争议或信息不足的点**，并生成 2~3 个用于二次搜索的验证查询。
要求：
- 每个查询应针对一个具体的论断或疑点
- 查询要具体、可搜索，不要重复原始问题
- 用{language}输出

只输出 JSON 数组，例如：["查询1", "查询2"]"""

        try:
            raw = llm.chat_once(
                messages=[{"role": "user", "content": prompt}],
                temperature=0.3,
            )
            m = re.search(r"\[[\s\S]*\]", raw)
            if not m:
                return []
            queries = _json.loads(m.group(0))
            queries = [q.strip() for q in queries if isinstance(q, str) and q.strip()]
            return queries[:3]
        except Exception as e:
            log.warning(f"提取交叉验证查询失败，降级为单轮搜索: {e}")
            return []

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

        # 最终判断
        score = max(0.0, min(1.0, score))
        passed = score >= 0.6  # 及格线

        feedback = ""
        if not passed:
            if issues:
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
        if "来源" in feedback or "不够全面" in feedback:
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
    ) -> str:
        """用 LLM 综合搜索结果生成回答"""
        from ... import llm

        # 构建来源文本
        sources_text = ""
        for i, src in enumerate(search_results):
            sources_text += (
                f"\n[{i+1}] {src.title}\n"
                f"   来源: {src.source}\n"
                f"   内容摘要: {src.snippet}\n"
            )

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
"""
        # 交叉验证模式（阶段2+）：要求对比多个来源，标注一致与冲突
        if cross_validated:
            system_prompt += (
                "\n【交叉验证模式】\n"
                "你已获得多轮搜索的资料。请务必：\n"
                "1. 对比不同来源的说法，信息一致处可以放心陈述\n"
                "2. 来源之间存在冲突或出入时，明确指出差异，不要回避\n"
                "3. 在回答末尾附上「信息可信度」简短说明：哪些结论有多个来源支撑，哪些只有单一来源\n"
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
            answer = llm.chat_once(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_msg},
                ],
                temperature=0.7,
            )
            return answer.strip()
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
