"""本地语义向量（ONNX）— 记忆语义召回。

为什么不用 sentence-transformers：安装包运行时只带 onnxruntime / tokenizers /
numpy，没有 torch。这里直接用 bge-base-zh 的 ONNX 量化模型（约 110MB）：
- 首次使用时从 hf-mirror 下载并缓存，失败则自动降级为字面召回；
- 模型在后台线程加载，不阻塞聊天；
- 设置 ECHO_SEMANTIC_RECALL=0 可完全关闭。
"""
from __future__ import annotations

import logging
import os
import threading

import numpy as np

os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

log = logging.getLogger(__name__)

REPO = os.getenv("ECHO_EMBED_REPO", "Xenova/bge-base-zh-v1.5")
MODEL_FILE = os.getenv("ECHO_EMBED_FILE", "onnx/model_quantized.onnx")
MODEL_TAG = f"{REPO}/{MODEL_FILE}"
MAX_LEN = 512
# 口语化短句不加指令前缀效果更好（实测 bge-base-zh）；需要时可覆盖
QUERY_PREFIX = os.getenv("ECHO_EMBED_QUERY_PREFIX", "")

_state = {
    "session": None,
    "tokenizer": None,
    "ready": False,
    "failed": False,
    "dim": 0,
}
_load_lock = threading.Lock()
_load_started = False


def enabled() -> bool:
    return os.getenv("ECHO_SEMANTIC_RECALL", "1").strip() != "0"


def is_ready() -> bool:
    return bool(_state["ready"])


def model_tag() -> str:
    return MODEL_TAG


def _load_sync() -> None:
    from huggingface_hub import hf_hub_download
    from tokenizers import Tokenizer
    import onnxruntime as ort

    tokenizer = Tokenizer.from_file(hf_hub_download(REPO, "tokenizer.json"))
    tokenizer.enable_truncation(max_length=MAX_LEN)
    tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")
    model_path = hf_hub_download(REPO, MODEL_FILE)
    session = ort.InferenceSession(model_path, providers=["CPUExecutionProvider"])
    _state.update(session=session, tokenizer=tokenizer, ready=True, failed=False,
                  dim=int(session.get_outputs()[0].shape[-1] or 0))


def ensure_loaded(block: bool = False) -> bool:
    """加载模型；block=False 时只触发后台加载，本次返回 False。"""
    if _state["ready"]:
        return True
    if _state["failed"] or not enabled():
        return False

    global _load_started
    if block:
        with _load_lock:
            if not _state["ready"] and not _state["failed"]:
                try:
                    _load_sync()
                    log.info("[memory] 语义向量就绪：%s", MODEL_TAG)
                except Exception as e:
                    _state["failed"] = True
                    log.warning("[memory] 语义向量加载失败，降级字面召回：%s", e)
        return bool(_state["ready"])

    with _load_lock:
        if _load_started:
            return False
        _load_started = True
    threading.Thread(
        target=ensure_loaded, args=(True,), daemon=True, name="memory-embed-load"
    ).start()
    return False


def embed_texts(texts: list[str]) -> np.ndarray | None:
    """返回 L2 归一化后的向量矩阵；后端未就绪/失败时返回 None。"""
    if not texts or not ensure_loaded():
        return None
    try:
        encodings = _state["tokenizer"].encode_batch([t or "" for t in texts])
        ids = np.array([e.ids for e in encodings], dtype=np.int64)
        mask = np.array([e.attention_mask for e in encodings], dtype=np.int64)
        feeds = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in {i.name for i in _state["session"].get_inputs()}:
            feeds["token_type_ids"] = np.zeros_like(ids)

        hidden = _state["session"].run(None, feeds)[0]
        vectors = hidden[:, 0, :]  # BGE 使用 CLS pooling
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        return (vectors / norms).astype(np.float32)
    except Exception as e:
        log.warning("[memory] 向量编码失败：%s", e)
        return None


def embed_query(text: str) -> np.ndarray | None:
    vectors = embed_texts([QUERY_PREFIX + (text or "")])
    return None if vectors is None else vectors[0]
