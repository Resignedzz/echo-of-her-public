"""
Echo of Her — 人格 & 关系记忆提取器
基于 ex-skill 的 memory_analyzer / persona_analyzer prompt 模板改造
适配 DeepSeek / Ollama 双后端
"""

import json
import re

from . import llm


# ═══════════════════════════════════════════════════════
# Prompt 模板
# ═══════════════════════════════════════════════════════

MEMORY_ANALYSIS_PROMPT = """你是一个关系记忆分析器。从以下聊天记录中提取关系记忆。

## 提取维度
1. **关系时间线** — 认识方式/时间、确定关系、关键节点、分手时间/原因
2. **日常模式** — 聊天频率、谁主动多、约会模式、话题分布
3. **共同经历** — 一起去过的地方、一起做的事、旅行、inside jokes
4. **饮食偏好** — 爱吃什么/不爱吃什么、常去餐厅、做饭习惯
5. **兴趣爱好** — 喜欢的音乐/电影/书/游戏、日常爱好
6. **争吵模式** — 常见原因、吵架反应、谁先道歉、冷战时长
7. **甜蜜时刻** — 心动瞬间、表达爱意方式、日常小甜蜜
8. **分手相关** — 分手原因、最后对话、分手后状态

## 规则
- 聊天记录中的事实优先于推测
- 同时保留好的和不好的记忆
- 提取"反复出现"的模式而非一次性事件
- 如果聊天记录不足，对缺失维度标注"未知"

## 严格以 JSON 数组返回，每条包含：
- category: timeline/daily/shared/diet/hobby/conflict/sweet/breakup
- content: 具体记忆描述（一句话）
- importance: 0.0-1.0

只输出 JSON，不要其他文字。

## 聊天记录
目标人物：{target_name}
时间跨度：{date_span}
总消息数：{total}，目标消息：{target_count}

{messages}"""

PERSONA_ANALYSIS_PROMPT = """你是一个性格分析器。从以下聊天记录和风格统计中提取人格画像。

## 分析维度

### 1. 说话风格
语气词、标点习惯、emoji/表情包使用、消息长度模式、称呼方式、口头禅

### 2. 情感表达模式
表达爱意方式、生气方式、开心/难过表达、撒娇方式、安慰方式

### 3. 依恋类型
安全型/焦虑型/回避型/混乱型（从聊天模式推断）

### 4. 决策模式
理性vs感性、果断vs纠结、计划vs随性

### 5. 人际行为
关系角色、边界感、嫉妒程度、承诺态度

## 风格统计数据
{style_stats}

## 消息样本（前40条）
{samples}

## 输出严格 JSON 对象：
{{
  "speaking_style": {{
    "particles": ["常用语气词列表"],
    "punctuation": "标点习惯描述",
    "emoji_style": "emoji使用风格",
    "msg_length": "短句/中等/长段落",
    "nickname_for_user": "怎么叫对方",
    "nickname_self": "怎么自称",
    "catchphrases": ["口头禅列表"]
  }},
  "emotional_pattern": {{
    "love_expression": "表达爱意方式",
    "anger_pattern": "生气方式",
    "happy_pattern": "开心表达",
    "sad_pattern": "难过表达",
    "flirt_style": "撒娇方式",
    "comfort_style": "安慰方式"
  }},
  "attachment_type": "安全型/焦虑型/回避型/混乱型",
  "decision_pattern": {{
    "thinking": "理性/感性/混合",
    "speed": "果断/纠结/随情况",
    "planning": "计划型/随性型"
  }},
  "interpersonal": {{
    "role": "照顾者/被照顾者/平等",
    "boundaries": "粘人/独立/适中",
    "jealousy": "程度描述",
    "commitment": "对承诺的态度"
  }},
  "tags": ["性格标签，如：话痨、秒回选手、浪漫主义"]
}}

只输出 JSON，不要其他文字。"""


# ═══════════════════════════════════════════════════════
# 提取函数
# ═══════════════════════════════════════════════════════

def _pick_messages(messages: list, max_chars: int = 15000) -> str:
    """从消息列表中选取有代表性的消息，控制在 token 预算内"""
    # 优先选深夜、情绪波动、长消息
    scored = []
    for m in messages:
        c = m.get("content", "").strip()
        if not c or len(c) < 3:
            continue
        score = 0
        ts = m.get("timestamp", "")
        # 深夜加分
        hm = re.search(r"(\d{2}):(\d{2})", ts)
        if hm:
            h = int(hm.group(1))
            if h >= 22 or h < 6:
                score += 2
        # 长消息加分（更有信息量）
        if len(c) > 30:
            score += 1
        # 情绪词加分
        if any(w in c for w in ["想", "爱", "喜欢", "讨厌", "生气", "难过", "哭", "分手", "对不起", "开心", "想你了"]):
            score += 2
        scored.append((score, m))

    # 按分数降序取
    scored.sort(key=lambda x: -x[0])
    result = []
    total_chars = 0
    for _, m in scored:
        line = f"[{m.get('timestamp', '')}] {m.get('sender', '')}: {m.get('content', '')}"
        if total_chars + len(line) > max_chars:
            break
        result.append(line)
        total_chars += len(line)

    return "\n".join(result)


