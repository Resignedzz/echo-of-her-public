"""技能路由前置闸门与规则词表一致性测试。"""
import pytest

from src.skills.skill_router import GATE_CUES, RULE_MAP, _gate, _rule_decide


def test_every_rule_cue_can_pass_gate():
    """规则表声明的 cue 不应被前置闸门静默截断。"""
    for _skill, cues in RULE_MAP:
        for cue in cues:
            message = f"请帮我处理：{cue}"
            assert _gate(message), f"RULE_MAP cue 未覆盖 GATE_CUES: {cue}"


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("写一个 Python 函数，判断列表是否为升序并返回布尔值，附上调用示例。", "coder"),
        ("写一个脚本批量重命名文件", "coder"),
        ("帮我调试这段程序", "coder"),
        ("实现一个排序算法", "coder"),
        ("写一封邮件请假", "writer"),
        ("写文案推广新品", "writer"),
    ],
)
def test_previously_missing_cues_route_to_expected_skill(message, expected):
    assert _gate(message)
    decision = _rule_decide(message)
    assert decision is not None
    assert decision["skill"] == expected
    assert decision["confidence"] >= 0.8


def test_gate_still_preserves_emotional_veto():
    assert not _gate("我好累，不想说话")
    assert not _gate("我觉得这个函数很难")
    assert "我好累" not in GATE_CUES
