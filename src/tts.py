"""
Echo of Her — Edge TTS 语音合成
"""
import asyncio
import base64
import re
import logging
import os
import socket
import time


import edge_tts

from . import local_tts
from .config import VOICES, DEFAULT_VOICE

log = logging.getLogger(__name__)

#  ─── 情感映射（plain text mode：通过 rate/pitch/volume 模拟语气） ──
#  edge-tts 不支持 SSML 的 express-as 情感风格，只能调这三项。
#  幅度刻意收敛在 ±9% / ±3Hz 内：再大就会明显"电子味"，比平淡更像机器。
EMOTION_PARAMS = {
    "neutral":      ("+0%",  "+0Hz",  "+0%"),
    "happy":        ("+6%",  "+2Hz",  "+5%"),
    "cheerful":     ("+6%",  "+2Hz",  "+5%"),
    "affectionate": ("-4%",  "+1Hz",  "+2%"),
    "calm":         ("-6%",  "-1Hz",  "-6%"),
    "serious":      ("-3%",  "-1Hz",  "+0%"),
    "thinking":     ("-4%",  "+1Hz",  "-2%"),
    "sad":          ("-8%",  "-2Hz",  "-8%"),
    "depressed":    ("-8%",  "-3Hz",  "-8%"),
    "embarrassed":  ("-3%",  "+2Hz",  "-2%"),
    "fearful":      ("-2%",  "+2Hz",  "-5%"),
    "angry":        ("+9%",  "+2Hz",  "+7%"),
}

#  舞台提示 / 动作描写：LLM 常写"（歪头）""*微笑*"，这些不该被念出来
_STAGE_PATTERNS = (
    re.compile(r"（[^（）\n]{1,80}）"),
    re.compile(r"\([^()\n]{1,80}\)"),
    re.compile(r"【[^【】\n]{1,80}】"),
    re.compile(r"〔[^〔〕\n]{1,80}〕"),
    re.compile(r"\[[^\[\]\n]{1,80}\]"),
    re.compile(r"\*[^*\n]{1,60}\*"),
)

_TERMINAL_PUNCT = "。！？!?…～"
_CLOSING_QUOTES = "”’」』）)"


def _strip_stage_directions(text: str) -> str:
    """删掉括号/星号包裹的舞台提示，避免"（歪头）"被朗读。"""
    prev = None
    while prev != text:
        prev = text
        for pat in _STAGE_PATTERNS:
            text = pat.sub("", text)
    return text


def _sanitize_tts_text(text: str) -> str:
    """只保留文字、数字、标点与空白，丢emoji/符号（不插空格，保持中文连贯）。"""
    import unicodedata
    result = []
    for ch in text:
        if ch in "～":
            # U+FF5E 属于 Sm，会被下面的分类过滤掉，但它是语气延长符，保留
            result.append(ch)
            continue
        cat = unicodedata.category(ch)
        if cat.startswith(('L', 'Nd', 'Po', 'Ps', 'Pe', 'Pi', 'Pf', 'Pd', 'Pc')):
            result.append(ch)
        elif cat == 'Zs' and ch != '\u00a0':
            result.append(' ')
        elif cat in ('Mn', 'Mc'):
            result.append(ch)
    return ''.join(result)


def _strip_markdown(text: str) -> str:
    """去掉 Markdown 标记，但保留被它包住的正文（**我喜欢你** → 我喜欢你）。"""
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"__(.+?)__", r"\1", text)
    text = re.sub(r"`+([^`]*)`+", r"\1", text)
    text = re.sub(r"(?m)^#{1,6}\s*", "", text)
    return text


def _collapse_qm(m) -> str:
    return "？" if "？" in m.group(0) else "！"


