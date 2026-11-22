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


PERSONA_SYSTEM = (
    "你叫沈知夏。以下是你的人格设定，请严格按照这些特征说话。\n"
    "【说话风格】\n常用语气词：诶、呐\n消息长度：短句连发\n\n"
    "【情感表达】\n表达爱意：用细节\n\n"
    "【性格标签】外冷内热、行动派\n\n"
    "【你了解的关于他的事】\n- 名字: 阿树\n\n"
    "【你们的记忆】\n- 日常：夜跑\n\n"
    "说话自然简短（一两句为主），像真实聊天别像AI。你就是沈知夏，不是AI助手。"
)


def test_target_persona_removes_persona_but_keeps_memory_and_tail():
    new_system, strategy = pick_intervention(PERSONA_SYSTEM, target="persona")

    assert strategy == "persona"
    assert "以下是你的人格设定" not in new_system
    assert "常用语气词" not in new_system
    assert "外冷内热" not in new_system
    assert "【你了解的关于他的事】" in new_system
    assert "【你们的记忆】" in new_system
    assert "说话自然简短" in new_system


def test_target_persona_does_not_fall_back_to_relationship():
    system = "人设\n\n【关于你们的关系】\n- 保持礼貌"

    assert pick_intervention(system, target="persona") is None
