"""
Echo of Her — 配置（唯一来源）
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# 自动加载 .env（如果存在）
_env_file = BASE_DIR / ".env"
if _env_file.exists():
    for line in _env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key not in os.environ:
            os.environ[key] = value
DB_PATH = BASE_DIR / "echo.db"
ASSETS_DIR = BASE_DIR / "assets"
VOICE_SAMPLES_DIR = ASSETS_DIR / "voice_samples"

# ─── TTS ──────────────────────────────────────────────
DEFAULT_VOICE = "zh-CN-XiaoxiaoNeural"

# 仅保留 edge-tts 当前实际可用的中文音色（2026-11 实测）。
# 其余音色（晓梦/晓双/晓瑞/晓辰/云泽/晓秋/云枫）合成返回空音频，已移除。
VOICES = {
    # ── 女声 ──
    "xiaoxiao":   "zh-CN-XiaoxiaoNeural",       # 晓晓 · 温柔甜美
    "xiaoyi":     "zh-CN-XiaoyiNeural",         # 晓依 · 柔和知性
    # ── 男声 ──
    "yunxi":      "zh-CN-YunxiNeural",          # 云希 · 少年感
    "yunjian":    "zh-CN-YunjianNeural",        # 云健 · 阳光少年
    "yunxia":     "zh-CN-YunxiaNeural",         # 云夏 · 稳重文雅
    "yunyang":    "zh-CN-YunyangNeural",        # 云扬 · 成熟知性
    # ── 地域特色 ──
    "xiaobei":    "zh-CN-liaoning-XiaobeiNeural",  # 晓北 · 东北女声
    "xiaoni":     "zh-CN-shaanxi-XiaoniNeural",    # 晓妮 · 陕西女声
}

# ─── LLM ──────────────────────────────────────────────
# 优先级: DeepSeek API > Ollama 本地
LLM_BACKEND = os.getenv("LLM_BACKEND", "deepseek")  # "deepseek" | "ollama"

# DeepSeek
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1")
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")

# Ollama (本地备用)
OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:3b")

# ─── 摄像头 ──────────────────────────────────────────
CAPTURE_WIDTH = 1280
CAPTURE_HEIGHT = 720
CAPTURE_FILE = str(BASE_DIR / "assets" / "_capture.jpg")
EMOTION_CHECK_INTERVAL = 60

# ─── AutoGLM API ──────────────────────────────────────
AUTOGLM_TOKEN_URL = os.getenv(
    "AUTOGLM_TOKEN_URL", "http://127.0.0.1:18432/get_token"
)
AUTOGLM_APPID = os.getenv("AUTOGLM_APPID", "100003")
# 密钥只从 .env 读取，不在源码中保留默认值（避免密钥泄漏到版本库）
AUTOGLM_SECRET = os.getenv("AUTOGLM_SECRET", "")
AUTOGLM_UPLOAD_API = "https://autoglm-api.zhipuai.cn/agentdr/v1/assistant/upload-mix"
AUTOGLM_RECOG_API = "https://autoglm-api.zhipuai.cn/agentdr/v1/assistant/skills/image-recognition"