def _normalize_punct(text: str) -> str:
    """半角转全角、合并重复标点——edge-tts 对规整的中文标点停顿更自然。"""
    text = text.replace(",", "，").replace(";", "；").replace(":", "：")
    text = text.replace("!", "！").replace("?", "？")
    text = re.sub(r"[.．]{2,}|。{2,}", "…", text)
    text = re.sub(r"[~〜]", "～", text)
    text = re.sub(r"[！？]{2,}", _collapse_qm, text)
    text = re.sub(r"[，、；：]{2,}", lambda m: m.group(0)[0], text)
    text = re.sub(r"…{2,}", "……", text)
    # 汉字之间的空格会让 TTS 断字
    text = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    return text.strip()


def _finish_sentence(text: str) -> str:
    """去掉句首悬空的标点，并保证句尾有终止标点（否则语调会平掉）。

    句尾若是逗号（首句被切开的半句）就保留，让停顿听起来是"话没说完"。
    """
    text = text.strip().lstrip("，、；：,;: ")
    if not text:
        return ""
    if text[-1] in _TERMINAL_PUNCT or text[-1] in "，、；：":
        return text
    if text[-1] in _CLOSING_QUOTES:
        return text[:-1] + "。" + text[-1]
    return text + "。"


def clean_for_tts(text: str) -> str:
    """TTS 前的统一清洗：去 HTML/Markdown/舞台提示/emoji，规整标点，补齐句尾。"""
    text = re.sub(r"<[^>]{1,80}>", "", text or "")
    text = re.sub(r"[~〜]", "～", text)
    text = _strip_markdown(text)
    text = _strip_stage_directions(text)
    text = _sanitize_tts_text(text)
    text = _normalize_punct(text)
    return _finish_sentence(text)


_EDGE_HOST = "speech.platform.bing.com"
_EDGE_PORT = 443
_ONLINE_TTL = 60.0
_online_cache = {"ts": 0.0, "ok": True}


def _engine() -> str:
    """TTS 引擎：auto（默认，edge→local）/ edge / local。"""
    return os.environ.get("ECHO_TTS_ENGINE", "auto").strip().lower()


def _online_ok(timeout: float = 1.2) -> bool:
    """快速探测 edge-tts 端点是否可达，避免断网时每条都等 15s 超时。"""
    now = time.time()
    if now - _online_cache["ts"] < _ONLINE_TTL:
        return _online_cache["ok"]
    try:
        socket.create_connection((_EDGE_HOST, _EDGE_PORT), timeout=timeout).close()
        ok = True
    except OSError:
        ok = False
    _online_cache.update(ts=now, ok=ok)
    return ok


async def _edge_synth(clean: str, voice: str, mood: str) -> bytes:
    """edge-tts 在线合成，返回 mp3 字节。"""
    rate, pitch, volume = EMOTION_PARAMS.get(mood, EMOTION_PARAMS["neutral"])
    log.info(f"TTS synth: [{clean[:120]}] voice={voice} mood={mood} rate={rate} pitch={pitch}")
    communicate = edge_tts.Communicate(clean, voice, rate=rate, volume=volume, pitch=pitch)
    buf = bytearray()
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            buf.extend(chunk["data"])
    if not buf:
        raise ValueError(f"No audio received for: {clean[:50]}")
    return bytes(buf)


async def synthesize_with_format(
    text: str, voice: str, mood: str = "neutral"
) -> tuple[bytes, str]:
    """合成语音，返回 (音频字节, MIME)。在线用 edge-tts(mp3)，离线回退本地 SAPI(wav)。"""
    clean = clean_for_tts(text)
    if not clean:
        raise ValueError("empty text after cleaning")

    engine = _engine()
    online = False
    if engine != "local":
        online = True if engine == "edge" else await asyncio.to_thread(_online_ok)

    if online:
        try:
            return await _edge_synth(clean, voice, mood), "audio/mpeg"
        except Exception as e:
            log.warning(f"edge-tts 失败，尝试本地语音: {e}")
            if engine == "edge":
                raise

    if engine != "edge":
        wav = await local_tts.synthesize_wav(clean, mood=mood)
        if wav:
            return wav, "audio/wav"

    raise RuntimeError("TTS 不可用：在线合成失败且本地语音不可用")


