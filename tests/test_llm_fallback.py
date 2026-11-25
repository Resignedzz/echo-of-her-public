"""LLM 降级：Ollama 不可用时必须抛出，让上层切到 DeepSeek。"""
import asyncio

import pytest

from src import llm


def _reset_health():
    for h in llm._backend_health.values():
        h.update({"ok": True, "fail_count": 0, "last_fail": 0})


def test_ollama_stream_raises_when_unreachable(monkeypatch):
    monkeypatch.setattr(llm, "OLLAMA_HOST", "http://127.0.0.1:1")
    monkeypatch.setattr(llm, "_available_backends", lambda: ["ollama"])
    _reset_health()
    with pytest.raises(Exception):
        list(llm._ollama_stream([{"role": "user", "content": "hi"}]))


def test_chat_stream_falls_back_to_deepseek(monkeypatch):
    monkeypatch.setattr(llm, "OLLAMA_HOST", "http://127.0.0.1:1")
    monkeypatch.setattr(llm, "_available_backends", lambda: ["ollama", "deepseek"])
    _reset_health()

    async def fake_deepseek(messages, model, temperature, max_tokens):
        yield "你好"

    monkeypatch.setattr(llm, "_deepseek_stream", fake_deepseek)

    async def collect():
        return "".join([c async for c in llm.chat_stream([{"role": "user", "content": "hi"}])])

    assert asyncio.run(collect()) == "你好"


def test_deepseek_stream_retries_after_connect_error(monkeypatch):
    """连接失败走重试时不能因 _ds_session 未赋值而抛 UnboundLocalError。"""
    async def fail():
        raise ConnectionError("refused")

    monkeypatch.setattr(llm, "_get_ds_session", fail)
    llm._ds_session = None

    async def collect():
        return "".join([c async for c in llm._deepseek_stream([{"role": "user", "content": "hi"}])])

    assert "网络有些不稳定" in asyncio.run(collect())
