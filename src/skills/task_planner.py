"""
任务分解器 — Task Planner
把用户的复杂需求拆解成技能调用链（DAG）

这是"她"的"思考"过程：接到任务后，先想想要分几步做，每步用什么技能。
"""
from __future__ import annotations

import datetime as _dt
import json
import logging
import re
from dataclasses import dataclass, field
from typing import Optional

from .base_skill import SkillContext
from .skill_manager import SkillManager

log = logging.getLogger(__name__)

# 用户明确要「落到文件」的意图；命中时计划末尾必须有一个 exporter 节点
_EXPORT_INTENT = re.compile(
    r"(?:保存|存|写|放|导出|生成|发我).{0,8}(?:文件|文档|本地|桌面|文件夹)"
    r"|存成文件|存为文件|归档|落盘"
    r"|(?:加到|加入|放进|生成|创建|写进|导出).{0,6}(?:日历|日程)"
)
# 落到日历而不是普通文本文件
_CALENDAR_INTENT = re.compile(r"日历|日程|提醒|行程表")


@dataclass
class TaskNode:
    """任务节点 — DAG 中的一个步骤"""
    id: str                           # 节点唯一 ID
    skill: str                        # 要调用的技能名
    description: str                  # 这一步要做什么（人可读）
    params: dict = field(default_factory=dict)   # 技能参数
    depends_on: list[str] = field(default_factory=list)  # 依赖的前置节点
    retry_on_fail: bool = True        # 失败是否重试
    max_retries: int = 2              # 最大重试次数

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "skill": self,
            "description": self.description,
            "params": self.params,
            "depends_on": self.depends_on,
        }


@dataclass
class TaskPlan:
    """任务执行计划 — 一个 DAG"""
    original_task: str                # 原始用户需求
    nodes: list[TaskNode] = field(default_factory=list)  # 所有节点
    summary: str = ""                 # 计划概述（她会念给用户听）

    def get_node(self, node_id: str) -> Optional[TaskNode]:
        for node in self.nodes:
            if node.id == node_id:
                return node
        return None

    def get_ready_nodes(self, completed: set[str]) -> list[TaskNode]:
        """获取所有可以执行的节点（依赖已完成）"""
        ready = []
        for node in self.nodes:
            if node.id in completed:
                continue
            # 检查所有依赖是否已完成
            if all(dep in completed for dep in node.depends_on):
                ready.append(node)
        return ready

    def to_dict(self) -> dict:
        return {
            "original_task": self.original_task,
            "summary": self.summary,
            "nodes": [n.to_dict() for n in self.nodes],
        }