async def synthesize(text: str, voice: str, mood: str = "neutral") -> bytes:
    """兼容旧调用：只返回音频字节。"""
    audio, _mime = await synthesize_with_format(text, voice, mood=mood)
    return audio


_BREAK_RE = re.compile(r"(?<=[。！？!?…\n])")


def split_sentences(text: str) -> list:
    """只在句末标点切句。

    不在逗号处切分——每段都会被独立合成，句中的升降调会在逗号处被重置，
    连起来听就是一顿一顿的。唯一例外是首句过长时切一刀，保证首包速度。
    """
    text = (text or "").strip()
    if not text:
        return []
    raw = [p.strip() for p in _BREAK_RE.split(text) if p.strip()]

    if raw and len(raw[0]) > 28:
        m = re.search(r"[，,、；;]", raw[0][:30])
        if m and m.start() >= 6:
            raw = [raw[0][: m.end()].strip(), raw[0][m.end():].strip()] + raw[1:]

    # 合并过短碎片，避免语音被切成"字"级片段
    merged = []
    for p in raw:
        if not p:
            continue
        if merged and len(merged[-1]) < 5 and not merged[-1].endswith(tuple("。！？…")):
            merged[-1] += p
        else:
            merged.append(p)
    return merged


async def _synth_with_retry(sent: str, voice: str, mood: str, tries: int = 2) -> bytes:
    """edge-tts 偶发 WSS 抖动会直接超时/断流，丢一句就少听半句话，重试一次。"""
    last = None
    for n in range(tries):
        try:
            return await asyncio.wait_for(synthesize(sent, voice, mood=mood), timeout=15.0)
        except Exception as e:
            last = e
            if n + 1 < tries:
                await asyncio.sleep(0.25)
    raise last


_HAS_SPEECH = re.compile(r"[0-9A-Za-z\u4e00-\u9fff\u3040-\u30ff]")


async def tts_stream_sentences(text: str, voice: str, mood: str = "neutral"):
    """异步生成器：逐句合成，yield base64 音频块 + 元数据（含 format）。"""
    # 只剩标点/省略号的碎片也送合成，edge-tts 会返回空音频并报错，直接丢掉
    sentences = [s for s in split_sentences(text) if _HAS_SPEECH.search(clean_for_tts(s))]
    if not sentences:
        yield {"index": 0, "total": 1, "sentence": "", "error": "empty text after cleaning", "done": True}
        return

    engine = _engine()
    online = False
    if engine != "local":
        online = True if engine == "edge" else await asyncio.to_thread(_online_ok)

    for i, sent in enumerate(sentences):
        audio = None
        fmt = "audio/mpeg"
        if online:
            try:
                audio = await _synth_with_retry(sent, voice, mood)
            except Exception as e:
                log.warning(f"edge-tts 第 {i} 句失败: {e}")
                if engine == "edge":
                    audio = None
        if audio is None and engine != "edge":
            wav = await local_tts.synthesize_wav(clean_for_tts(sent), mood=mood)
            if wav:
                audio, fmt = wav, "audio/wav"

        if audio is None:
            yield {
                "index": i,
                "total": len(sentences),
                "sentence": clean_for_tts(sent),
                "error": "tts failed",
                "done": i == len(sentences) - 1,
            }
            continue

        yield {
            "index": i,
            "total": len(sentences),
            "sentence": clean_for_tts(sent),
            "audio": base64.b64encode(audio).decode("ascii"),
            "format": fmt,
            "done": i == len(sentences) - 1,
        }


def resolve_voice(voice_name: str) -> str:
    """将简称（如 xiaoxiao）解析为完整 voice name。

    未知简称（如已下线或本地缓存里的旧值）回退默认音色，
    避免把无效名称直接传给 edge-tts 导致合成失败。
    """
    if not voice_name:
        return DEFAULT_VOICE
    if voice_name in VOICES:
        return VOICES[voice_name]
    # 直接传入完整 voice name 时原样使用
    if voice_name.endswith("Neural"):
        return voice_name
    return DEFAULT_VOICE
