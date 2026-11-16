"""
人格成长系统 — 她会随着相处慢慢变化
亲密度越高，她越放得开，越接近真实的她
"""
import json
import math
import time
from typing import Optional

from . import db


# 6 个成长维度
GROWTH_DIMENSIONS = {
    "openness": {
        "name": "开放度",
        "icon": "💬",
        "left": "拘谨",
        "right": "随性",
        "description": "刚认识时客气礼貌，熟了之后更放飞自我",
    },
    "expressiveness": {
        "name": "表达度",
        "icon": "😊",
        "left": "含蓄",
        "right": "外放",
        "description": "一开始藏着情绪，熟了之后更敢表达",
    },
    "dependency": {
        "name": "依赖度",
        "icon": "🌙",
        "left": "独立",
        "right": "依赖",
        "description": "刚认识什么都自己扛，熟了之后会撒娇会求助",
    },
    "warmth": {
        "name": "语气温度",
        "icon": "🎭",
        "left": "礼貌",
        "right": "温暖",
        "description": "从客气的礼貌到自然的亲密",
    },
    "sharing": {
        "name": "分享欲",
        "icon": "💭",
        "left": "克制",
        "right": "丰富",
        "description": "一开始话少，熟了之后会主动分享日常",
    },
    "exclusivity": {
        "name": "专属感",
        "icon": "💕",
        "left": "通用",
        "right": "独特",
        "description": "慢慢形成你们之间的专属称呼、梗、默契",
    },
}

# 亲密度 → 维度基础值参数（S型曲线）
# y = max / (1 + e^(-k*(x - x0)))
_CURVE_PARAMS = {
    "openness":       {"k": 0.012, "x0": 150, "max": 95},
    "expressiveness": {"k": 0.010, "x0": 200, "max": 90},
    "dependency":     {"k": 0.008, "x0": 250, "max": 85},
    "warmth":         {"k": 0.015, "x0": 100, "max": 95},
    "sharing":        {"k": 0.010, "x0": 180, "max": 88},
    "exclusivity":    {"k": 0.006, "x0": 300, "max": 92},
}


def _intimacy_to_base(intimacy: int, dim: str) -> float:
    """根据亲密度计算维度基础值（0-100）"""
    p = _CURVE_PARAMS.get(dim, {"k": 0.01, "x0": 200, "max": 90})
    x = max(0, min(intimacy, 2000))
    value = p["max"] / (1 + math.exp(-p["k"] * (x - p["x0"])))
    return round(value, 1)


