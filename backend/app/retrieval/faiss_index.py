"""
Per-jurisdiction hybrid search engine: dense FAISS IndexFlatIP (Gemini or local
SentenceTransformer embeddings) + BM25Plus lexical retrieval. One index per
jurisdiction, never one merged index with metadata filtering.
"""
import importlib
import json
import logging
import os
import re
import time
from pathlib import Path

logger = logging.getLogger(__name__)

try:
    import faiss  # type: ignore
except Exception:  # pragma: no cover - optional dependency in minimal environments
    faiss = None

try:
    import numpy as np  # type: ignore
except Exception:  # pragma: no cover - optional dependency in minimal environments
    np = None

try:
    from rank_bm25 import BM25Plus  # type: ignore
except Exception:  # pragma: no cover - fallback when rank-bm25 is absent
    BM25Plus = None

SentenceTransformer = None

from app import config
from app.provider_policy import provider_attempt
from app.config import (
    EMBEDDING_BACKEND,
    EMBEDDING_DIMENSIONS,
    FAISS_DIR,
    GEMINI_EMBEDDING_MODEL,
    JURISDICTIONS,
    SENTENCE_EMBEDDING_MODEL,
)
from app.retrieval import local_embedder
from app.graph.build_static_graph import load_statute_text
from app.llm.gemini_client import is_gemini_enabled

_MODEL_CACHE: dict[str, object] = {}
_INDEX_CACHE: dict[tuple[str, str], tuple[int, int, int, object, list[dict], dict | None]] = {}
_BM25_CACHE: dict[tuple[str, str], tuple[int, object, list[dict]]] = {}

_BOILERPLATE_TITLES: set[str] = {
    "definitions",
    "short title",
    "interpretation",
    "the second schedule",
    "costs",
}

_LEXICAL_STOPWORDS: set[str] = {
    "the", "and", "for", "with", "without", "that", "this", "from", "under",
    "into", "have", "has", "had", "not", "are", "was", "were", "will", "shall",
    "may", "must", "can", "could", "would", "should", "any", "all", "such",
    "other", "party", "parties", "agreement", "contract", "section", "act",
    "clause", "provision", "provisions", "receiving", "disclosing", "landlord",
    "tenant", "person", "persons", "before", "after", "during", "while",
    "where", "when", "which", "whom", "whose", "been", "being", "also", "only",
    "already", "provide", "providing", "provided", "relating", "related",
    "services", "service", "written", "reason", "months", "twelve", "effective",
    "courts", "available", "publicly", "defined", "another", "either", "both",
}


def _content_tokens(text: str) -> set[str]:
    tokens = re.findall(r"[a-z0-9]+", (text or "").lower())
    return {t for t in tokens if len(t) > 2 and t not in _LEXICAL_STOPWORDS}


def _tokenize_list(text: str) -> list[str]:
    tokens = re.findall(r"[a-z0-9]+", (text or "").lower())
    return [t for t in tokens if len(t) > 2 and t not in _LEXICAL_STOPWORDS]


def _active_embedding_backend() -> str:
    return (os.environ.get("DOCKET_EMBEDDING_BACKEND") or config.EMBEDDING_BACKEND or "auto").lower()


def _active_embedding_model_name() -> str:
    backend = _active_embedding_backend()
    if backend in {"gemini", "auto"} and is_gemini_enabled():
        return os.environ.get("GEMINI_EMBEDDING_MODEL") or config.GEMINI_EMBEDDING_MODEL
    if backend in {"local", "auto"}:
        ready, _ = local_embedder.model_files_ready()
        if ready:
            return local_embedder.MODEL_NAME
    if (
        (os.environ.get("DOCKET_ENABLE_EMBEDDINGS") or os.environ.get("Docket_ENABLE_EMBEDDINGS", "0")).lower()
        in {"1", "true", "yes", "on"}
    ):
        return config.SENTENCE_EMBEDDING_MODEL
    return "none"


