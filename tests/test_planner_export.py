"""任务规划：用户要文件时，计划末尾要稳定出现 exporter 节点。"""
from src.skills.task_planner import TaskNode, TaskPlan, TaskPlanner


class FakeManager:
    def __init__(self, names):
        self.names = set(names)

    def get_skill(self, name):
        return object() if name in self.names else None


def test_write_and_export_chain():
    planner = TaskPlanner(FakeManager({"researcher", "writer", "exporter"}))
    plan = planner._detect_collaboration(
        "帮我查一下银川到北京的高铁，整理成一份出行方案并保存成文件"
    )

    assert plan is not None
    assert [n.skill for n in plan.nodes] == ["researcher", "writer", "exporter"]
    assert plan.nodes[-1].depends_on == ["step_write"]
    assert "银川" in plan.nodes[0].params["query"]


def test_research_and_export_chain():
    planner = TaskPlanner(FakeManager({"researcher", "writer", "exporter"}))
    plan = planner._detect_collaboration("查一下银川到北京的高铁并保存成文件")

    assert plan is not None
    assert [n.skill for n in plan.nodes] == ["researcher", "writer", "exporter"]


def test_llm_plan_without_exporter_is_completed():
    planner = TaskPlanner(FakeManager({"researcher", "exporter"}))
    plan = TaskPlan(
        original_task="查资料并存成文件",
        nodes=[TaskNode(id="step1", skill="researcher", description="查资料")],
    )

    out = planner._ensure_export_node(plan, "查一下银川到北京的高铁并保存成文件")

    assert [n.skill for n in out.nodes] == ["researcher", "exporter"]
    assert out.nodes[-1].depends_on == ["step1"]


def test_calendar_intent_sets_format():
    planner = TaskPlanner(FakeManager({"researcher", "writer", "exporter"}))
    plan = planner._detect_collaboration("查一下银川到北京的高铁，明天上午9点出发，生成日程")

    assert plan is not None
    assert plan.nodes[-1].skill == "exporter"
    assert plan.nodes[-1].params.get("format") == "calendar"


def test_llm_exporter_without_format_gets_calendar():
    planner = TaskPlanner(FakeManager({"researcher", "exporter"}))
    plan = TaskPlan(
        original_task="生成日程",
        nodes=[
            TaskNode(id="step1", skill="researcher", description="查资料"),
            TaskNode(id="step2", skill="exporter", description="存日程", depends_on=["step1"]),
        ],
    )

    out = planner._ensure_export_node(plan, "明天上午9点出发，生成日程")

    assert out.nodes[-1].params.get("format") == "calendar"


def test_no_export_intent_keeps_plan():
    planner = TaskPlanner(FakeManager({"researcher", "exporter"}))
    plan = TaskPlan(
        original_task="查资料",
        nodes=[TaskNode(id="step1", skill="researcher", description="查资料")],
    )

    out = planner._ensure_export_node(plan, "查一下银川到北京的高铁")

    assert [n.skill for n in out.nodes] == ["researcher"]
