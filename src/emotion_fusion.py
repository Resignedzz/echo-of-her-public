"""
Echo of Her — 多源情绪融合引擎（后端）

三路输入（camera / voice / text）→ 7 维情绪向量 → EMA 平滑 → style_adjustment。

与前端 web/emotion-state.js 的分工：
- 前端负责在浏览器内做实时融合，驱动 3D 表情 / 桌宠动作；
- 后端负责持久化的“对话情绪背景”：把三路 mood 汇总成 tone_hint，
  在 /api/chat 组装 system prompt 时注入，并供 /api/emotion/fused 轮询。

7 维：happy / affectionate / calm / thinking / sad / angry / disgust
"""
import threading
import time
from typing import Optional

DIMS = ("happy", "affectionate", "calm", "thinking", "sad", "angry", "disgust")

# 离散情绪标签 → 7 维之一；neutral / unknown 表示无有效信号
_LABEL_TO_DIM = {
    "happy": "happy", "joy": "happy", "开心": "happy", "高兴": "happy", "喜悦": "happy",
    "affectionate": "affectionate", "affection": "affectionate", "亲密": "affectionate",
    "embarrassed": "affectionate", "害羞": "affectionate",
    "calm": "calm", "平静": "calm", "放松": "calm",
    "thinking": "thinking", "专注": "thinking", "思考": "thinking", "surprised": "thinking", "惊讶": "thinking",
    "sad": "sad", "sadness": "sad", "悲伤": "sad", "难过": "sad", "疲惫": "sad",
    "fearful": "sad", "fear": "sad", "焦虑": "sad", "不安": "sad",
    "angry": "angry", "anger": "angry", "愤怒": "angry", "生气": "angry",
    "disgust": "disgust", "contempt": "disgust", "厌恶": "disgust",
    "neutral": None, "unknown": None, "": None,
}

# 来源基础权重（文档约定 camera 0.3 / voice 0.3 / text 0.4）
_SOURCE_BASE = {"camera": 0.3, "voice": 0.3, "text": 0.4}

# 效价映射：用于输出 -1~1 的 score
_VALENCE = {
    "happy": 0.90, "affectionate": 0.75, "calm": 0.15, "thinking": 0.0,
    "sad": -0.85, "angry": -0.90, "disgust": -0.75,
}

# 回复风格提示（注入 system prompt）
_TONE = {
    "happy": "对方心情不错，语气轻快一点，跟着一起开心就好，别急着分析原因。",
    "affectionate": "对方在表达亲近，自然地回应亲密感，可以稍微撒娇，但别过头。",
    "calm": "对方情绪平稳，保持温和自然的聊天气氛。",
    "thinking": "对方在想事情或在发问，回答清晰简短，别打断他的思路。",
    "sad": "对方情绪低落，安静陪伴，语气放轻，不说大道理。",
    "angry": "对方在气头上，先接住情绪，不争辩、不急着讲道理。",
    "disgust": "对方有些反感，保持平静，不评判也不追问。",
    "neutral": "",
}

_STYLE = {
    "happy": {"energy": 0.8, "warmth": 0.65},
    "affectionate": {"energy": 0.6, "warmth": 0.9},
    "calm": {"energy": 0.45, "warmth": 0.6},
    "thinking": {"energy": 0.5, "warmth": 0.5},
    "sad": {"energy": 0.3, "warmth": 0.8},
    "angry": {"energy": 0.35, "warmth": 0.45},
    "disgust": {"energy": 0.4, "warmth": 0.35},
    "neutral": {"energy": 0.5, "warmth": 0.5},
}

_EMA_ALPHA = 0.3
_EMA_ALPHA_STRONG = 0.5
_DOMINANT_MIN = 0.15

_lock = threading.Lock()
_latest = {
    "ok": True,
    "dominant": "neutral",
    "score": 0.0,
    "confidence": 0.0,
    "vector": {d: 0.0 for d in DIMS},
    "sources": {},
    "tone_hint": "",
    "style_adjustment": dict(_STYLE["neutral"]),
    "updated_at": 0.0,
}
_initialized = False


def _dim_of(mood) -> Optional[str]:
    if not mood:
        return None
    return _LABEL_TO_DIM.get(str(mood).strip().lower(), None)


