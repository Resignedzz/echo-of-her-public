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


# P0 复验（2026-11-23）真实闲聊样本：全部不应触发
CHITCHAT_SAMPLES = [
    "今天好累啊，什么都不想干",
    "我有点难过，想和你说说话",
    "今天被领导骂了，好委屈",
    "晚上一个人有点孤单",
    "我没事，就是有点想哭",
    "今天心情超好哈哈哈",
    "最近压力好大，睡不着",
    "我是不是太敏感了",
    "晚安啦，明天见",
    "早呀，你睡得好吗",
    "在吗",
    "我刚吃完饭，好撑",
    "外面下雨了，听着挺舒服",
    "周末打算宅在家",
    "你觉得我该不该换个工作",
    "你觉得人为什么会做梦",
    "你说什么是幸福啊",
    "你觉得我今天穿的这身好看吗",
    "我在想要不要养只猫，你怎么看",
    "你觉得我是不是想太多了",
    "今天天气真好，适合睡觉",
    "你说的那个电影是什么来着，我忘了",
    "你为什么总是这么可爱",
    "我什么时候才能像你一样淡定",
    "好想研究一下你的脑回路",
    "跟你介绍下我今天遇到的事",
    "抱抱，今天超想你",
    "陪我聊会儿天吧",
    "你会不会嫌我烦呀",
    "我喜欢你",
]


@pytest.mark.parametrize("message", CHITCHAT_SAMPLES)
def test_chitchat_never_passes_gate(message):
    assert not _gate(message)


# 收紧主观否决后，真实任务请求不能被误伤
@pytest.mark.parametrize(
    "message",
    [
        "帮我查一下 Python 3.13 是什么",
        "我想知道 Python 是什么语言",
        "查一下今天天气",
        "介绍一下 asyncio 的用法",
        "翻译这段文字成英文",
        "写个脚本批量重命名文件",
        "帮我搜一下最新新闻",
    ],
)
def test_task_requests_still_pass_gate(message):
    assert _gate(message)
