"""
Lightweight local CPU embedder running the official
sentence-transformers/all-MiniLM-L6-v2 ONNX weights with zero PyTorch
dependency and zero runtime network access.
"""
from __future__ import annotations

import hashlib
import logging
import os
import threading
import time
import traceback
from collections import OrderedDict
from pathlib import Path

logger = logging.getLogger(__name__)

MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
MODEL_DIM = 384
MAX_SEQ_LEN = 256
_QUERY_CACHE_MAX = 256

try:
    import numpy as np  # type: ignore
except Exception:  # pragma: no cover
    np = None

try:
    import onnxruntime as ort  # type: ignore
except Exception:  # pragma: no cover
    ort = None

try:
    from tokenizers import Tokenizer  # type: ignore
except Exception:  # pragma: no cover
    Tokenizer = None

_SESSION = None
_TOKENIZER = None
_LOAD_ERROR: str | None = None
_RUN_LOCK = threading.Lock()
_QUERY_CACHE: OrderedDict[str, object] = OrderedDict()
_LAST_EMBED_MS: float = 0.0
_TOTAL_EMBED_MS: float = 0.0
_TOTAL_EMBED_CALLS: int = 0


def default_model_dir() -> Path:
    env_dir = os.getenv("DOCKET_LOCAL_MODEL_DIR", "").strip()
    if env_dir:
        return Path(env_dir)
    return Path(__file__).resolve().parents[2] / "data" / "models" / "all-MiniLM-L6-v2"


def model_files_ready(model_dir: Path | None = None) -> tuple[bool, str | None]:
    if np is None:
        return False, "numpy not installed"
    if ort is None:
        return False, "onnxruntime not installed"
    if Tokenizer is None:
        return False, "tokenizers not installed"
    root = model_dir or default_model_dir()
    if not (root / "model.onnx").exists():
        return False, f"model.onnx missing in {root}"
    if not (root / "tokenizer.json").exists():
        return False, f"tokenizer.json missing in {root}"
    return True, None


def _ensure_loaded() -> bool:
    global _SESSION, _TOKENIZER, _LOAD_ERROR
    if _SESSION is not None and _TOKENIZER is not None:
        return True
    with _RUN_LOCK:
        if _SESSION is not None and _TOKENIZER is not None:
            return True
        ready, reason = model_files_ready()
        if not ready:
            _LOAD_ERROR = reason
            return False
        try:
            root = default_model_dir()
            tok = Tokenizer.from_file(str(root / "tokenizer.json"))
            # Support tokenizers 1.0+ where encoding lives on CompiledTokenizer returned by .compile().
            if not hasattr(tok, "encode_batch") and callable(getattr(tok, "compile", None)):
                tok = tok.compile()
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = int(os.getenv("DOCKET_ONNX_THREADS", "2"))
            opts.inter_op_num_threads = 1
            opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            sess = ort.InferenceSession(
                str(root / "model.onnx"),
                sess_options=opts,
                providers=["CPUExecutionProvider"],
            )
            _TOKENIZER = tok
            _SESSION = sess
            _LOAD_ERROR = None
            return True
        except Exception as exc:
            _LOAD_ERROR = f"Failed to load local ONNX model: {type(exc).__name__}"
            logger.warning(_LOAD_ERROR)
            return False


def _l2_normalize(arr):
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    norms = np.where(norms == 0, 1.0, norms)
    return (arr / norms).astype("float32")


