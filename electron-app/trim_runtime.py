"""精简 build-res/runtime/python/site-packages
只保留 Echo of Her 运行必需的包。
运行: python electron-app/trim_runtime.py
"""
import os
import shutil
import sys
import time

# 保留的顶层包（根据 requirements.txt）
KEEP = {
    # 后端核心
    "fastapi", "starlette", "uvicorn", "httptools", "uvloop",
    # ASGI 依赖
    "anyio", "sniffio", "h11", "click", "idna",
    # 网络
    "aiofiles", "aiohttp", "async_timeout", "attrs", "certifi", "charset_normalizer",
    "frozenlist", "multidict", "propcache", "yarl",
    # TTS / STT
    "edge_tts", "chardet", "pyttsx3",
    "whisper", "faster_whisper", "ctranslate2", "tokenizers", "transformers",
    "onnxruntime", "soundfile", "tiktoken",
    # LLM
    "openai", "httpx", "httpcore",
    # 其他
    "python_multipart", "python_dotenv", "pydantic", "annotated_types", "typing_extensions",
    # 内置/隐式依赖
    "email_validator", "aiosqlite",
}

# 额外保留的系统 DLL（不带 .py 扩展名的目录需要名字匹配）
KEEP_DIRS = KEEP | {
    "__pycache__", ".libs", "_MEIPASS*",
    "share", "include", "Scripts", "DLLs",
}

SRC = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "build-res", "runtime", "python", "Lib", "site-packages",
)


def should_keep(name: str) -> bool:
    """包名匹配逻辑：包名可能是 foo 或 foo-1.0.0.dist-info"""
    base = name.split("-")[0].split(".")[0].lower()
    if base in KEEP:
        return True
    # dist-info / data / libs 目录
    if name.endswith((".dist-info", ".data", ".libs")):
        return name.split("-")[0].lower() in KEEP
    return False


def main():
    if not os.path.isdir(SRC):
        print(f"✗ 找不到 site-packages：{SRC}")
        print("  先运行 electron-app/build_runtime.ps1")
        return 1

    total_size = 0
    removed = []
    kept = []

    sw = time.time()
    for entry in os.listdir(SRC):
        full = os.path.join(SRC, entry)
        if os.path.isdir(full):
            if should_keep(entry):
                kept.append(entry)
            else:
                try:
                    size = sum(os.path.getsize(os.path.join(dp, f))
                               for dp, _, fn in os.walk(full) for f in fn)
                    shutil.rmtree(full)
                    removed.append((entry, size))
                    total_size += size
                except Exception as e:
                    print(f"  [skip] {entry}: {e}")
        elif os.path.isfile(full):
            # .pth / .egg-link 文件保留（体积小，删了可能破坏导入）
            if entry.endswith((".pth", ".egg-link", ".txt")):
                continue
            os.remove(full)

    print(f"=== 精简完成 ({time.time()-sw:.0f}s) ===")
    print(f"移除 {len(removed)} 个目录，释放 {total_size/1024/1024:.0f} MB")
    print(f"保留 {len(kept)} 个包:")
    for k in sorted(kept):
        print(f"  ✓ {k}")

    remaining = sum(
        os.path.getsize(os.path.join(dp, f))
        for dp, _, fn in os.walk(SRC) for f in fn
    )
    print(f"\n剩余 site-packages: {remaining/1024/1024:.0f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