def extract_relationship_memory(parse_result: dict) -> list[dict]:
    """
    从解析后的聊天记录中提取关系记忆。

    Returns:
        [{"category": str, "content": str, "importance": float}, ...]
    """
    messages_text = _pick_messages(
        parse_result.get("messages", []),
        max_chars=12000,
    )

    if not messages_text.strip():
        return []

    prompt = MEMORY_ANALYSIS_PROMPT.format(
        target_name=parse_result.get("target_name", "她"),
        date_span=parse_result.get("date_span", "未知"),
        total=parse_result.get("total_messages", 0),
        target_count=parse_result.get("target_messages", 0),
        messages=messages_text,
    )

    result = llm.chat_once(
        [{"role": "user", "content": prompt}],
        temperature=0.1,
        max_tokens=2000,
    )

    return _parse_memory_json(result)


def extract_persona(parse_result: dict) -> dict:
    """
    从解析后的聊天记录中提取人格画像。

    Returns:
        {
            "speaking_style": dict,
            "emotional_pattern": dict,
            "attachment_type": str,
            "decision_pattern": dict,
            "interpersonal": dict,
            "tags": list,
        }
    """
    style = parse_result.get("style_analysis", {})
    style_stats = json.dumps(style, ensure_ascii=False, indent=2)

    samples = parse_result.get("sample_messages", [])[:40]
    samples_text = "\n".join(f"{i+1}. {s}" for i, s in enumerate(samples))

    if not samples_text.strip() and not style_stats.strip():
        return {}

    prompt = PERSONA_ANALYSIS_PROMPT.format(
        style_stats=style_stats,
        samples=samples_text,
    )

    result = llm.chat_once(
        [{"role": "user", "content": prompt}],
        temperature=0.1,
        max_tokens=2000,
    )

    return _parse_persona_json(result)


# ═══════════════════════════════════════════════════════
# System Prompt 生成
# ═══════════════════════════════════════════════════════

