"""
Echo of Her — 配置（唯一来源）
"""
import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


# ─── 数据目录解析 ──────────────────────────────────────
# 开发态（从项目根目录运行）沿用项目目录；安装态把可变数据（数据库、.env）放到
# 用户目录，避免覆盖安装/升级时清掉记忆与配置。

def is_packaged(base_dir=None, executable=None):
    """安装态判定：Python 运行时位于 <base>/runtime 下，或存在安装说明标记文件。"""
    base = Path(base_dir or BASE_DIR)
    exe = Path(executable or sys.executable).resolve()
    runtime = (base / "runtime").resolve()
    if exe == runtime or runtime in exe.parents:
        return True
    return (base / "首次使用说明.txt").exists()


def resolve_data_dir(base_dir=None, packaged=None, appdata=None):
    """解析可变数据目录：显式环境变量 > 安装态用户目录 > 开发态项目目录。"""
    override = os.getenv("ECHO_DATA_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    base = Path(base_dir or BASE_DIR)
    if packaged is None:
        packaged = is_packaged(base)
    if not packaged:
        return base
    appdata = appdata if appdata is not None else os.getenv("APPDATA")
    if appdata:
        return Path(appdata) / "echo-of-her"
    return Path.home() / ".echo-of-her"


def resolve_db_path(base_dir=None, data_dir=None, packaged=None):
    """解析数据库路径：ECHO_DB_PATH > 安装态数据目录 > 开发态项目目录。"""
    override = os.getenv("ECHO_DB_PATH", "").strip()
    if override:
        return Path(override).expanduser()
    base = Path(base_dir or BASE_DIR)
    if packaged is None:
        packaged = is_packaged(base)
    if not packaged:
        return base / "echo.db"
    data = Path(data_dir) if data_dir else resolve_data_dir(base_dir=base, packaged=True)
    return data / "echo.db"


def _read_env_file(path):
    """读取 .env 为字典（忽略注释与空行）。"""
    data = {}
    path = Path(path)
    if not path.exists():
        return data
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if key:
            data[key] = value.strip().strip('"').strip("'")
    return data


def _load_env():
    """加载 .env：项目目录（开发/老安装）→ 数据目录（用户配置，后者覆盖前者）。"""
    merged = {}
    for candidate in (BASE_DIR / ".env", DATA_DIR / ".env"):
        merged.update(_read_env_file(candidate))
    for key, value in merged.items():
        if key not in os.environ:
            os.environ[key] = value


PACKAGED = is_packaged()
DATA_DIR = resolve_data_dir(packaged=PACKAGED)
DB_PATH = resolve_db_path(packaged=PACKAGED, data_dir=DATA_DIR)
try:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
except OSError:
    pass

_load_env()

# 升级前旧库位置。优先安装目录（覆盖安装前的原始位置），其次是安装器在覆盖前
# 搬到用户目录的暂存副本（%APPDATA%\echo-of-her\legacy\echo.db）。
# 仅给出路径，是否导入由前端弹窗询问，不自动复制。
def resolve_legacy_db_path(base_dir=None, data_dir=None, db_path=None):
    base = Path(base_dir or BASE_DIR)
    data = Path(data_dir or DATA_DIR)
    current = Path(db_path or DB_PATH).resolve()
    for candidate in (base / "echo.db", data / "legacy" / "echo.db"):
        try:
            resolved = candidate.resolve()
            if resolved != current and resolved.exists():
                return resolved
        except OSError:
            continue
    return None


LEGACY_DB_PATH = resolve_legacy_db_path() if PACKAGED else None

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
