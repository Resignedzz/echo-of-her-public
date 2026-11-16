"""
用户偏好学习系统
从对话中学习用户偏好，自动调整她的回答风格和技能输出
"""
import json
import re
import time
from typing import Optional

from .db import profile_set, profile_get


# ─── 偏好维度定义 ─────────────────────────────────────

PREFERENCE_DIMENSIONS = {
    "detail_level": {
        "name": "详细程度",
        "icon": "📝",
        "left": "简洁",
        "right": "详尽",
        "default": 50,
        "description": "喜欢简洁的回答还是详细的解释",
    },
    "tone_style": {
        "name": "语气风格",
        "icon": "🎭",
        "left": "正式",
        "right": "活泼",
        "default": 50,
        "description": "喜欢严谨专业还是轻松可爱的语气",
    },
    "depth": {
        "name": "回答深度",
        "icon": "🔬",
        "left": "浅显",
        "right": "专业",
        "default": 50,
        "description": "喜欢通俗易懂还是深入专业的内容",
    },
    "interactivity": {
        "name": "互动方式",
        "icon": "💬",
        "left": "直接",
        "right": "引导",
        "default": 50,
        "description": "喜欢直接给答案还是一起讨论",
    },
    "emotional": {
        "name": "情感表达",
        "icon": "💝",
        "left": "克制",
        "right": "丰富",
        "default": 50,
        "description": "喜欢理性冷静还是温暖贴心的表达",
    },
}


# ─── 信号词库 ─────────────────────────────────────────
# 每个维度的信号词和对应的调整方向（正数→往右，负数→往左）

SIGNAL_WORDS = {
    "detail_level": {
        # 用户说太长了 → 要更简洁
        "太长了": -15,
        "太啰嗦了": -15,
        "说重点": -12,
        "简单说": -10,
        "简要": -8,
        "一句话": -10,
        "太长": -10,
        # 用户想要更详细
        "详细点": 12,
        "再详细": 10,
        "具体点": 10,
        "展开说说": 12,
        "多讲讲": 10,
        "深入点": 10,
        "解释一下": 5,
    },
    "tone_style": {
        # 用户偏好正式
        "正经点": -12,
        "认真点": -8,
        "专业点": -5,
        "别闹": -10,
        "严肃": -8,
        # 用户偏好活泼
        "好可爱": 10,
        "太可爱了": 12,
        "好有趣": 8,
        "哈哈": 3,
        "233": 3,
        "嘻嘻": 5,
        "哈哈哈哈": 5,
    },
    "depth": {
        # 用户偏好浅显
        "听不懂": -12,
        "太深了": -15,
        "太复杂了": -10,
        "能不能简单点": -10,
        "通俗点": -10,
        "说人话": -8,
        # 用户偏好专业
        "为什么": 5,
        "原理是什么": 10,
        "底层逻辑": 12,
        "深入分析": 10,
        "专业点": 8,
        "怎么做到的": 8,
        "技术细节": 10,
    },
    "interactivity": {
        # 用户喜欢直接
        "直接说": -10,
        "别绕弯子": -12,
        "答案是什么": -8,
        "直接给我": -10,
        "到底": -5,
        # 用户喜欢引导讨论
        "你觉得呢": 8,
        "你怎么看": 8,
        "讨论一下": 10,
        "聊聊": 5,
        "你认为": 5,
        "分析一下": 5,
    },
    "emotional": {
        # 用户偏好克制
        "别煽情": -10,
        "太肉麻了": -12,
        "理性点": -8,
        "冷静点": -8,
        "客观": -5,
        # 用户偏好丰富情感
        "你真好": 10,
        "好感动": 12,
        "好温暖": 10,
        "抱抱": 8,
        "爱你": 10,
        "么么哒": 8,
        "亲亲": 8,
    },
}


