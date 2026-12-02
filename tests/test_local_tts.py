"""离线 TTS、three.js 与字体本地化回归。"""
import asyncio
import re
from pathlib import Path

from src import local_tts, tts

ROOT = Path(__file__).resolve().parent.parent


async def _fake_wav(text, mood="neutral", timeout=20.0):
    return b"RIFF0000"


def test_engine_env(monkeypatch):
    monkeypatch.setenv("ECHO_TTS_ENGINE", "local")
    assert tts._engine() == "local"
    monkeypatch.setenv("ECHO_TTS_ENGINE", " Edge ")
    assert tts._engine() == "edge"


def test_local_tts_disabled_returns_none(monkeypatch):
    monkeypatch.setattr(local_tts, "available", lambda: False)
    assert asyncio.run(local_tts.synthesize_wav("你好")) is None


def test_offline_falls_back_to_local_wav(monkeypatch):
    monkeypatch.setenv("ECHO_TTS_ENGINE", "auto")
    monkeypatch.setattr(tts, "_online_ok", lambda timeout=1.2: False)
    monkeypatch.setattr(local_tts, "synthesize_wav", _fake_wav)

    audio, mime = asyncio.run(tts.synthesize_with_format("你好。", "xiaoxiao"))

    assert mime == "audio/wav"
    assert audio == b"RIFF0000"


def test_online_prefers_edge(monkeypatch):
    monkeypatch.setenv("ECHO_TTS_ENGINE", "auto")
    monkeypatch.setattr(tts, "_online_ok", lambda timeout=1.2: True)

    async def fake_edge(clean, voice, mood):
        return b"ID3-fake"

    monkeypatch.setattr(tts, "_edge_synth", fake_edge)

    audio, mime = asyncio.run(tts.synthesize_with_format("你好。", "xiaoxiao"))

    assert mime == "audio/mpeg"
    assert audio == b"ID3-fake"


def test_stream_reports_local_format(monkeypatch):
    monkeypatch.setenv("ECHO_TTS_ENGINE", "local")
    monkeypatch.setattr(local_tts, "synthesize_wav", _fake_wav)

    async def collect():
        return [c async for c in tts.tts_stream_sentences("你好。再见。", "xiaoxiao")]

    chunks = asyncio.run(collect())

    assert chunks
    assert all(c.get("format") == "audio/wav" for c in chunks)
    assert all("audio" in c for c in chunks)


def test_mediapipe_and_kalidokit_are_local():
    face = (ROOT / "web/face-mesh-blendshapes.js").read_text(encoding="utf-8")
    mimic = (ROOT / "web/mimic.js").read_text(encoding="utf-8")

    assert "jsdelivr" not in face
    assert "unpkg" not in mimic
    assert "/assets/kalidokit/kalidokit.umd.js" in mimic

    assert (ROOT / "assets/kalidokit/kalidokit.umd.js").exists()
    assert (ROOT / "assets/mediapipe/tasks_vision/vision_bundle.mjs").exists()
    assert (ROOT / "assets/mediapipe/tasks_vision/wasm/vision_wasm_internal.wasm").exists()
    assert (ROOT / "assets/mediapipe/tasks_vision/face_landmarker.task").exists()


def test_fonts_are_local():
    style = (ROOT / "web/style.css").read_text(encoding="utf-8")
    assert "fonts.googleapis.com" not in style
    assert "/assets/fonts/fonts.css" in style

    fonts_css = (ROOT / "assets/fonts/fonts.css").read_text(encoding="utf-8")
    assert "https://" not in fonts_css
    for family in ("Inter", "Noto Sans SC", "JetBrains Mono"):
        assert family in fonts_css

    for rel in re.findall(r"url\('([^']+)'\)", fonts_css):
        assert (ROOT / rel.lstrip("/")).exists(), rel


def test_three_assets_are_local():
    assert (ROOT / "web/lib/three/build/three.module.js").exists()
    assert (ROOT / "web/lib/three/examples/jsm/loaders/GLTFLoader.js").exists()

    scene = (ROOT / "web/scene.js").read_text(encoding="utf-8")
    vrm = (ROOT / "web/lib/three-vrm/three-vrm.module.js").read_text(encoding="utf-8")
    html = (ROOT / "index.html").read_text(encoding="utf-8")

    assert "unpkg.com/three" not in scene
    assert "unpkg.com/three" not in vrm
    assert "/web/lib/three/build/three.module.js" in html