def _encode_batch(texts: list[str]):
    encodings = _TOKENIZER.encode_batch(texts)
    # Version-safe truncation & padding for both tokenizers 0.x and 1.x
    trunc_ids = [list(e.ids[:MAX_SEQ_LEN]) for e in encodings]
    trunc_mask = [list(e.attention_mask[:MAX_SEQ_LEN]) for e in encodings]
    max_len = max((len(ids) for ids in trunc_ids), default=1)
    max_len = max(1, min(max_len, MAX_SEQ_LEN))
    input_ids = np.asarray([ids + [0] * (max_len - len(ids)) for ids in trunc_ids], dtype=np.int64)
    attention_mask = np.asarray([m + [0] * (max_len - len(m)) for m in trunc_mask], dtype=np.int64)
    token_type_ids = np.zeros_like(input_ids, dtype=np.int64)

    input_names = {inp.name for inp in _SESSION.get_inputs()}
    feeds = {"input_ids": input_ids, "attention_mask": attention_mask}
    if "token_type_ids" in input_names:
        feeds["token_type_ids"] = token_type_ids

    outputs = _SESSION.run(None, feeds)
    hidden = np.asarray(outputs[0], dtype=np.float32)  # (B, L, H)
    mask_exp = np.expand_dims(attention_mask.astype(np.float32), axis=-1)
    summed = np.sum(hidden * mask_exp, axis=1)
    denom = np.clip(np.sum(mask_exp, axis=1), a_min=1e-9, a_max=None)
    pooled = summed / denom
    return _l2_normalize(pooled)


def embed_texts(texts: list[str], *, batch_size: int = 32, use_cache: bool = True):
    """Return L2-normalized float32 (N, 384) embeddings, or None if unavailable."""
    global _LAST_EMBED_MS, _TOTAL_EMBED_MS, _TOTAL_EMBED_CALLS
    if not texts:
        return None
    if not _ensure_loaded():
        return None

    t0 = time.perf_counter()
    results = [None] * len(texts)
    to_compute_idx: list[int] = []
    to_compute_txt: list[str] = []
    to_compute_keys: list[str] = []

    for i, raw in enumerate(texts):
        clean = str(raw or "")[:5500]
        if use_cache:
            key = hashlib.sha1(clean.encode("utf-8", errors="ignore")).hexdigest()
            cached = _QUERY_CACHE.get(key)
            if cached is not None:
                _QUERY_CACHE.move_to_end(key)
                results[i] = cached
                continue
        else:
            key = ""
        to_compute_idx.append(i)
        to_compute_txt.append(clean if clean.strip() else " ")
        to_compute_keys.append(key)

    if to_compute_txt:
        try:
            with _RUN_LOCK:
                for start in range(0, len(to_compute_txt), batch_size):
                    batch = to_compute_txt[start : start + batch_size]
                    vecs = _encode_batch(batch)
                    for offset, vec in enumerate(vecs):
                        idx = to_compute_idx[start + offset]
                        results[idx] = vec
                        if use_cache:
                            key = to_compute_keys[start + offset]
                            if len(_QUERY_CACHE) >= _QUERY_CACHE_MAX:
                                _QUERY_CACHE.popitem(last=False)
                            _QUERY_CACHE[key] = vec
        except Exception as exc:
            attr = f" attr={exc.name}" if isinstance(exc, AttributeError) and getattr(exc, "name", None) else ""
            tb = traceback.extract_tb(exc.__traceback__)
            loc = f" at {Path(tb[-1].filename).name}:{tb[-1].lineno}:{tb[-1].name}" if tb else ""
            logger.warning("Local ONNX embedding failed: %s%s%s", type(exc).__name__, attr, loc)
            return None

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    _LAST_EMBED_MS = elapsed_ms
    _TOTAL_EMBED_MS += elapsed_ms
    _TOTAL_EMBED_CALLS += 1
    return np.asarray(results, dtype=np.float32)


def reset_embed_metrics() -> None:
    global _LAST_EMBED_MS, _TOTAL_EMBED_MS, _TOTAL_EMBED_CALLS
    _LAST_EMBED_MS = 0.0
    _TOTAL_EMBED_MS = 0.0
    _TOTAL_EMBED_CALLS = 0


def get_embed_metrics() -> dict:
    return {
        "totalMs": round(_TOTAL_EMBED_MS, 2),
        "lastMs": round(_LAST_EMBED_MS, 2),
        "calls": _TOTAL_EMBED_CALLS,
    }


def get_embedder_status() -> dict:
    ready, reason = model_files_ready()
    return {
        "model": MODEL_NAME,
        "runtime": "onnxruntime-cpu",
        "dimensions": MODEL_DIM,
        "filesReady": ready,
        "loaded": _SESSION is not None,
        "reason": _LOAD_ERROR or reason,
    }
