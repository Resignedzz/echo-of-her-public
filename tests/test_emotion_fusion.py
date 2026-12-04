"""多源情绪融合引擎测试：三路加权、EMA 平滑、tone_hint 与 API 端点。"""
import pytest
from fastapi.testclient import TestClient

import src.emotion_fusion as ef
from src.server import app


@pytest.fixture(autouse=True)
def _reset_fusion():
    ef.reset()
    yield
    ef.reset()


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


def test_three_sources_all_sad():
    result = ef.fuse(
        camera_mood="sad", camera_confidence=0.9,
        voice_mood="sad", voice_confidence=0.9,
        text_mood="sad", text_confidence=0.9,
    )
    assert result["dominant"] == "sad"
    assert result["score"] <= -0.8
    assert result["confidence"] > 0.9
    assert result["tone_hint"]
    assert result["style_adjustment"]["tone_hint"] == result["tone_hint"]
    assert set(result["sources"]) == {"camera", "voice", "text"}


def test_low_confidence_source_is_downweighted():
    # 摄像头置信度低于 0.5 → 权重降到 0.1，文本（0.9）主导
    result = ef.fuse(
        camera_mood="sad", camera_confidence=0.2,
        text_mood="happy", text_confidence=0.9,
    )
    assert result["dominant"] == "happy"
    assert result["score"] > 0


def test_neutral_and_unknown_are_ignored():
    result = ef.fuse(text_mood="neutral", voice_mood="unknown", camera_mood="")
    assert result["dominant"] == "neutral"
    assert result["tone_hint"] == ""


def test_ema_smoothing_keeps_previous_dominant():
    ef.fuse(text_mood="happy", text_confidence=0.9)
    # 单次 sad 只平滑 30%，主导仍是 happy
    once = ef.fuse(text_mood="sad", text_confidence=0.9)
    assert once["dominant"] == "happy"
    # 连续 sad 后主导切换
    for _ in range(5):
        last = ef.fuse(text_mood="sad", text_confidence=0.9)
    assert last["dominant"] == "sad"


def test_tone_hint_expires():
    ef.fuse(text_mood="sad", text_confidence=0.9)
    assert ef.get_tone_hint(max_age=60)
    assert ef.get_tone_hint(max_age=0) == ""


def test_fuse_and_fused_endpoints(client):
    resp = client.post("/api/emotion/fuse", json={
        "text_mood": "sad", "text_confidence": 0.9,
        "camera_mood": "sad", "camera_confidence": 0.9,
    })
    assert resp.status_code == 200
    data = resp.json()
    assert data["dominant"] == "sad"
    assert data["tone_hint"]

    resp = client.get("/api/emotion/fused")
    assert resp.status_code == 200
    fused = resp.json()
    assert fused["dominant"] == "sad"
    assert fused["vector"]["sad"] > 0.5
