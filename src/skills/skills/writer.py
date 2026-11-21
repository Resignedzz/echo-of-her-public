"""
写作技能 — Writer Skill
她的"写作"侧面：根据资料撰写文章、报告、科普文等

这个技能通常不单独使用，而是和研究员技能配合：
研究员先收集资料 → 写作再整理成文章
"""
from __future__ import annotations

import logging
import re

from ..base_skill import Skill, SkillContext, SkillResult

log = logging.getLogger(__name__)


class WriterSkill(Skill):
    """写作技能"""

    name = "writer"
    display_name = "写作"
    description = "撰写文章、报告、科普文、总结等，根据资料整理成结构化的内容"
    icon = "✍️"
    category = "content"
    version = "1.0.0"

    tags = [
        "写文章", "写作", "撰文", "报告", "总结", "整理",
        "科普", "介绍文", "文档", "文章", "撰写",
        "生成", "创作", "编辑", "润色",
    ]

    params_schema = {
        "topic": {"type": "string", "description": "文章主题", "required": True},
        "style": {"type": "string", "description": "文章风格: popular_science/report/essay/blog", "default": "popular_science"},
        "length": {"type": "string", "description": "文章长度: short/medium/long", "default": "medium"},
        "materials": {"type": "string", "description": "参考资料/素材（通常来自研究员技能）", "default": ""},
        "language": {"type": "string", "description": "输出语言", "default": "中文"},
    }

    max_iterations = 2
    need_verification = True

    def __init__(self):
        super().__init__()

    def _get_evolution_stages(self) -> list:
        from ..skill_growth import EvolutionStage
        return [
            EvolutionStage(
                stage=1, name="写作", icon="✍️", unlock_level=1,
                title="学徒",
                description="刚开始写作，能完成基础的文字创作。",
                abilities=["基础写作", "语法正确", "结构清晰"],
                color="#81c784",
            ),
            EvolutionStage(
                stage=2, name="作家", icon="📝", unlock_level=3,
                title="创作者",
                description="能灵活变换多种风格，善用修辞手法。",
                abilities=["基础写作", "语法正确", "结构清晰", "多风格变换", "修辞润色"],
                color="#66bb6a",
            ),
            EvolutionStage(
                stage=3, name="文学作家", icon="📖", unlock_level=6,
                title="大师",
                description="能进行长篇创作，擅长人物塑造和情感描写。",
                abilities=["基础写作", "语法正确", "结构清晰", "多风格变换", "修辞润色", "长篇创作", "人物塑造"],
                color="#43a047",
            ),
            EvolutionStage(
                stage=4, name="文学大师", icon="👑", unlock_level=10,
                title="文豪",
                description="能进行史诗级创作，拥有独特的文学风格和创新能力。",
                abilities=["基础写作", "语法正确", "结构清晰", "多风格变换", "修辞润色", "长篇创作", "人物塑造", "史诗级创作", "文学创新"],
                color="#2e7d32",
            ),
        ]

    async def _execute(self, ctx: SkillContext, **params) -> SkillResult:
        """执行写作任务"""
        topic = params.get("topic", "")
        style = params.get("style", "popular_science")
        length = params.get("length", "medium")
        materials = params.get("materials", "")
        language = params.get("language", "中文")

        # 从上下文获取前置技能的结果（多技能协作时用）
        prev_results = ctx.extra.get("prev_results", {})
        if not materials and prev_results:
            # 从第一个前置技能的结果中提取资料
            for prev_id, prev_res in prev_results.items():
                if hasattr(prev_res, 'output') and prev_res.output:
                    materials = prev_res.output
                    break
                if isinstance(prev_res, dict) and prev_res.get('output'):
                    materials = prev_res['output']
                    break

        prev_result = ctx.extra.get("prev_result")
        feedback = ctx.extra.get("refine_feedback", "")

        # 生成文章
        article = await self._generate_article(
            topic=topic,
            style=style,
            length=length,
            materials=materials,
            language=language,
            prev_result=prev_result,
            feedback=feedback,
        )

        # 计算置信度
        confidence = self._calc_confidence(article, style, length, materials)

        return SkillResult(
            success=True,
            output=article,
            data={
                "topic": topic,
                "style": style,
                "length": length,
                "has_materials": bool(materials),
                "word_count": len(article),
            },
            confidence=confidence,
        )

    async def _verify(self, ctx: SkillContext, result: SkillResult, **params) -> dict:
        """验证文章质量"""
        topic = params.get("topic", "")
        style = params.get("style", "popular_science")
        length = params.get("length", "medium")
        article = result.output
        has_materials = result.data.get("has_materials", False)

        issues = []
        score = result.confidence

        # 维度 1：长度检查
        length_targets = {"short": (300, 500), "medium": (600, 1000), "long": (1200, 2000)}
        min_len, max_len = length_targets.get(length, (600, 1000))
        actual_len = len(article)

        if actual_len < min_len:
            issues.append(f"文章太短（{actual_len}字），要求至少{min_len}字")
            score -= 0.15
        elif actual_len > max_len * 1.5:
            issues.append("文章可能太长了")
            score -= 0.05

        # 维度 2：结构完整性
        structure_score = self._check_structure(article, style)
        if structure_score < 0.5:
            issues.append("文章结构不够完整")
            score -= 0.1

        # 维度 3：主题相关性
        topic_relevance = self._check_topic_relevance(article, topic)
        if topic_relevance < 0.4:
            issues.append("文章可能偏离了主题")
            score -= 0.15

        # 维度 4：是否使用了参考资料
        if has_materials and not self._check_materials_used(article):
            issues.append("没有充分利用提供的参考资料")
            score -= 0.05

        # 最终判断
        score = max(0.0, min(1.0, score))
        passed = score >= 0.6

        feedback = ""
        if not passed:
            if issues:
                feedback = "需要改进：" + "；".join(issues[:3]) + "。请进一步完善文章的结构和内容。"
            else:
                feedback = "文章质量还需要提升，请优化内容深度和结构。"

        return {
            "passed": passed,
            "score": score,
            "feedback": feedback,
            "issues": issues,
            "dimensions": {
                "length_ok": min_len <= actual_len <= max_len,
                "structure_score": round(structure_score, 2),
                "topic_relevance": round(topic_relevance, 2),
                "actual_length": actual_len,
            },
        }

    async def _refine(
        self, ctx: SkillContext, prev_result: SkillResult, feedback: str,
        iteration: int, **params
    ) -> SkillResult:
        """根据反馈修改文章"""
        ctx.extra["refine_feedback"] = feedback
        ctx.extra["refine_iteration"] = iteration
        ctx.extra["prev_result"] = prev_result
        return await self._execute(ctx, **params)

    # ─── 内部方法 ──────────────────────────────────

    async def _generate_article(
        self,
        topic: str,
        style: str,
        length: str,
        materials: str,
        language: str,
        prev_result: SkillResult | None = None,
        feedback: str = "",
    ) -> str:
        """用 LLM 生成文章"""
        from ... import llm

        # 风格描述
        style_desc = {
            "popular_science": "科普文风格，通俗易懂，适合大众阅读，有趣味性",
            "report": "正式报告风格，结构严谨，数据准确，逻辑清晰",
            "essay": "散文随笔风格，有个人观点，文字优美，情感真挚",
            "blog": "博客风格，轻松活泼，口语化，有互动感",
        }.get(style, "科普文风格")

        # 长度描述
        length_desc = {
            "short": "约 300-500 字，简洁精炼",
            "medium": "约 800-1200 字，内容充实",
            "long": "约 1500-2000 字，详尽深入",
        }.get(length, "约 800-1200 字")

        system_prompt = f"""你是「她」的写作侧面。你的任务是根据给定的主题和资料，写出一篇高质量的{style_desc}文章。

写作要求：
1. 主题明确，围绕中心展开
2. 结构清晰，有开头、主体、结尾
3. 使用 Markdown 格式，有标题（##）、分点、分段
4. 语言自然流畅，符合「她」的说话风格（温柔、有思想、不刻板）
5. 长度：{length_desc}
6. 输出语言：{language}
7. 如果提供了参考资料，要基于资料来写，不要编造事实
8. 适当加入过渡和连接，让文章读起来自然
"""
        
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
            user_msg = f"""文章主题：{topic}

之前写的文章：
{prev_result.output}

修改意见：
{feedback}

参考资料：
{materials or '（无额外参考资料，请根据已有知识和修改意见改进）'}

请根据修改意见重写文章，让文章更完善。

请输出修改后的完整文章："""
        else:
            user_msg = f"""文章主题：{topic}

参考资料：
{materials or '（请根据你的知识来写，但要注意准确性）'}

请写一篇关于「{topic}」的文章。

要求：
- 有吸引力的标题
- 结构清晰，分几个部分
- 内容充实，有干货
- 结尾有总结或思考
- 不要太官方，要像「她」在说话一样

请输出完整文章："""

        try:
            # 默认 512 tokens 会把 medium/long 文章截成半句，按目标长度给足生成预算。
            output_tokens = {"short": 768, "medium": 1536, "long": 3072}.get(length, 1536)
            article = llm.chat_once(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_msg},
                ],
                temperature=0.8,
                max_tokens=output_tokens,
            )
            return article.strip()
        except Exception as e:
            log.error(f"写作生成失败: {e}")
            return f"# {topic}\n\n（写文章出了点小问题，我再练练～）"

    @staticmethod
    def _check_structure(article: str, style: str) -> float:
        """检查文章结构完整性"""
        score = 0.3  # 基础分

        # 有标题
        if re.search(r'^# ', article, re.MULTILINE):
            score += 0.2
        elif article.startswith('#'):
            score += 0.15

        # 有小标题
        section_count = len(re.findall(r'^## ', article, re.MULTILINE))
        if section_count >= 3:
            score += 0.25
        elif section_count >= 2:
            score += 0.2
        elif section_count >= 1:
            score += 0.1

        # 有分段（空行分隔）
        paragraph_count = len(re.split(r'\n\n+', article.strip()))
        if paragraph_count >= 5:
            score += 0.15
        elif paragraph_count >= 3:
            score += 0.1

        return min(1.0, score)

    @staticmethod
    def _check_topic_relevance(article: str, topic: str) -> float:
        """检查文章与主题的相关性"""
        if not topic:
            return 1.0

        article_lower = article.lower()
        topic_lower = topic.lower()

        # 提取主题关键词
        topic_words = set(re.findall(r'[\w\u4e00-\u9fff]+', topic_lower))
        topic_words = {w for w in topic_words if len(w) >= 2}

        if not topic_words:
            return 0.8

        # 计算关键词在文章中的出现率
        hits = sum(1 for w in topic_words if w in article_lower)
        return min(1.0, hits / len(topic_words))

    @staticmethod
    def _check_materials_used(article: str) -> bool:
        """简单检查是否使用了参考资料（是否有引用标记）"""
        return bool(re.search(r'\[\d+\]', article))

    @staticmethod
    def _calc_confidence(article: str, style: str, length: str, materials: str) -> float:
        """计算文章置信度"""
        if not article:
            return 0.0

        score = 0.4

        # 长度加分
        length_targets = {"short": 400, "medium": 800, "long": 1500}
        target = length_targets.get(length, 800)
        if len(article) >= target:
            score += 0.2
        else:
            score += 0.2 * (len(article) / target)

        # 有资料加分
        if materials:
            score += 0.1

        # 结构加分
        if re.search(r'^## ', article, re.MULTILINE):
            score += 0.15

        # 标题加分
        if re.search(r'^# ', article, re.MULTILINE):
            score += 0.05

        return min(1.0, score)


# 技能实例
skill = WriterSkill()
