"""离线 TTS：通过 Windows SAPI（System.Speech）合成 WAV。

不引入新依赖，也不下载模型：用系统自带语音（如 Microsoft Huihui）本机合成。
仅在 edge-tts 不可用（离线/断流）时兜底，保证断网时角色仍能说话。
"""
from __future__ import annotations

import asyncio
import logging
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

log = logging.getLogger(__name__)

# SAPI 的语速范围是 -10~10，这里把情绪收敛成小幅调整，避免机械感
_MOOD_RATE = {
    "neutral": 0,
    "happy": 1, "cheerful": 1, "angry": 2,
    "sad": -2, "depressed": -2,
    "calm": -1, "serious": -1, "affectionate": -1, "thinking": -1,
    "fearful": 0, "embarrassed": 0,
}

# 注意：PowerShell 脚本自身有 { }，不能用 str.format 占位符；改用 __TOKEN__ 替换
_SCRIPT = r"""
Add-Type -AssemblyName System.Speech
$sp = New-Object System.Speech.Synthesis.SpeechSynthesizer
$zh = $sp.GetInstalledVoices() | Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.Name -like 'zh*' } | Select-Object -First 1
if ($zh) { $sp.SelectVoice($zh.VoiceInfo.Name) }
$sp.Rate = __RATE__
$sp.Volume = 100
$sp.SetOutputToWaveFile('__WAV__')
$text = [System.IO.File]::ReadAllText('__TXT__', [System.Text.Encoding]::UTF8)
$sp.Speak($text)
$sp.Dispose()
"""

_available: bool | None = None
_ps_exe: str | None = None


def _find_powershell() -> str | None:
    # 优先 Windows PowerShell 5.1：只有它自带 System.Speech 程序集
    exe = shutil.which("powershell")
    if exe:
        return exe
    win = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    if win.exists():
        return str(win)
    return shutil.which("pwsh")


def available() -> bool:
    global _available, _ps_exe
    if _available is None:
        _ps_exe = _find_powershell()
        _available = os.name == "nt" and bool(_ps_exe)
        if not _available:
            log.info("本地 TTS 不可用：未找到 Windows PowerShell")
    return _available


def _ps_quote(value: str) -> str:
    return value.replace("'", "''")


def _synthesize_blocking(text: str, mood: str, timeout: float) -> bytes | None:
    tmpdir = tempfile.mkdtemp(prefix="eoh_tts_")
    txt_path = os.path.join(tmpdir, "in.txt")
    wav_path = os.path.join(tmpdir, "out.wav")
    try:
        Path(txt_path).write_text(text, encoding="utf-8")
        script = (
            _SCRIPT.replace("__RATE__", str(_MOOD_RATE.get(mood, 0)))
            .replace("__TXT__", _ps_quote(txt_path))
            .replace("__WAV__", _ps_quote(wav_path))
        )
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        proc = subprocess.run(
            [_ps_exe or "powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            timeout=timeout,
            creationflags=flags,
        )
        if proc.returncode != 0 or not os.path.exists(wav_path):
            log.warning(f"本地 TTS 合成失败: {proc.stderr.decode('utf-8', 'ignore')[:200]}")
            return None
        data = Path(wav_path).read_bytes()
        return data if len(data) > 100 else None
    except Exception as e:
        log.warning(f"本地 TTS 异常: {e}")
        return None
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


async def synthesize_wav(text: str, mood: str = "neutral", timeout: float = 20.0) -> bytes | None:
    """合成一段 WAV；不可用或失败返回 None，调用方决定回退到浏览器朗读。"""
    text = (text or "").strip()
    if not text or not available():
        return None
    return await asyncio.to_thread(_synthesize_blocking, text, mood, timeout)