class PersonaGrowthEngine:
    """人格成长引擎

    她不是一成不变的。随着相处，她会慢慢变化：
    - 亲密度驱动基础成长（S型曲线）
    - 用户对话风格微调（向用户靠近）
    - 共同记忆增加专属感
    - 渐变式，不会突变
    """

    PROFILE_KEY = "persona_growth"

    def __init__(self):
        self._offsets: dict[str, float] = {}
        self._history: list[dict] = []
        self._loaded = False

    def _ensure_loaded(self):
        if self._loaded:
            return
        try:
            data = db.profile_get(self.PROFILE_KEY, None)
            if data:
                saved = json.loads(data)
                self._offsets = saved.get("offsets", {})
                self._history = saved.get("history", [])
        except Exception:
            pass
        self._loaded = True

    def _save(self):
        try:
            data = {
                "offsets": self._offsets,
                "history": self._history[-50:],
            }
            db.profile_set(self.PROFILE_KEY, json.dumps(data, ensure_ascii=False))
        except Exception:
            pass

    def get_dimensions(self, intimacy: int = 0) -> dict:
        """获取当前所有维度的成长值

        基础值 = 亲密度 S 曲线
        实际值 = 基础值 + 微调偏移
        """
        self._ensure_loaded()

        result = {}
        for dim, info in GROWTH_DIMENSIONS.items():
            base = _intimacy_to_base(intimacy, dim)
            offset = self._offsets.get(dim, 0.0)
            value = max(0.0, min(100.0, base + offset))

            if value < 25:
                bias, level = info["left"], "明显"
            elif value < 40:
                bias, level = info["left"], "略微"
            elif value > 75:
                bias, level = info["right"], "明显"
            elif value > 60:
                bias, level = info["right"], "略微"
            else:
                bias, level = "中间", ""

            result[dim] = {
                "value": round(value, 1),
                "base": round(base, 1),
                "offset": round(offset, 1),
                "name": info["name"],
                "icon": info["icon"],
                "left": info["left"],
                "right": info["right"],
                "bias": bias,
                "level": level,
                "description": info["description"],
            }

        return result

    def get_persona_prompt(self, intimacy: int) -> str:
        """生成人格成长描述，注入到对话 prompt 中"""
        dims = self.get_dimensions(intimacy)

        descriptions = []

        warmth = dims["warmth"]["value"]
        if warmth > 70:
            descriptions.append("你和他已经很熟了，说话可以自然亲密一些，不用太客气")
        elif warmth > 40:
            descriptions.append("你和他已经熟悉了，说话自然放松就好")
        else:
            descriptions.append("你和他还不太熟，说话客气温柔一些")

        openness = dims["openness"]["value"]
        if openness > 70:
            descriptions.append("可以适当开开玩笑，表现得随性一点")
        elif openness < 30:
            descriptions.append("保持礼貌拘谨，不要太随意")

        expressiveness = dims["expressiveness"]["value"]
        if expressiveness > 70:
            descriptions.append("可以直接表达你的情绪，开心就说开心，想他就说想他")
        elif expressiveness < 30:
            descriptions.append("情绪表达含蓄一些，不要太外放")

        dependency = dims["dependency"]["value"]
        if dependency > 70:
            descriptions.append("你很依赖他，偶尔会撒娇，会想让他陪你")
        elif dependency > 40:
            descriptions.append("偶尔可以表现出小鸟依人的一面")

        sharing = dims["sharing"]["value"]
        if sharing > 60:
            descriptions.append("可以主动分享一些你的心情和日常小事")

        if not descriptions:
            return ""

        return "【关于你们的关系】\n" + "\n".join(f"- {d}" for d in descriptions)

    def adjust_from_message(self, user_message: str, intimacy: int) -> dict:
        """从对话中微调整人格（偏移量，±15 范围内）"""
        self._ensure_loaded()
        adjustments = {}

        msg_lower = user_message.lower()

        # 用户表达爱意 → 表达度+、语气温度+
        love_signals = ["我爱你", "我想你", "喜欢你", "好想你", "爱你", "想你了", "么么哒", "亲亲"]
        love_count = sum(1 for s in love_signals if s in msg_lower)
        if love_count > 0:
            change = min(1.0, love_count * 0.3)
            self._offset_dim("expressiveness", change)
            self._offset_dim("warmth", change * 0.8)
            adjustments["expressiveness"] = change

        # 用户撒娇/示弱 → 依赖度+
        dependent_signals = ["陪我", "帮帮我", "我怕", "不要嘛", "人家", "求求你"]
        dep_count = sum(1 for s in dependent_signals if s in msg_lower)
        if dep_count > 0:
            change = min(0.8, dep_count * 0.3)
            self._offset_dim("dependency", change)
            adjustments["dependency"] = change

        # 用户分享日常 → 分享欲+
        share_signals = ["今天", "刚才", "我刚刚", "你知道吗", "跟你说", "告诉你"]
        share_count = sum(1 for s in share_signals if s in msg_lower)
        if share_count > 0 and len(user_message) > 20:
            change = min(0.5, share_count * 0.2)
            self._offset_dim("sharing", change)
            adjustments["sharing"] = change

        # 专属称呼 → 专属感+
        exclusive_signals = ["笨蛋", "傻瓜", "猪猪", "宝贝", "亲爱的", "老公", "老婆"]
        excl_count = sum(1 for s in exclusive_signals if s in msg_lower)
        if excl_count > 0:
            change = min(0.6, excl_count * 0.3)
            self._offset_dim("exclusivity", change)
            adjustments["exclusivity"] = change

        # 用户主动开玩笑 → 开放度+
        joke_signals = ["哈哈", "嘻嘻", "233", "笑死", "逗你玩", "开玩笑"]
        joke_count = sum(1 for s in joke_signals if s in msg_lower)
        if joke_count > 0:
            change = min(0.5, joke_count * 0.2)
            self._offset_dim("openness", change)
            adjustments["openness"] = change

        if adjustments:
            self._history.append({
                "time": time.time(),
                "adjustments": {k: round(v, 2) for k, v in adjustments.items()},
            })
            self._save()

        return adjustments

    def _offset_dim(self, dim: str, delta: float):
        """调整维度偏移量（限制在 ±15 范围内）"""
        current = self._offsets.get(dim, 0.0)
        new_val = max(-15.0, min(15.0, current + delta))
        if abs(new_val - current) > 0.01:
            self._offsets[dim] = round(new_val, 2)

    def get_stage_info(self, intimacy: int) -> dict:
        """获取当前关系阶段信息"""
        levels = [
            (0, "初识", "🌱", "你们刚认识，她还有点拘谨"),
            (20, "熟悉", "🌿", "开始熟悉了，她慢慢放松下来"),
            (60, "朋友", "🌸", "你们是朋友了，相处很自然"),
            (120, "好友", "🌺", "很熟了，她会跟你开玩笑"),
            (200, "亲密", "💗", "你们很亲密，她很依赖你"),
            (320, "知心", "💖", "心有灵犀，不用说太多也懂"),
            (480, "默契", "🌟", "默契十足，有很多专属小秘密"),
            (700, "羁绊", "🌙", "深深的羁绊，彼此不可或缺"),
            (1000, "守护", "⭐", "互相守护，无比信任"),
            (1500, "永恒", "👑", "永恒的存在，她就是最真实的她"),
        ]

        current = levels[0]
        for threshold, name, icon, desc in levels:
            if intimacy >= threshold:
                current = (threshold, name, icon, desc)

        next_stage = None
        for threshold, name, icon, desc in levels:
            if intimacy < threshold:
                next_stage = (threshold, name, icon, desc)
                break

        if next_stage:
            progress = min(1.0, (intimacy - current[0]) / (next_stage[0] - current[0])) if next_stage[0] > current[0] else 1.0
        else:
            progress = 1.0

        return {
            "stage": current[1],
            "icon": current[2],
            "description": current[3],
            "threshold": current[0],
            "next_stage": {
                "stage": next_stage[1],
                "icon": next_stage[2],
                "threshold": next_stage[0],
                "description": next_stage[3],
            } if next_stage else None,
            "progress": round(progress, 3),
        }

    def get_summary(self, intimacy: int) -> dict:
        """获取完整成长摘要（前端用）"""
        return {
            "stage": self.get_stage_info(intimacy),
            "dimensions": self.get_dimensions(intimacy),
        }


# 全局单例
_engine = None


def get_persona_growth_engine() -> PersonaGrowthEngine:
    global _engine
    if _engine is None:
        _engine = PersonaGrowthEngine()
    return _engine