def _target_vector(camera_mood=None, camera_confidence=None,
                   voice_mood=None, voice_confidence=None,
                   text_mood=None, text_confidence=None) -> dict:
    """把三路离散情绪转换成 L1 归一化的 7 维目标向量。"""
    inputs = (
        ("camera", camera_mood, camera_confidence),
        ("voice", voice_mood, voice_confidence),
        ("text", text_mood, text_confidence),
    )
    raw = {d: 0.0 for d in DIMS}
    used = {}
    for source, mood, confidence in inputs:
        dim = _dim_of(mood)
        if dim is None:
            continue
        conf = 0.7 if confidence is None else max(0.0, min(1.0, float(confidence)))
        if conf <= 0:
            continue
        # 可信度低于 0.5 时该路自动降权到 0.1
        weight = _SOURCE_BASE[source] if conf >= 0.5 else 0.1
        raw[dim] += weight
        used[source] = round(conf, 3)

    total = sum(raw.values())
    if total <= 0:
        return {d: 0.0 for d in DIMS}, used
    return {d: v / total for d, v in raw.items()}, used


def _smooth(target: dict) -> dict:
    global _initialized
    if not _initialized:
        _initialized = True
        return dict(target)

    peak = max(target.values()) if target else 0.0
    alpha = _EMA_ALPHA_STRONG if peak >= 0.8 else _EMA_ALPHA
    smoothed = {
        d: (1 - alpha) * _latest["vector"].get(d, 0.0) + alpha * target[d]
        for d in DIMS
    }
    total = sum(smoothed.values())
    if total > 0:
        smoothed = {d: v / total for d, v in smoothed.items()}
    return smoothed


def _build_result(vector: dict, sources: dict) -> dict:
    dominant = "neutral"
    peak = 0.0
    for d in DIMS:
        if vector[d] > peak:
            peak = vector[d]
            dominant = d
    if peak < _DOMINANT_MIN:
        dominant = "neutral"

    score = sum(vector[d] * _VALENCE[d] for d in DIMS)
    tone = _TONE.get(dominant, "")
    style = dict(_STYLE.get(dominant, _STYLE["neutral"]))
    style["tone_hint"] = tone

    return {
        "ok": True,
        "dominant": dominant,
        "score": round(score, 3),
        "confidence": round(peak, 3),
        "vector": {d: round(vector[d], 3) for d in DIMS},
        "sources": sources,
        "tone_hint": tone,
        "style_adjustment": style,
        "updated_at": time.time(),
    }


def fuse(camera_mood=None, camera_confidence=None,
         voice_mood=None, voice_confidence=None,
         text_mood=None, text_confidence=None) -> dict:
    """融合三路情绪并更新全局最新状态（线程安全）。"""
    global _latest
    target, sources = _target_vector(
        camera_mood, camera_confidence,
        voice_mood, voice_confidence,
        text_mood, text_confidence,
    )
    with _lock:
        vector = _smooth(target)
        _latest = _build_result(vector, sources)
        return _copy(_latest)


def get_fused() -> dict:
    with _lock:
        return _copy(_latest)


def get_tone_hint(max_age: float = 600.0) -> str:
    """取最近一次融合的 tone_hint；超过 max_age 秒视为过期。"""
    with _lock:
        if not _latest["updated_at"]:
            return ""
        if time.time() - _latest["updated_at"] > max_age:
            return ""
        return _latest["tone_hint"]


def reset():
    """清空融合状态（测试 / 重新开始会话时使用）。"""
    global _latest, _initialized
    with _lock:
        _initialized = False
        _latest = {
            "ok": True,
            "dominant": "neutral",
            "score": 0.0,
            "confidence": 0.0,
            "vector": {d: 0.0 for d in DIMS},
            "sources": {},
            "tone_hint": "",
            "style_adjustment": dict(_STYLE["neutral"]),
            "updated_at": 0.0,
        }


def _copy(result: dict) -> dict:
    out = dict(result)
    out["vector"] = dict(result["vector"])
    out["sources"] = dict(result["sources"])
    out["style_adjustment"] = dict(result["style_adjustment"])
    return out