class TaskPlanner:
    """
    任务分解器
    
    负责将用户的复杂需求拆解为有序的技能调用链。
    支持：
    - 顺序执行
    - 并行执行（多个技能同时跑）
    - 条件分支（根据前一步结果决定下一步）
    - 循环迭代（自循环优化）
    """

    def __init__(self, skill_manager: SkillManager):
        self.skill_manager = skill_manager

    async def plan(self, user_input: str, ctx: Optional[SkillContext] = None) -> TaskPlan:
        """
        为用户需求生成执行计划
        
        策略：
        1. 先尝试用 LLM 智能分解（效果好但慢一点）
        2. 如果 LLM 不可用，用规则匹配 + 技能匹配做简单分解
        """
        ctx = ctx or SkillContext(user_input=user_input)

        # 先用 LLM 智能规划
        try:
            plan = await self._plan_with_llm(user_input, ctx)
            if plan and plan.nodes:
                log.info(f"✅ LLM 任务规划完成: {len(plan.nodes)} 个步骤")
                return plan
        except Exception as e:
            log.warning(f"LLM 规划失败，降级到规则匹配: {e}")

        # 降级：简单规则匹配
        plan = await self._plan_simple(user_input, ctx)
        log.info(f"📋 规则匹配规划完成: {len(plan.nodes)} 个步骤")
        return plan

    async def _plan_with_llm(self, user_input: str, ctx: SkillContext) -> TaskPlan:
        """用 LLM 智能分解任务"""
        from .. import llm

        # 获取所有可用技能信息
        skills_info = self.skill_manager.list_skills()
        skills_json = json.dumps(skills_info, ensure_ascii=False, indent=2)

        system_prompt = """你是「她」的任务规划助手。你的任务是把用户的需求分解成若干个步骤，每个步骤调用一个技能来完成。

可用的技能列表（JSON 格式）：
{{skills}}

规划要求：
1. 仔细分析用户需求，确定需要哪些技能，以及执行顺序
2. 每个步骤调用一个技能，指定技能名和参数
3. 可以并行的步骤尽量并行（设置相同的依赖）
4. 步骤之间的依赖关系要清晰
5. 最后给出一个计划概述，用自然语言描述整个执行过程（"我会先...然后...同时..."）
6. 输出严格的 JSON 格式，不要有其他文字

输出 JSON 格式：
{
  "summary": "计划概述（一句话，自然语言，第一人称'我'）",
  "nodes": [
    {
      "id": "步骤ID（英文，如 step1、step2）",
      "skill": "技能名（必须是上面列表中的 name 字段）",
      "description": "这一步要做什么（中文，简短）",
      "params": {
        "参数名": "参数值"
      },
      "depends_on": ["依赖的步骤ID数组"]
    }
  ]
}

注意：
- params 中的具体参数值要根据技能的 params_schema 和用户需求来确定
- 如果用户问题很简单，只需要一个技能就能解决，那就只规划一步
- 如果用户明确要求"保存/导出/存成文件/写到本地"，最后必须增加一个 exporter 步骤，
  把前面整理好的内容保存成本地文件；exporter 的 content 不用填，会自动取上一步结果
- 如果用户要"生成日历/日程/提醒"，exporter 的 params 传 format="calendar"，
  并给 events 数组：{"title": "标题", "start": "2026-12-02 09:00", "location": "可选"}；
  start 用本地时间的 ISO 格式，不确定具体时间就不要编造
- 不要编造不存在的技能
"""

        user_msg = f"""用户需求：
{user_input}

请为这个需求生成执行计划。"""

        # 替换技能列表；补上当天日期，避免规划器把"明天"编造成别的日期
        system_prompt = system_prompt.replace("{{skills}}", skills_json)
        weekday = "一二三四五六日"[_dt.date.today().weekday()]
        system_prompt += (
            f"\n今天是 {_dt.date.today():%Y-%m-%d}（星期{weekday}），"
            "涉及相对日期（今天/明天/后天）时必须据此换算。"
        )

        try:
            response = llm.chat_once(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_msg},
                ],
                temperature=0.3,
            )

            # 解析 JSON
            plan_data = self._extract_json(response)
            if not plan_data:
                raise ValueError("无法从 LLM 响应中解析 JSON")

            # 构建 TaskPlan
            plan = TaskPlan(
                original_task=user_input,
                summary=plan_data.get("summary", "我来帮你完成这个任务～"),
            )

            for node_data in plan_data.get("nodes", []):
                # 验证技能是否存在
                skill_name = node_data.get("skill", "")
                if not self.skill_manager.get_skill(skill_name):
                    log.warning(f"LLM 规划了不存在的技能: {skill_name}，跳过")
                    continue

                node = TaskNode(
                    id=node_data.get("id", f"step_{len(plan.nodes)}"),
                    skill=skill_name,
                    description=node_data.get("description", ""),
                    params=node_data.get("params", {}),
                    depends_on=node_data.get("depends_on", []),
                )
                plan.nodes.append(node)

            if not plan.nodes:
                raise ValueError("没有有效的任务节点")

            return self._ensure_export_node(plan, user_input)

        except Exception as e:
            log.error(f"LLM 任务规划失败: {e}")
            raise

    def _ensure_export_node(self, plan: TaskPlan, user_input: str) -> TaskPlan:
        """用户明确要文件时，保证计划里有且只有一个可落盘的 exporter 节点。

        LLM 可能漏掉这一步，这里做确定性补齐：新节点依赖计划当前最后一步；
        若 LLM 给了 exporter 但没接线，则把它接到前一个节点上。
        """
        if not _EXPORT_INTENT.search(user_input or ""):
            return plan
        if not self.skill_manager.get_skill("exporter"):
            return plan

        calendar = bool(_CALENDAR_INTENT.search(user_input or ""))
        for index, node in enumerate(plan.nodes):
            if node.skill != "exporter":
                continue
            if not node.depends_on and index > 0:
                node.depends_on = [plan.nodes[index - 1].id]
            if calendar and not node.params.get("format"):
                node.params["format"] = "calendar"
            return plan

        plan.nodes.append(TaskNode(
            id="step_export",
            skill="exporter",
            description="把整理好的内容保存成文件",
            params={"format": "calendar"} if calendar else {},
            depends_on=[plan.nodes[-1].id] if plan.nodes else [],
        ))
        return plan

    async def _plan_simple(self, user_input: str, ctx: SkillContext) -> TaskPlan:
        """
        简单规则规划
        
        策略：
        1. 检测是否需要多技能协作（如"写文章+查资料" → 研究员+写作）
        2. 如果不需要，匹配最相关的技能单步执行
        """
        # 先检测多技能协作场景
        collab_plan = self._detect_collaboration(user_input)
        if collab_plan:
            return collab_plan

        # 匹配最相关的技能，单步执行
        matches = self.skill_manager.match_skills(user_input, top_k=3)

        if not matches:
            # 没有匹配的技能，返回空计划
            return TaskPlan(
                original_task=user_input,
                summary="这个问题我可以直接回答你～",
                nodes=[],
            )

        # 取最匹配的一个技能，单步执行
        best_skill, score = matches[0]

        plan = TaskPlan(
            original_task=user_input,
            summary=f"我来用「{best_skill.display_name}」帮你查查～",
        )

        plan.nodes.append(TaskNode(
            id="step1",
            skill=best_skill.name,
            description=f"用{best_skill.display_name}处理用户需求",
            params={"query": user_input},
            depends_on=[],
        ))

        return plan

    def _detect_collaboration(self, user_input: str) -> TaskPlan | None:
        """
        检测常见的多技能协作场景

        目前支持：
        - 研究员 + 写作：用户要求"写一篇关于XX的文章/报告/科普"
        - 任意链路 + 归档导出：用户要求"保存/导出成文件"
        """
        input_lower = user_input.lower()
        wants_export = bool(_EXPORT_INTENT.search(user_input))
        wants_calendar = bool(_CALENDAR_INTENT.search(user_input))

        write_keywords = [
            "写一篇", "写个", "写份", "撰写", "生成", "创作",
            "文章", "报告", "科普", "介绍文", "总结", "文档",
            "blog", "博客", "essay", "方案", "规划", "行程",
        ]
        is_write_task = any(kw in input_lower for kw in write_keywords)

        # 提取主题；要落文件时用完整诉求主题（保留"银川到北京"这类限定语）
        topic = self._topic_for_export(user_input) if wants_export else self._extract_topic(user_input)

        # 判断文章风格
        style = "popular_science"  # 默认科普
        if "报告" in input_lower:
            style = "report"
        elif "博客" in input_lower or "blog" in input_lower:
            style = "blog"
        elif "散文" in input_lower or "随笔" in input_lower:
            style = "essay"

        # 判断长度
        length = "medium"  # 默认中等
        if "简短" in input_lower or "短一点" in input_lower or "简要" in input_lower:
            length = "short"
        elif "详细" in input_lower or "深入" in input_lower or "长一点" in input_lower:
            length = "long"

        has_researcher = self.skill_manager.get_skill("researcher") is not None
        has_writer = self.skill_manager.get_skill("writer") is not None
        has_exporter = self.skill_manager.get_skill("exporter") is not None

        def _export_node(dep: str) -> TaskNode:
            params = {"title": topic}
            if wants_calendar:
                params["format"] = "calendar"
            return TaskNode(
                id="step_export",
                skill="exporter",
                description="把整理好的内容保存成文件",
                params=params,
                depends_on=[dep],
            )

        # 场景 1：写文章/报告/科普文 + 需要资料
        if is_write_task and has_researcher and has_writer:
            plan = TaskPlan(
                original_task=user_input,
                summary=f"我先帮你查查「{topic}」的资料，然后整理成一篇文章给你～",
            )

            # Step 1: 研究员收集资料
            plan.nodes.append(TaskNode(
                id="step_research",
                skill="researcher",
                description=f"收集「{topic}」的相关资料",
                params={
                    "query": topic,
                    "depth": "deep" if length == "long" else "standard",
                },
                depends_on=[],
            ))

            # Step 2: 写作整理成文章
            plan.nodes.append(TaskNode(
                id="step_write",
                skill="writer",
                description=f"撰写关于「{topic}」的文章",
                params={
                    "topic": topic,
                    "style": style,
                    "length": length,
                },
                depends_on=["step_research"],
            ))

            if wants_export and has_exporter:
                plan.nodes.append(_export_node("step_write"))
                plan.summary = f"我先查「{topic}」的资料，整理成文章后保存成文件给你～"

            return plan

        # 场景 2：检索/整理 + 保存文件（必须有 exporter 才有意义）
        if wants_export and has_exporter and (has_researcher or has_writer):
            plan = TaskPlan(
                original_task=user_input,
                summary=f"我先帮你整理「{topic}」，然后保存成文件给你～",
            )

            last_id = ""
            if has_researcher:
                plan.nodes.append(TaskNode(
                    id="step_research",
                    skill="researcher",
                    description=f"收集「{topic}」的相关资料",
                    params={"query": topic},
                    depends_on=[],
                ))
                last_id = "step_research"

            if has_writer:
                plan.nodes.append(TaskNode(
                    id="step_write",
                    skill="writer",
                    description=f"把「{topic}」整理成结构化内容",
                    params={"topic": topic, "style": style, "length": length},
                    depends_on=[last_id] if last_id else [],
                ))
                last_id = "step_write"

            plan.nodes.append(_export_node(last_id))
            return plan

        return None

    @staticmethod
    def _topic_for_export(user_input: str) -> str:
        """要导出文件时，保留完整诉求主题，只去掉口语前缀和"保存成文件"尾巴。"""
        text = re.sub(
            r"^(?:帮我|请|麻烦|我想|能帮我|可以帮我)\s*", "", (user_input or "").strip()
        )
        text = re.sub(
            r"^(?:查一下|查一查|搜一下|搜一搜|搜索一下|搜索|查询|检索|找一下|找找)\s*", "", text
        )
        text = re.sub(
            r"(?:[，,；;]\s*)?(?:并|然后|再|最后|同时)?\s*(?:帮我)?"
            r"(?:把(?:它|这份|这些|内容)?\s*)?"
            r"(?:保存|存|导出|生成|写)(?:成|为|到)?[^，,。；;]*?"
            r"(?:文件|文档|本地|桌面|文件夹)[^。]*$",
            "",
            text,
        )
        text = text.strip(" ，,。；;")
        return (text or user_input or "").strip()[:60]

    @staticmethod
    def _extract_topic(user_input: str) -> str:
        """从用户输入中提取主题关键词"""
        import re

        # 先清理常见前缀
        cleaned = user_input.strip()
        
        # 模式 1："写一篇关于XX的文章/报告/科普..."
        m = re.search(
            r'(?:写|撰写|创作|生成|整理)(?:一篇|一份|一个|一下)?\s*(?:关于|有关|对于)?\s*(.+?)\s*(?:的|这篇|这篇关于)?\s*(?:文章|报告|科普文|介绍文|总结|文档|博客|essay)',
            cleaned
        )
        if m:
            topic = m.group(1).strip()
            if topic and len(topic) >= 2:
                return topic

        # 模式 2："关于XX的..."
        m = re.search(r'(?:关于|有关|对于)\s*(.+?)\s*(?:的|方面|问题|介绍|解释|分析)', cleaned)
        if m:
            topic = m.group(1).strip()
            if topic and len(topic) >= 2:
                return topic

        # 模式 3："介绍一下XX" / "解释一下XX"
        m = re.search(r'(?:介绍|解释|说明|分析|讲讲|谈谈|聊聊)\s*(?:一下|下)\s*(.+)$', cleaned)
        if m:
            topic = m.group(1).strip()
            if topic and len(topic) >= 2:
                return topic

        # 模式 4："XX是什么" / "什么是XX"
        m = re.search(r'什么是\s*(.+?)\s*[？?]?$', cleaned)
        if m:
            topic = m.group(1).strip()
            if topic and len(topic) >= 2:
                return topic
        m = re.search(r'^(.+?)\s*是什么', cleaned)
        if m:
            topic = m.group(1).strip()
            if topic and len(topic) >= 2:
                return topic

        # 模式 5：去掉"写一篇XX"直接取后面的
        m = re.search(r'(?:写|撰写|创作|生成)(?:一篇|一份|一个)?\s*(.+)$', cleaned)
        if m:
            topic = m.group(1).strip()
            # 清理尾部的常见后缀
            topic = re.sub(r'\s*(文章|报告|科普|介绍|总结|说明)$', '', topic).strip()
            if topic and len(topic) >= 2:
                return topic

        # 兜底：直接用原输入（截断）
        return cleaned[:60]

    def _extract_json(self, text: str) -> Optional[dict]:
        """从文本中提取 JSON 对象"""
        # 尝试直接解析
        try:
            return json.loads(text.strip())
        except json.JSONDecodeError:
            pass

        # 尝试找 ```json ... ``` 块
        import re
        match = re.search(r'```(?:json)?\s*\n?\s*(\{[\s\S]*?\})\s*\n?```', text)
        if match:
            try:
                return json.loads(match.group(1))
            except json.JSONDecodeError:
                pass

        # 尝试找第一个 { 到最后一个 }
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            try:
                return json.loads(text[start:end + 1])
            except json.JSONDecodeError:
                pass

        return None
