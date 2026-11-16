"""
Echo of Her — Whisper STT (pre-download via snapshot_download, local load)
Key fix: snapshot_download first, then WhisperModel from local path.
This avoids the tqdm thread_pool crash inside WhisperModel.__init__.
"""
import asyncio
import io
import json
import logging
import os
import time
import wave
from pathlib import Path

import aiohttp
import numpy as np

# faster_whisper/ctranslate2 导入极重(冷盘可达数分钟), 必须懒加载:
# 顶层 import 会拖慢整个服务器启动, 导致 Electron 端口探测超时报"启动失败"
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

log = logging.getLogger(__name__)

_model = None
_model_lock = asyncio.Lock()
_loading = False  # 供 /ws/stt 提示"模型加载中"
# 最近一次识别诊断信息（识别为空时回给前端，便于判断是"太轻"还是"底噪"）
_last_debug: dict = {}


def last_debug() -> dict:
    return dict(_last_debug)

# 准确率优先用 small：实测（2 条中文语音 × 干净/加噪/低音量）平均字错率
# small+beam1 = 0.075，base+beam1 = 0.208（base 会把"延迟"听成"颜值"、"端侧"听成"端策"）；
# small 单句推理约 3.1s，base 约 1.0s。要换回快档用 STT_MODEL=base 覆盖
MODEL_SIZE = os.getenv("STT_MODEL", "small")
FALLBACK_SIZE = "base"
# 热词注入：让角色名、领域词更容易被正确识别（逗号分隔，可用 STT_HOTWORDS 覆盖）
HOTWORDS = os.getenv("STT_HOTWORDS", "Echo，小忆，情绪识别，端侧推理，虚拟伴侣")
# 热词热更新：设置页保存到这里，下次识别立即生效（不用重启）
HOTWORDS_FILE = Path(__file__).resolve().parent.parent / "data" / "stt_hotwords.json"

TARGET_SR = 16000  # faster-whisper 只接受 16kHz

# ── 云端识别（OpenAI 兼容的 multipart 转写接口，默认硅基流动 SenseVoice）──
# STT_PROVIDER: auto(有 Key 就走云端) / cloud / local
CLOUD_URL = os.getenv("STT_API_URL", "https://api.siliconflow.cn/v1/audio/transcriptions")
CLOUD_MODEL = os.getenv("STT_API_MODEL", "FunAudioLLM/SenseVoiceSmall")
CLOUD_TIMEOUT = float(os.getenv("STT_API_TIMEOUT", "12"))


def _cloud_key() -> str:
    return (os.getenv("STT_API_KEY") or os.getenv("SILICONFLOW_API_KEY") or "").strip()


def cloud_enabled() -> bool:
    provider = os.getenv("STT_PROVIDER", "auto").strip().lower()
    if provider == "local":
        return False
    if provider == "cloud":
        return True
    return bool(_cloud_key())


# 专有名词别名纠错：云端接口不支持提示词，靠常见误识别名映射兜住
ALIAS_DEFAULT = {
    "小易": "小忆", "小艺": "小忆", "小伊": "小忆", "晓忆": "小忆", "小忆": "小忆",
    "艾可": "Echo", "爱可": "Echo", "艾科": "Echo", "echo": "Echo", "Echo": "Echo",
}
ALIAS_FILE = Path(__file__).resolve().parent.parent / "data" / "stt_alias.json"