class PreferenceLearner:
    """用户偏好学习者
    
    从对话中分析用户偏好，渐变式调整，不会突变
    """
    
    PROFILE_KEY = "user_preferences"
    HISTORY_KEY = "user_pref_history"
    # 每次最大调整量（防止突变）
    MAX_ADJUSTMENT = 8.0
    # 衰减速度（不用就慢慢回归默认）
    DECAY_RATE = 0.02
    
    def __init__(self):
        self._preferences = self._load()
        self._history = self._load_history()
    
    def _load(self) -> dict:
        """加载偏好"""
        try:
            data = profile_get(self.PROFILE_KEY, None)
            if data:
                prefs = json.loads(data)
                # 确保所有维度都存在
                for dim, info in PREFERENCE_DIMENSIONS.items():
                    if dim not in prefs:
                        prefs[dim] = info["default"]
                return prefs
        except Exception:
            pass
        # 返回默认值
        return {dim: info["default"] for dim, info in PREFERENCE_DIMENSIONS.items()}
    
    def _save(self):
        """保存偏好"""
        profile_set(self.PROFILE_KEY, json.dumps(self._preferences, ensure_ascii=False))
    
    def _load_history(self) -> list:
        """加载偏好历史"""
        try:
            data = profile_get(self.HISTORY_KEY, None)
            if data:
                return json.loads(data)
        except Exception:
            pass
        return []
    
    def _save_history(self):
        """保存偏好历史（最多保留50条）"""
        if len(self._history) > 50:
            self._history = self._history[-50:]
        profile_set(self.HISTORY_KEY, json.dumps(self._history, ensure_ascii=False))
    
    def get_all(self) -> dict:
        """获取所有偏好"""
        return dict(self._preferences)
    
    def get(self, dimension: str) -> float:
        """获取单个维度的偏好值"""
        return self._preferences.get(dimension, PREFERENCE_DIMENSIONS.get(dimension, {}).get("default", 50))

    def apply_adjustment(self, dimension: str, delta: float, reason: str = "") -> dict | None:
        """直接调整某维度（学习系统蒸馏偏好落地用）。

        受 MAX_ADJUSTMENT 限制，返回 {"old","new","change"}；维度非法或变化过小返回 None。
        """
        if dimension not in PREFERENCE_DIMENSIONS:
            return None
        delta = max(-self.MAX_ADJUSTMENT, min(self.MAX_ADJUSTMENT, float(delta)))
        old = self._preferences[dimension]
        new_val = max(0, min(100, old + delta))
        change = new_val - old
        if abs(change) < 0.1:
            return None
        self._preferences[dimension] = new_val
        self._save()
        self._history.append({
            "time": time.time(),
            "message": reason[:50] or "学习系统蒸馏",
            "adjustments": {dimension: round(change, 1)},
        })
        self._save_history()
        return {"old": round(old, 1), "new": round(new_val, 1), "change": round(change, 1)}
    
    def adjust_from_message(self, user_message: str, assistant_message: str = "") -> dict:
        """从用户消息中分析并调整偏好
        
        Args:
            user_message: 用户说的话
            assistant_message: 她之前的回复（用于分析用户反馈）
        
        Returns:
            本次调整的详情
        """
        adjustments = {}
        total_adjusted = {}
        
        msg_lower = user_message.lower()
        
        for dim, signals in SIGNAL_WORDS.items():
            dim_adjustment = 0.0
            matched_words = []
            
            for word, weight in signals.items():
                if word.lower() in msg_lower:
                    dim_adjustment += weight
                    matched_words.append(word)
            
            if matched_words:
                # 限制单次最大调整量
                if dim_adjustment > self.MAX_ADJUSTMENT:
                    dim_adjustment = self.MAX_ADJUSTMENT
                elif dim_adjustment < -self.MAX_ADJUSTMENT:
                    dim_adjustment = -self.MAX_ADJUSTMENT
                
                # 应用调整
                old_value = self._preferences[dim]
                new_value = max(0, min(100, old_value + dim_adjustment))
                actual_change = new_value - old_value
                
                if abs(actual_change) > 0.1:
                    self._preferences[dim] = new_value
                    adjustments[dim] = {
                        "old": round(old_value, 1),
                        "new": round(new_value, 1),
                        "change": round(actual_change, 1),
                        "signals": matched_words,
                    }
                    total_adjusted[dim] = round(actual_change, 1)
        
        # 保存
        if adjustments:
            self._save()
            # 记录历史
            self._history.append({
                "time": time.time(),
                "message": user_message[:50],
                "adjustments": {k: v["change"] for k, v in adjustments.items()},
            })
            self._save_history()
        
        return adjustments
    
    def adjust_from_style_match(self, user_message: str):
        """从用户说话的风格推断偏好（更柔和的调整）
        
        比如用户用很多emoji，说明偏好活泼
        """
        adjustments = {}
        
        # emoji 数量 → 语气风格
        emoji_pattern = re.compile(
            r'[\U0001F600-\U0001F64F\U0001F300-\U0001F5FF'
            r'\U0001F680-\U0001F6FF\U0001F900-\U0001F9FF'
            r'\U0001FA70-\U0001FAFF\u2600-\u26FF\u2700-\u27BF]'
        )
        emojis = emoji_pattern.findall(user_message)
        emoji_count = len(emojis)
        
        if emoji_count >= 3:
            change = min(3.0, emoji_count * 1.0)
            old = self._preferences["tone_style"]
            new_val = max(0, min(100, old + change))
            if abs(new_val - old) > 0.1:
                self._preferences["tone_style"] = new_val
                adjustments["tone_style"] = {
                    "old": round(old, 1),
                    "new": round(new_val, 1),
                    "change": round(new_val - old, 1),
                    "reason": f"使用了{emoji_count}个emoji",
                }
        
        # 感叹号多 → 情感丰富
        exclamation_count = user_message.count("！") + user_message.count("!")
        if exclamation_count >= 2:
            change = min(2.0, exclamation_count * 0.5)
            old = self._preferences["emotional"]
            new_val = max(0, min(100, old + change))
            if abs(new_val - old) > 0.1:
                self._preferences["emotional"] = new_val
                adjustments["emotional"] = {
                    "old": round(old, 1),
                    "new": round(new_val, 1),
                    "change": round(new_val - old, 1),
                    "reason": f"使用了{exclamation_count}个感叹号",
                }
        
        # 问号多 → 深度/互动
        question_count = user_message.count("？") + user_message.count("?")
        if question_count >= 2:
            change = min(2.0, question_count * 0.5)
            old = self._preferences["depth"]
            new_val = max(0, min(100, old + change))
            if abs(new_val - old) > 0.1:
                self._preferences["depth"] = new_val
                adjustments["depth"] = {
                    "old": round(old, 1),
                    "new": round(new_val, 1),
                    "change": round(new_val - old, 1),
                    "reason": f"问了{question_count}个问题",
                }
        
        if adjustments:
            self._save()
        
        return adjustments
    
    def get_preference_prompt(self) -> str:
        """生成偏好描述文本，注入到 LLM prompt 中
        
        根据当前偏好值，生成自然语言描述
        """
        descriptions = []
        
        for dim, info in PREFERENCE_DIMENSIONS.items():
            value = self._preferences[dim]
            name = info["name"]
            
            if value < 30:
                # 明显偏左
                descriptions.append(f"- {name}：偏向{info['left']}风格，避免过于{info['right']}")
            elif value > 70:
                # 明显偏右
                descriptions.append(f"- {name}：偏向{info['right']}风格，可以更{info['right']}一些")
            # 中间值不需要特别说明
        
        if not descriptions:
            return "用户偏好较为均衡，保持自然的对话风格即可。"
        
        return "根据用户偏好调整你的回答风格：\n" + "\n".join(descriptions)
    
    def get_skill_prompt_injection(self) -> str:
        """给技能执行用的偏好注入文本"""
        injections = []
        
        for dim, info in PREFERENCE_DIMENSIONS.items():
            value = self._preferences[dim]
            
            if dim == "detail_level":
                if value > 70:
                    injections.append("输出内容要详尽全面，分点说明，给出足够的细节和例子")
                elif value < 30:
                    injections.append("输出要简洁精炼，直击重点，避免冗长的解释")
            
            elif dim == "tone_style":
                if value > 70:
                    injections.append("语气轻松活泼，可以适当使用emoji和口语化表达")
                elif value < 30:
                    injections.append("语气正式专业，保持严谨的表达风格")
            
            elif dim == "depth":
                if value > 70:
                    injections.append("内容要有深度，深入分析原理和底层逻辑")
                elif value < 30:
                    injections.append("内容要通俗易懂，避免过于专业的术语")
            
            elif dim == "emotional":
                if value > 70:
                    injections.append("表达要有温度，适当展现情感共鸣")
                elif value < 30:
                    injections.append("保持理性客观，避免过度情绪化的表达")
        
        if not injections:
            return ""
        
        return "\n".join(f"- {i}" for i in injections)
    
    def get_summary(self) -> dict:
        """获取偏好摘要（用于前端展示）"""
        result = {}
        for dim, info in PREFERENCE_DIMENSIONS.items():
            value = self._preferences[dim]
            # 判断偏向
            if value < 35:
                bias = info["left"]
                level = "明显"
            elif value < 45:
                bias = info["left"]
                level = "略微"
            elif value > 65:
                bias = info["right"]
                level = "明显"
            elif value > 55:
                bias = info["right"]
                level = "略微"
            else:
                bias = "均衡"
                level = ""
            
            result[dim] = {
                "value": round(value, 1),
                "name": info["name"],
                "icon": info["icon"],
                "left": info["left"],
                "right": info["right"],
                "bias": bias,
                "level": level,
                "description": info["description"],
            }
        
        return result
    
    def get_history(self, limit: int = 20) -> list:
        """获取偏好变化历史"""
        return self._history[-limit:]


# 全局单例
_preference_learner = None


def get_preference_learner() -> PreferenceLearner:
    global _preference_learner
    if _preference_learner is None:
        _preference_learner = PreferenceLearner()
    return _preference_learner