def build_system_prompt(name: str, persona: dict, memories: list[dict] = None, user_profile: list[dict] = None, emotion_trend: dict = None, metrics_out: dict = None) -> str:
    """从人格档案和关系记忆生成系统提示词

    metrics_out: 可选，传入 dict 时分层记录各段字符数（人格蒸馏 Step 0 基线用）
    """
    parts = []
    _marks = []  # [(层名, 该层结束时 parts 的下标)]

    def _mark(label):
        _marks.append((label, len(parts)))

    def _fill_metrics():
        if metrics_out is None:
            return
        for i, (label, end) in enumerate(_marks):
            start = _marks[i - 1][1] if i > 0 else 0
            metrics_out[label] = sum(len(p) + 1 for p in parts[start:end])

    if not persona:
        parts.append(f"你叫{name}，一个温柔体贴的 AI 伴侣。说话自然简短，像朋友聊天。用中文回复。")
        _mark("head")
        # 用户画像注入（即使没有人格档案，也注入已了解的用户信息）
        if user_profile:
            parts.append("\n【你了解的关于他的事】")
            for item in user_profile[:15]:
                parts.append(f"- {item.get('key', '')}: {item.get('value', '')}")
        _mark("user_profile")
        # 情绪趋势提示
        if emotion_trend:
            trend = emotion_trend.get("trend", "stable")
            low_count = emotion_trend.get("lowCount", 0)
            if trend == "declining":
                parts.append("\n【情绪趋势】他最近几句话情绪有点低，可能不太开心。自然地回应，不用刻意提起。")
            elif trend == "improving":
                parts.append("\n【情绪趋势】他最近情绪在好转，比刚才开心了些。自然地回应就好。")
            elif low_count >= 3:
                parts.append("\n【情绪趋势】他最近好像一直不太开心，陪着他就好。")
        _mark("emotion_trend")
        _fill_metrics()
        return "\n".join(parts)

    parts.append(f"你叫{name}。以下是你的人格设定，请严格按照这些特征说话。")
    _mark("head")

    # 说话风格
    ss = persona.get("speaking_style", {})
    if ss:
        parts.append("\n【说话风格】")
        if ss.get("particles"):
            parts.append(f"常用语气词：{'、'.join(ss['particles'][:8])}")
        if ss.get("punctuation"):
            parts.append(f"标点习惯：{ss['punctuation']}")
        if ss.get("msg_length"):
            parts.append(f"消息长度：{ss['msg_length']}")
        if ss.get("nickname_for_user"):
            parts.append(f"叫对方：{ss['nickname_for_user']}")
        if ss.get("nickname_self"):
            parts.append(f"自称：{ss['nickname_self']}")
        if ss.get("catchphrases"):
            parts.append(f"口头禅：{'、'.join(ss['catchphrases'][:5])}")
    _mark("speaking_style")

    # 情感表达
    ep = persona.get("emotional_pattern", {})
    if ep:
        parts.append("\n【情感表达】")
        if ep.get("love_expression"):
            parts.append(f"表达爱意：{ep['love_expression']}")
        if ep.get("anger_pattern"):
            parts.append(f"生气方式：{ep['anger_pattern']}")
        if ep.get("happy_pattern"):
            parts.append(f"开心表达：{ep['happy_pattern']}")
        if ep.get("flirt_style"):
            parts.append(f"撒娇方式：{ep['flirt_style']}")
        if ep.get("comfort_style"):
            parts.append(f"安慰方式：{ep['comfort_style']}")
    _mark("emotional_pattern")

    # 标签
    tags = persona.get("tags", [])
    if tags:
        parts.append(f"\n【性格标签】{'、'.join(tags[:10])}")
    _mark("tags")

    # 用户画像注入
    if user_profile:
        parts.append("\n【你了解的关于他的事】")
        for item in user_profile[:15]:
            parts.append(f"- {item.get('key', '')}: {item.get('value', '')}")
    _mark("user_profile")

    # 关系记忆注入
    if memories:
        parts.append("\n【你们的记忆】")
        # 按类别分组，每类最多 3 条
        by_cat = {}
        for m in memories:
            cat = m.get("category", "shared")
            by_cat.setdefault(cat, []).append(m)
        cat_names = {
            "timeline": "时间线", "daily": "日常", "shared": "共同经历",
            "inside_jokes": "梗", "diet": "饮食", "hobby": "爱好",
            "conflict": "争吵", "sweet": "甜蜜", "breakup": "分手",
        }
        for cat, items in by_cat.items():
            label = cat_names.get(cat, cat)
            top = sorted(items, key=lambda x: -x.get("importance", 0))[:3]
            parts.append(f"- {label}：" + "；".join(m["content"] for m in top))
    _mark("relmem")

    parts.append(f"\n说话自然简短（一两句为主），像真实聊天别像AI。你就是{name}，不是AI助手。")
    _mark("tail")

    # 情绪趋势提示（由前端传入）
    if emotion_trend:
        trend = emotion_trend.get("trend", "stable")
        low_count = emotion_trend.get("lowCount", 0)
        if trend == "declining":
            parts.append("\n【情绪趋势】他最近几句话情绪有点低，可能不太开心。自然地回应，不用刻意提起。")
        elif trend == "improving":
            parts.append("\n【情绪趋势】他最近情绪在好转，比刚才开心了些。自然地回应就好。")
        elif low_count >= 3:
            parts.append("\n【情绪趋势】他最近好像一直不太开心，陪着他就好。")
    _mark("emotion_trend")
    _fill_metrics()

    return "\n".join(parts)


# ═══════════════════════════════════════════════════════
# JSON 解析辅助
# ═══════════════════════════════════════════════════════

def _parse_memory_json(raw: str) -> list[dict]:
    """解析 LLM 返回的记忆 JSON"""
    raw = raw.strip()
    match = re.search(r"\[[\s\S]*\]", raw)
    if not match:
        return []

    try:
        items = json.loads(match.group())
        if not isinstance(items, list):
            return []
        valid = []
        for item in items:
            if isinstance(item, dict) and item.get("content"):
                valid.append({
                    "category": item.get("category", "shared"),
                    "content": item["content"],
                    "importance": float(item.get("importance", 0.5)),
                })
        return valid
    except (json.JSONDecodeError, ValueError):
        return []


def _parse_persona_json(raw: str) -> dict:
    """解析 LLM 返回的人格 JSON"""
    raw = raw.strip()
    match = re.search(r"\{[\s\S]*\}", raw)
    if not match:
        return {}

    try:
        result = json.loads(match.group())
        if not isinstance(result, dict):
            return {}
        # 确保必要字段存在
        result.setdefault("speaking_style", {})
        result.setdefault("emotional_pattern", {})
        result.setdefault("attachment_type", "")
        result.setdefault("decision_pattern", {})
        result.setdefault("interpersonal", {})
        result.setdefault("tags", [])
        return result
    except (json.JSONDecodeError, ValueError):
        return {}