def _apply_aliases(text: str) -> str:
    """把热词常见误识替换回正确写法（大小写敏感的原样保留）。"""
    if not text:
        return text
    table = dict(ALIAS_DEFAULT)
    try:
        if ALIAS_FILE.exists():
            raw = json.loads(ALIAS_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                table.update({str(k): str(v) for k, v in raw.items()})
    except Exception as e:
        log.warning(f"[STT] 别名表读取失败: {e}")
    for wrong, right in table.items():
        if wrong != right and wrong in text:
            text = text.replace(wrong, right)
    return text

# 提示词前缀：让模型按"普通话口语"解码，中文简体和标点更稳定
PROMPT_HINT = "以下是一段普通话口语对话。"


def _build_prompt() -> str:
    """把热词拼成自然句当 initial_prompt。

    实测（small 模型）直接塞"词1，词2"平均字错率 0.151，加前缀并补句号后降到 0.075。
    """
    words = load_hotwords().strip().rstrip("，,。. ")
    if not words:
        return PROMPT_HINT
    return PROMPT_HINT + words + "。"


def load_hotwords() -> str:
    """读取当前热词：文件优先（支持清空），否则回退到环境变量默认值。"""
    try:
        if HOTWORDS_FILE.exists():
            raw = json.loads(HOTWORDS_FILE.read_text(encoding="utf-8"))
            return str(raw.get("hotwords") or "").strip()
    except Exception as e:
        log.warning(f"[STT] 热词文件读取失败，使用默认值: {e}")
    return HOTWORDS


def save_hotwords(text: str) -> str:
    """保存热词；中英文逗号/换行统一成中文逗号，去掉重复项。"""
    parts = []
    for p in str(text or "").replace("\n", ",").replace("，", ",").split(","):
        p = p.strip()
        if p and p not in parts:
            parts.append(p)
    value = "，".join(parts)
    HOTWORDS_FILE.parent.mkdir(parents=True, exist_ok=True)
    HOTWORDS_FILE.write_text(
        json.dumps({"hotwords": value}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    log.info(f"[STT] 热词已更新 ({len(parts)} 个): {value}")
    return value


def _resample_to_16k(audio: np.ndarray, sample_rate: int) -> np.ndarray:
    """麦克风常见 44.1k/48k，必须重采样后再喂给 whisper。

    faster-whisper 收到 numpy 数组时不会看采样率，会直接当成 16k：
    48k 音频会被当成慢了 3 倍的语音，既拖慢又掉准确率。
    降采样前先过一遍低通 FIR，避免直接抽点的混叠（会把字糊成谐音）。
    """
    if sample_rate == TARGET_SR or audio.size == 0:
        return audio
    ratio = TARGET_SR / float(sample_rate)
    if ratio < 1.0:
        fc = 0.45 * ratio  # 归一化截止频率（相对原采样率），约 0.45×16k
        n = 101
        k = np.arange(n) - (n - 1) / 2.0
        h = 2.0 * fc * np.sinc(2.0 * fc * k) * np.hamming(n)
        h /= h.sum()
        audio = np.convolve(audio, h, mode="same")
    m = int(round(audio.size * ratio))
    if m < 2:
        return audio
    x_new = np.linspace(0.0, audio.size - 1.0, m)
    return np.interp(x_new, np.arange(audio.size), audio).astype(np.float32)


def _load_model_sync(model_size: str):
    """下载并加载模型（阻塞，放在线程里执行）。"""
    from huggingface_hub import snapshot_download
    from faster_whisper import WhisperModel

    repo = f"Systran/faster-whisper-{model_size}"
    print(f"[STT] Downloading whisper '{model_size}' from hf-mirror...", flush=True)
    local = snapshot_download(repo)
    print(f"[STT] Loading '{model_size}' from cache: {local}", flush=True)
    return WhisperModel(local, device="cpu", compute_type="int8", num_workers=1)


async def get_model():
    global _model, _loading
    if _model is not None:
        return _model

    async with _model_lock:
        if _model is not None:
            return _model

        _loading = True
        loop = asyncio.get_event_loop()
        _t0 = time.time()
        try:
            try:
                _model = await loop.run_in_executor(None, _load_model_sync, MODEL_SIZE)
            except Exception as e:
                # 首次下载失败（网络/镜像不可用）时降级到 base，保证语音链路不整体挂掉
                if MODEL_SIZE == FALLBACK_SIZE:
                    raise
                print(f"[STT] ⚠ '{MODEL_SIZE}' 不可用({e})，降级到 '{FALLBACK_SIZE}'", flush=True)
                _model = await loop.run_in_executor(None, _load_model_sync, FALLBACK_SIZE)
            print(f"[STT] Model ready! ({time.time() - _t0:.1f}s)", flush=True)
        finally:
            _loading = False
        return _model


def _transcribe(audio: np.ndarray, language: str = "zh", vad: bool = True) -> str:
    segments, _info = _model.transcribe(
        audio,
        language=language,
        beam_size=1,  # 实测 beam=5 对中文短句没有收益（字错率相同）只多耗时，保持贪心解码
        initial_prompt=_build_prompt(),
        condition_on_previous_text=False,  # 单段短音频：避免上一句串写引发幻觉
        vad_filter=vad,
        vad_parameters={"threshold": 0.5, "min_speech_duration_ms": 250, "min_silence_duration_ms": 500},
        without_timestamps=True,
        temperature=0.0,
    )
    return "".join(seg.text.strip() for seg in segments)


def _looks_repetitive(text: str) -> bool:
    """识别结果是否是"同一字重复"的幻觉（底噪被强转写时的典型形态）。"""
    core = "".join(ch for ch in text if ch.isalnum())
    if len(core) < 8:
        return False
    return max(core.count(ch) for ch in set(core)) / len(core) >= 0.6


def _transcribe_once(audio: np.ndarray, language: str = "zh") -> str:
    """VAD 过滤后为空时，关掉 VAD 再试一次。

    silero VAD 对轻声/低增益麦克风偏保守，会把真实说话整段判成静音返回空串；
    此时若音频能量够（不是底噪）就无 VAD 重识别一次，再用重复字检测挡掉幻觉。
    """
    text = _transcribe(audio, language, vad=True)
    if text:
        return text
    rms = float(np.sqrt(np.mean(audio ** 2))) if audio.size else 0.0
    if rms < 0.015:
        log.info(f"[STT] 空结果且能量过低(rms={rms:.4f})，判为静音不重试")
        return ""
    log.info(f"[STT] VAD 过滤后为空(rms={rms:.4f})，关闭 VAD 重试")
    _last_debug["vad_retry"] = True
    text = _transcribe(audio, language, vad=False)
    if text and _looks_repetitive(text):
        log.info(f"[STT] 无 VAD 结果疑似幻觉(重复字)，丢弃: {text[:20]}")
        _last_debug["hallucination"] = text[:40]
        return ""
    return text


def _split_long_audio(audio: np.ndarray, sample_rate: int = TARGET_SR,
                      max_sec: float = 4.0, min_sec: float = 2.0) -> list[np.ndarray]:
    """长语音分片：>7s 的音频按能量最低点切成 2~4.5s 的小段。

    整段 20s 一次识别容易漏字、变慢；在低能量处切分不会切断语义，
    每段独立识别后拼接，延迟更平稳。
    """
    if audio.size <= int(7.0 * sample_rate):
        return [audio]

    frame = int(0.1 * sample_rate)  # 100ms 一帧
    n = audio.size // frame
    if n < 4:
        return [audio]
    rms = np.sqrt(np.mean(audio[:n * frame].reshape(n, frame) ** 2, axis=1) + 1e-9)

    chunks = []
    start = 0
    while (audio.size - start) / sample_rate > max_sec * 1.2:
        f_lo = (start + int(min_sec * sample_rate)) // frame
        f_hi = min((start + int(max_sec * 1.5 * sample_rate)) // frame, n)
        if f_hi <= f_lo:
            break
        cut = (f_lo + int(np.argmin(rms[f_lo:f_hi]))) * frame
        if cut <= start:
            break
        chunks.append(audio[start:cut])
        start = cut
    chunks.append(audio[start:])
    return [c for c in chunks if c.size >= int(0.3 * sample_rate)]


def _transcribe_long(audio: np.ndarray, language: str = "zh") -> str:
    chunks = _split_long_audio(audio)
    if len(chunks) <= 1:
        return _transcribe_once(audio, language)
    log.info(f"[STT] 长语音分片识别: {len(chunks)} 段")
    return "".join(_transcribe_once(c, language) for c in chunks)


async def _transcribe_cloud(wav_bytes: bytes, language: str = "zh"):
    """云端一句话识别。成功返回文本（可能为空串），失败返回 None 交给本地兜底。"""
    key = _cloud_key()
    if not key:
        return None
    form = aiohttp.FormData()
    form.add_field("file", wav_bytes, filename="audio.wav", content_type="audio/wav")
    form.add_field("model", CLOUD_MODEL)
    _t0 = time.perf_counter()
    body = ""
    try:
        timeout = aiohttp.ClientTimeout(total=CLOUD_TIMEOUT)
        async with aiohttp.ClientSession(timeout=timeout) as s:
            async with s.post(CLOUD_URL, data=form,
                              headers={"Authorization": "Bearer " + key}) as r:
                body = await r.text()
                if r.status != 200:
                    log.warning(f"[STT] 云端返回 {r.status}: {body[:160]}")
                    return None
        data = json.loads(body)
    except Exception as e:
        log.warning(f"[STT] 云端请求失败({type(e).__name__}: {e})，回退本地")
        return None
    _ms = (time.perf_counter() - _t0) * 1000
    text = _apply_aliases(str(data.get("text") or "").strip())
    _last_debug.update({"provider": "cloud", "ms": round(_ms)})
    log.info(f"[STT] 云端识别: [{text}] {_ms:.0f}ms")
    return text


async def transcribe_wav_bytes(wav_bytes: bytes, language: str = "zh") -> str:
    # 云端优先：延迟低、中文更准；无 Key/超时/报错时自动回退本地模型
    if cloud_enabled():
        _last_debug.clear()
        cloud_text = await _transcribe_cloud(wav_bytes, language)
        if cloud_text is not None:
            return cloud_text
        log.info("[STT] 云端不可用，改用本地模型")
    await get_model()

    with io.BytesIO(wav_bytes) as f:
        with wave.open(f, "rb") as wf:
            sample_rate = wf.getframerate()
            n_channels = wf.getnchannels()
            raw = wf.readframes(wf.getnframes())

    audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if n_channels > 1:
        audio = audio.reshape(-1, n_channels)[:, 0]

    _t_rs = time.perf_counter()
    audio = _resample_to_16k(audio, sample_rate)
    _rs_ms = (time.perf_counter() - _t_rs) * 1000

    # CPU 推理放线程池：否则一段 5s 音频会把整个事件循环（含 SSE 流）卡住
    loop = asyncio.get_event_loop()
    _t0 = time.perf_counter()
    _last_debug.clear()
    text = await loop.run_in_executor(None, _transcribe_long, audio, language)
    _dt = time.perf_counter() - _t0
    _peak = float(np.max(np.abs(audio))) if audio.size else 0.0
    _rms = float(np.sqrt(np.mean(audio ** 2))) if audio.size else 0.0
    _last_debug.update({
        "dur": round(len(audio) / TARGET_SR, 2),
        "sr": sample_rate,
        "peak": round(_peak, 3),
        "rms": round(_rms, 4),
        "infer": round(_dt, 2),
    })
    log.info(
        f"STT: [{text}] {len(audio) / TARGET_SR:.1f}s@{sample_rate}Hz 峰值{_peak:.3f} "
        f"重采样 {_rs_ms:.0f}ms 推理 {_dt:.2f}s"
    )
    if _dt > 6.0:
        log.warning(f"[STT] 转写偏慢({_dt:.1f}s)，可设 STT_MODEL=base 换低延迟档")
    return _apply_aliases(text or "")


async def transcribe_pcm_float(pcm_bytes: bytes, sample_rate: int = 44100) -> str:
    """/ws/stt 用：裸 PCM 字节流（int16 小端）。"""
    await get_model()
    audio = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0
    audio = _resample_to_16k(audio, sample_rate)
    loop = asyncio.get_event_loop()
    text = await loop.run_in_executor(None, _transcribe_long, audio, "zh")
    log.info(f"STT(ws): [{text}]")
    return text or ""


async def warmup():
    """预热一次推理：ctranslate2 首次建图要 5~8 秒，启动时先吃掉。"""
    if cloud_enabled():
        print("[STT] 云端识别已启用，跳过本地模型预热", flush=True)
        return
    await get_model()
    loop = asyncio.get_event_loop()
    await loop.run_in_executor(None, _transcribe, np.zeros(16000, dtype=np.float32), "zh")
    print("[STT] warmup done", flush=True)
