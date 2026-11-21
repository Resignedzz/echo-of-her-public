"""M2 因果审计的干预选择测试。"""
from src.tools.causal_audit import MEMORY_MARK, PREF_MARK, pick_intervention


def test_reference_block_is_replaced():
    system = "人设\n\n偏好\n\n### 参考资料（用它回答）\n[1] 长资料\n内容"

    new_system, strategy = pick_intervention(system)

    assert strategy == "reference"
    assert "长资料" not in new_system
    assert "（本轮没有参考资料）" in new_system


def test_relationship_block_is_removed_before_preference():
    system = "人设\n\n根据用户偏好调整你的回答风格：\n- 引导\n\n【关于你们的关系】\n- 不太熟\n- 保持礼貌\n\n结尾"

    new_system, strategy = pick_intervention(system)

    assert strategy == "relationship"
    assert "【关于你们的关系】" not in new_system
    assert "不太熟" not in new_system
    assert PREF_MARK in new_system
    assert "结尾" in new_system


def test_preference_block_is_removed_when_alone():
    system = "人设\n\n根据用户偏好调整你的回答风格：\n- 引导\n\n结尾"

    new_system, strategy = pick_intervention(system)

    assert strategy == "preference"
    assert PREF_MARK not in new_system
    assert "结尾" in new_system


def test_returns_none_without_injectable_context():
    assert pick_intervention("只有基础人设") is None


def test_target_memory_removes_only_memory_when_reference_exists():
    system = "人设\n\n你记得：用户叫林舟；喜欢徒步。\n\n【关于你们的关系】\n- 保持礼貌\n\n### 参考资料\n[1] 内容"

    new_system, strategy = pick_intervention(system, target="memory")

    assert strategy == "memory"
    assert MEMORY_MARK not in new_system
    assert "林舟" not in new_system
    assert "【关于你们的关系】" in new_system
    assert "### 参考资料" in new_system


def test_target_memory_does_not_fall_back_to_other_components():
    system = "人设\n\n【关于你们的关系】\n- 保持礼貌"

    assert pick_intervention(system, target="memory") is None