def _get_model():
    global SentenceTransformer
    enabled_flag = os.environ.get("DOCKET_ENABLE_EMBEDDINGS") or os.environ.get("Docket_ENABLE_EMBEDDINGS", "0")
    backend = _active_embedding_backend()
    if backend != "local" and enabled_flag.lower() not in {"1", "true", "yes", "on"}:
        return None

    if SentenceTransformer is None:
        try:
            module = importlib.import_module("sentence_transformers")
            SentenceTransformer = getattr(module, "SentenceTransformer", None)
        except Exception:
            SentenceTransformer = None
    if SentenceTransformer is None:
        return None
    try:
        model = _MODEL_CACHE.get(SENTENCE_EMBEDDING_MODEL)
        if model is None:
            model = SentenceTransformer(SENTENCE_EMBEDDING_MODEL, local_files_only=True)
            _MODEL_CACHE[SENTENCE_EMBEDDING_MODEL] = model
        return model
    except Exception:
        return None


def _l2_normalize(arr):
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    norms = np.where(norms == 0, 1.0, norms)
    return (arr / norms).astype("float32")


MAX_EMBED_CHARS = 5500


def _embed_texts(texts: list[str], *, task_type: str = "RETRIEVAL_QUERY"):
    """Embed texts via Gemini or local SentenceTransformer, returning L2-normalized float32 ndarray."""
    if not texts or np is None:
        return None

    backend = os.getenv("DOCKET_EMBEDDING_BACKEND", config.EMBEDDING_BACKEND).lower()
    if backend == "off":
        return None

    truncated_texts = [str(t or "")[:MAX_EMBED_CHARS] for t in texts]

    use_gemini = backend in {"gemini", "auto"} and is_gemini_enabled()
    if use_gemini:
        api_key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
        if not api_key or api_key == "REPLACE_ME":
            logger.warning("Gemini embedding backend selected but GEMINI_API_KEY is not configured.")
            return None
        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=api_key)
            model_name = os.environ.get("GEMINI_EMBEDDING_MODEL") or config.GEMINI_EMBEDDING_MODEL
            dims = int(os.environ.get("DOCKET_EMBEDDING_DIM") or config.EMBEDDING_DIMENSIONS)
            vectors: list[list[float]] = []
            batch_size = 32
            for i in range(0, len(truncated_texts), batch_size):
                batch = truncated_texts[i : i + batch_size]
                resp = None
                last_exc: Exception | None = None
                for attempt in range(3):
                    try:
                        provider_attempt()
                        resp = client.models.embed_content(
                            model=model_name,
                            contents=batch,
                            config=types.EmbedContentConfig(
                                task_type=task_type,
                                output_dimensionality=dims,
                            ),
                        )
                        last_exc = None
                        break
                    except Exception as exc:
                        last_exc = exc
                        err_str = str(exc)
                        is_rate_limit = "429" in err_str or "RESOURCE_EXHAUSTED" in err_str.upper()
                        if is_rate_limit and attempt < 2:
                            time.sleep(0.5 * (2 ** attempt))
                            continue
                        break
                if last_exc is not None or resp is None:
                    logger.warning("Gemini embed_content failed on batch %d", i // batch_size)
                    raise last_exc or RuntimeError("Empty embedding response")
                batch_embs = getattr(resp, "embeddings", None) or []
                for emb in batch_embs:
                    vals = getattr(emb, "values", None)
                    if vals is None:
                        logger.warning("Gemini embed_content returned missing vector values on batch %d", i // batch_size)
                        return None
                    vectors.append(list(vals))
            if len(vectors) != len(truncated_texts):
                logger.warning("Gemini embed_content count mismatch: expected %d, got %d", len(truncated_texts), len(vectors))
                return None
            return _l2_normalize(np.asarray(vectors, dtype="float32"))
        except Exception as exc:
            logger.warning("Gemini embedding generation failed: %s", type(exc).__name__)
            if backend == "gemini":
                return None

    # Prefer lightweight local ONNX all-MiniLM-L6-v2 when available (zero cloud calls)
    enabled_flag = os.environ.get("DOCKET_ENABLE_EMBEDDINGS") or os.environ.get("Docket_ENABLE_EMBEDDINGS", "0")
    if backend in {"local", "auto"} or enabled_flag.lower() in {"1", "true", "yes", "on"}:
        ready, _ = local_embedder.model_files_ready()
        if ready:
            vecs = local_embedder.embed_texts(
                truncated_texts,
                batch_size=32,
                use_cache=(task_type == "RETRIEVAL_QUERY"),
            )
            if vecs is not None:
                return vecs
        if backend == "local":
            model = _get_model()
            if model is not None:
                try:
                    emb = model.encode(truncated_texts, convert_to_numpy=True, normalize_embeddings=True)
                    return _l2_normalize(np.asarray(emb, dtype="float32"))
                except Exception as exc:
                    logger.warning("Local embedding generation failed: %s", type(exc).__name__)
            return None

    return None


def _lexical_similarity(query: str, text: str) -> float:
    q_terms = _content_tokens(query)
    if not q_terms:
        return 0.0
    t_terms = _content_tokens(text)
    if not t_terms:
        return 0.0
    overlap = q_terms & t_terms
    if not overlap:
        return 0.0
    min_overlap = 3 if len(q_terms) >= 6 else (2 if len(q_terms) >= 3 else 1)
    if len(overlap) < min_overlap:
        return 0.0
    return len(overlap) / max(len(q_terms), 1)


def _lexical_metadata(jurisdiction: str, sections: list[dict]) -> list[dict]:
    metadata = []
    for section in sections:
        if section.get("jurisdiction") != jurisdiction:
            continue
        title = str(section.get("title") or "").strip()
        body = str(section.get("text_clean") or section.get("text") or "").strip()
        sec_id = str(section.get("section_id") or "").strip()

        if body and title:
            body_head = body[: max(len(title) + len(sec_id) + 12, 80)].lower()
            starts_with_title = title.lower() in body_head
            starts_with_sec = bool(sec_id) and (
                body.startswith(sec_id + " ")
                or body.startswith(sec_id + ".")
                or body.startswith(sec_id + "\u2014")
            )
            text_blob = body if (starts_with_title or starts_with_sec) else f"{title}\n{body}"
        else:
            text_blob = body or title

        if not text_blob:
            continue
        metadata.append(
            {
                "node_id": section.get("node_id") or section.get("section_id"),
                "section_id": section.get("section_id") or section.get("node_id"),
                "title": section.get("title"),
                "text": text_blob,
                "jurisdiction": jurisdiction,
                "level": section.get("level", "central"),
                "act_short": section.get("act_short"),
            }
        )

    return metadata


def build_index_for_jurisdiction(
    jurisdiction: str,
    statute_sections: list[dict],
    *,
    backend: str | None = None,
) -> Path:
    """Build a per-jurisdiction FAISS index, .index_meta.json, and matching metadata sidecar."""
    FAISS_DIR.mkdir(parents=True, exist_ok=True)
    index_path = FAISS_DIR / f"{jurisdiction}.index"
    metadata_path = FAISS_DIR / f"{jurisdiction}.metadata.json"
    index_meta_path = FAISS_DIR / f"{jurisdiction}.index_meta.json"

    sections = [
        section for section in statute_sections if section.get("jurisdiction") == jurisdiction
    ]
    if not sections:
        return index_path

    metadata = _lexical_metadata(jurisdiction, sections)
    texts = [entry["text"] for entry in metadata]

    if not texts:
        with open(metadata_path, "w", encoding="utf-8") as f:
            json.dump([], f)
        return index_path

    prev_backend = os.environ.get("DOCKET_EMBEDDING_BACKEND")
    if backend is not None:
        os.environ["DOCKET_EMBEDDING_BACKEND"] = backend
    try:
        embeddings = _embed_texts(texts, task_type="RETRIEVAL_DOCUMENT")
        active_model = _active_embedding_model_name()
    finally:
        if backend is not None:
            if prev_backend is None:
                os.environ.pop("DOCKET_EMBEDDING_BACKEND", None)
            else:
                os.environ["DOCKET_EMBEDDING_BACKEND"] = prev_backend

    if embeddings is not None and faiss is not None and np is not None:
        # Validate vectors before atomic swap
        if embeddings.ndim != 2 or embeddings.shape[0] != len(metadata):
            raise ValueError(f"Embedding count mismatch for {jurisdiction}: {embeddings.shape} vs {len(metadata)}")
        if not np.all(np.isfinite(embeddings)):
            raise ValueError(f"Non-finite embedding values detected for {jurisdiction}")
        norms = np.linalg.norm(embeddings, axis=1)
        if not np.allclose(norms, 1.0, atol=1e-2):
            embeddings = _l2_normalize(embeddings)

        ordered_ids = [str(row.get("node_id") or row.get("section_id") or "") for row in metadata]
        tmp_idx = FAISS_DIR / f"{jurisdiction}.index.tmp"
        tmp_meta = FAISS_DIR / f"{jurisdiction}.metadata.json.tmp"
        tmp_imeta = FAISS_DIR / f"{jurisdiction}.index_meta.json.tmp"

        index = faiss.IndexFlatIP(embeddings.shape[1])
        index.add(embeddings)
        faiss.write_index(index, str(tmp_idx))
        with open(tmp_meta, "w", encoding="utf-8") as f:
            json.dump(metadata, f)
        with open(tmp_imeta, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "jurisdiction": jurisdiction,
                    "embedding_model": active_model,
                    "dimensions": int(embeddings.shape[1]),
                    "vector_count": int(embeddings.shape[0]),
                    "normalized": True,
                    "id_count": len(ordered_ids),
                    "first_id": ordered_ids[0] if ordered_ids else None,
                    "last_id": ordered_ids[-1] if ordered_ids else None,
                },
                f,
                indent=2,
            )
        # Atomic replacement
        os.replace(tmp_meta, metadata_path)
        os.replace(tmp_idx, index_path)
        os.replace(tmp_imeta, index_meta_path)
        _INDEX_CACHE.pop((str(FAISS_DIR.resolve()), jurisdiction), None)
        return index_path
    else:
        # Keep the metadata sidecar even when embeddings are unavailable;
        # bm25_search() provides deterministic lexical retrieval.
        index_path.touch(exist_ok=True)
        with open(metadata_path, "w", encoding="utf-8") as f:
            json.dump(metadata, f)
        return index_path


def _load_index_bundle(jurisdiction: str):
    """Load and cache (index, metadata, index_meta) keyed by directory and file mtimes."""
    if jurisdiction not in JURISDICTIONS:
        return None, [], None

    index_path = FAISS_DIR / f"{jurisdiction}.index"
    metadata_path = FAISS_DIR / f"{jurisdiction}.metadata.json"
    index_meta_path = FAISS_DIR / f"{jurisdiction}.index_meta.json"
    cache_key = (str(FAISS_DIR.resolve()), jurisdiction)

    meta_mtime = metadata_path.stat().st_mtime_ns if metadata_path.exists() else -1
    idx_mtime = index_path.stat().st_mtime_ns if index_path.exists() else -1
    idx_meta_mtime = index_meta_path.stat().st_mtime_ns if index_meta_path.exists() else -1
    cached = _INDEX_CACHE.get(cache_key)
    if cached is not None and cached[0:3] == (meta_mtime, idx_mtime, idx_meta_mtime):
        return cached[3], cached[4], cached[5]

    try:
        with metadata_path.open(encoding="utf-8") as f:
            metadata = json.load(f)
        if not isinstance(metadata, list) or any(not isinstance(row, dict) for row in metadata):
            raise ValueError("Invalid lexical metadata")
    except (FileNotFoundError, ValueError):
        try:
            metadata = _lexical_metadata(jurisdiction, load_statute_text(jurisdiction))
        except FileNotFoundError:
            return None, [], None
        _INDEX_CACHE[cache_key] = (meta_mtime, idx_mtime, idx_meta_mtime, None, metadata, None)
        return None, metadata, None

    index_meta: dict | None = None
    if index_meta_path.exists():
        try:
            with index_meta_path.open(encoding="utf-8") as f:
                loaded_meta = json.load(f)
            if isinstance(loaded_meta, dict):
                index_meta = loaded_meta
        except Exception:
            index_meta = None

    index = None
    if faiss is not None and index_path.exists() and index_path.stat().st_size > 0:
        try:
            cand = faiss.read_index(str(index_path))
            # Validate consistency against metadata & sidecar
            if cand.ntotal != len(metadata):
                logger.warning("FAISS %s count mismatch (%d vs %d metadata); falling back to BM25.", jurisdiction, cand.ntotal, len(metadata))
            elif index_meta and int(index_meta.get("dimensions") or 0) not in {0, cand.d}:
                logger.warning("FAISS %s dimension mismatch; falling back to BM25.", jurisdiction)
            else:
                index = cand
        except Exception:
            index = None

    _INDEX_CACHE[cache_key] = (meta_mtime, idx_mtime, idx_meta_mtime, index, metadata, index_meta)
    return index, metadata, index_meta


def get_faiss_status(jurisdiction: str) -> dict:
    """Return honest FAISS index readiness, model identity, vector count, and fallback reason."""
    index, metadata, index_meta = _load_index_bundle(jurisdiction)
    embed_status = local_embedder.get_embedder_status()
    if index is None or getattr(index, "ntotal", 0) == 0:
        return {
            "ready": False,
            "vectorCount": 0,
            "metadataCount": len(metadata),
            "model": (index_meta or {}).get("embedding_model") or "none",
            "dimensions": (index_meta or {}).get("dimensions") or 0,
            "reason": "FAISS index empty or missing" if not (FAISS_DIR / f"{jurisdiction}.index").exists() or (FAISS_DIR / f"{jurisdiction}.index").stat().st_size == 0 else "FAISS index failed consistency check",
        }
    active_model = _active_embedding_model_name()
    idx_model = (index_meta or {}).get("embedding_model")
    if idx_model and active_model != "none" and idx_model != active_model:
        return {
            "ready": False,
            "vectorCount": int(index.ntotal),
            "metadataCount": len(metadata),
            "model": idx_model,
            "dimensions": int(index.d),
            "reason": f"Model mismatch (index={idx_model}, active={active_model})",
        }
    if not embed_status["filesReady"] and active_model == "none":
        return {
            "ready": False,
            "vectorCount": int(index.ntotal),
            "metadataCount": len(metadata),
            "model": idx_model or "none",
            "dimensions": int(index.d),
            "reason": embed_status["reason"] or "Embedding backend disabled",
        }
    return {
        "ready": True,
        "vectorCount": int(index.ntotal),
        "metadataCount": len(metadata),
        "model": idx_model or active_model,
        "dimensions": int(index.d),
        "reason": None,
    }


def load_index_for_jurisdiction(jurisdiction: str):
    """Backward-compatible loader returning (faiss_index_or_none, metadata_list)."""
    index, metadata, _ = _load_index_bundle(jurisdiction)
    return index, metadata


def _matches_jurisdiction(item: dict, jurisdiction: str) -> bool:
    node_id = str(item.get("node_id") or "")
    return item.get("jurisdiction", jurisdiction) == jurisdiction and (
        ":" not in node_id or node_id.startswith(jurisdiction + ":")
    )


def _level_matches(item: dict, sub_jurisdiction: str | None) -> bool:
    level = item.get("level")
    if not level or not str(level).startswith("state:"):
        return True
    state_name = str(level).split(":", 1)[1].strip().lower()
    if sub_jurisdiction and sub_jurisdiction.strip().lower() != state_name:
        return False
    return True


def _get_bm25_index(jurisdiction: str, metadata: list[dict]):
    """Build and cache BM25Plus over metadata keyed by (FAISS_DIR, jurisdiction, meta_mtime)."""
    if BM25Plus is None or not metadata:
        return None, []
    metadata_path = FAISS_DIR / f"{jurisdiction}.metadata.json"
    meta_mtime = metadata_path.stat().st_mtime_ns if metadata_path.exists() else len(metadata)
    cache_key = (str(FAISS_DIR.resolve()), jurisdiction)
    cached = _BM25_CACHE.get(cache_key)
    # Also guard against monkeypatched metadata lists with same path mtime
    if cached is not None and cached[0] == meta_mtime and cached[2] is metadata:
        return cached[1], cached[2]
    corpus_tokens = [
        _tokenize_list(f"{item.get('title', '')} {item.get('text', '')}") or ["_empty_"]
        for item in metadata
    ]
    bm25 = BM25Plus(corpus_tokens)
    _BM25_CACHE[cache_key] = (meta_mtime, bm25, metadata)
    return bm25, metadata


def bm25_search(
    jurisdiction: str,
    query_text: str,
    top_k: int = 5,
    *,
    sub_jurisdiction: str | None = None,
) -> list[dict]:
    """BM25Plus lexical retrieval scoped to one jurisdiction and optional sub-jurisdiction."""
    if not query_text or jurisdiction not in JURISDICTIONS:
        return []
    _, metadata = load_index_for_jurisdiction(jurisdiction)
    if not metadata:
        return []

    q_tokens_list = _tokenize_list(query_text)
    q_terms = set(q_tokens_list)
    if not q_terms:
        return []

    min_overlap = 2 if (len(q_terms) >= 5 and len(metadata) > 20) else 1
    bm25, _ = _get_bm25_index(jurisdiction, metadata)

    ranked: list[dict] = []
    if bm25 is not None:
        scores = bm25.get_scores(q_tokens_list)
        for idx, score in enumerate(scores):
            item = metadata[idx]
            if not _matches_jurisdiction(item, jurisdiction):
                continue
            if not _level_matches(item, sub_jurisdiction):
                continue
            title_low = (item.get("title") or "").strip().lower()
            if title_low in _BOILERPLATE_TITLES:
                continue
            # BM25Plus has already tokenized this exact title/body during construction.
            # The sentinel for an empty document cannot occur in query tokens.
            t_terms = bm25.doc_freqs[idx].keys()
            if len(q_terms & t_terms) < min_overlap:
                continue
            ranked.append({**item, "score": float(score), "source": "bm25", "jurisdiction": jurisdiction})
    else:
        for item in metadata:
            if not _matches_jurisdiction(item, jurisdiction):
                continue
            if not _level_matches(item, sub_jurisdiction):
                continue
            title_low = (item.get("title") or "").strip().lower()
            if title_low in _BOILERPLATE_TITLES:
                continue
            score = _lexical_similarity(query_text, f"{item.get('title', '')} {item.get('text', '')}")
            if score <= 0:
                continue
            ranked.append({**item, "score": float(score), "source": "bm25", "jurisdiction": jurisdiction})

    ranked.sort(key=lambda hit: hit["score"], reverse=True)
    return ranked[:top_k]


def vector_search(
    jurisdiction: str,
    query_text: str,
    top_k: int = 5,
    *,
    sub_jurisdiction: str | None = None,
) -> list[dict]:
    """Dense FAISS IndexFlatIP search scoped to one jurisdiction (returns [] if unavailable)."""
    if not query_text or jurisdiction not in JURISDICTIONS:
        return []
    index, metadata, index_meta = _load_index_bundle(jurisdiction)
    if index is None or not metadata or faiss is None or np is None:
        return []

    if getattr(index, "ntotal", 0) != len(metadata) or not index_meta:
        return []
    expected_model = index_meta.get("embedding_model")
    if not expected_model or expected_model == "none" or _active_embedding_model_name() != expected_model:
        return []

    query_vector = _embed_texts([query_text], task_type="RETRIEVAL_QUERY")
    if query_vector is None:
        return []
    if hasattr(index, "d") and query_vector.shape[1] != index.d:
        return []

    fetch_k = min(max(top_k * 3, top_k), len(metadata))
    scores, indices = index.search(query_vector, fetch_k)
    results: list[dict] = []
    for score, idx in zip(scores[0], indices[0]):
        if idx < 0 or idx >= len(metadata):
            continue
        item = dict(metadata[int(idx)])
        if not _matches_jurisdiction(item, jurisdiction):
            continue
        if not _level_matches(item, sub_jurisdiction):
            continue
        title_low = (item.get("title") or "").strip().lower()
        if title_low in _BOILERPLATE_TITLES:
            continue
        item["score"] = float(score)
        item["source"] = "vector"
        item.setdefault("jurisdiction", jurisdiction)
        results.append(item)
        if len(results) >= top_k:
            break
    return results


def search(
    jurisdiction: str,
    query_text: str,
    top_k: int = 5,
    *,
    sub_jurisdiction: str | None = None,
) -> list[dict]:
    """Backward-compatible search: use dense FAISS vector_search if active, else bm25_search."""
    if not query_text or jurisdiction not in JURISDICTIONS:
        return []
    vec_hits = vector_search(
        jurisdiction, query_text, top_k=top_k, sub_jurisdiction=sub_jurisdiction
    )
    if vec_hits:
        return vec_hits
    return bm25_search(
        jurisdiction, query_text, top_k=top_k, sub_jurisdiction=sub_jurisdiction
    )
