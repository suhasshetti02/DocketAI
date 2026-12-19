"""
Per-jurisdiction FAISS retrieval (Section 4/5). One index per jurisdiction,
never one merged index with metadata filtering — same isolation-by-
construction reasoning as the graph layer.
"""
import importlib
import json
import os
from pathlib import Path

try:
    import faiss  # type: ignore
except Exception:  # pragma: no cover - optional dependency in local fallback mode
    faiss = None

try:
    import numpy as np  # type: ignore
except Exception:  # pragma: no cover - fallback mode does not require it
    np = None

SentenceTransformer = None

from app.config import FAISS_DIR, JURISDICTIONS, SENTENCE_EMBEDDING_MODEL
from app.graph.build_static_graph import load_statute_text

_MODEL_CACHE: dict[str, SentenceTransformer] = {}


def _get_model():
    global SentenceTransformer
    if os.environ.get("Docket_ENABLE_EMBEDDINGS", "0").lower() not in {"1", "true", "yes", "on"}:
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
            model = SentenceTransformer(SENTENCE_EMBEDDING_MODEL)
            _MODEL_CACHE[SENTENCE_EMBEDDING_MODEL] = model
        return model
    except Exception:
        return None


import re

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
    # Require stronger domain overlap so generic words do not trigger spurious statute hits
    min_overlap = 3 if len(q_terms) >= 6 else (2 if len(q_terms) >= 3 else 1)
    if len(overlap) < min_overlap:
        return 0.0
    return len(overlap) / max(len(q_terms), 1)


def _lexical_metadata(jurisdiction: str, sections: list[dict]) -> list[dict]:
    metadata = []
    for section in sections:
        if section.get("jurisdiction") != jurisdiction:
            continue
        text_blob = " ".join(
            [
                str(section.get("title", "")),
                str(section.get("text", "")),
                str(section.get("text_clean", "")),
            ]
        ).strip()
        if not text_blob:
            continue
        metadata.append(
            {
                "node_id": section.get("node_id") or section.get("section_id"),
                "section_id": section.get("section_id") or section.get("node_id"),
                "title": section.get("title"),
                "text": text_blob,
                "jurisdiction": jurisdiction,
            }
        )

    return metadata


def build_index_for_jurisdiction(jurisdiction: str, statute_sections: list[dict]) -> Path:
    """Build a per-jurisdiction FAISS index and a matching metadata sidecar."""
    FAISS_DIR.mkdir(parents=True, exist_ok=True)
    index_path = FAISS_DIR / f"{jurisdiction}.index"
    metadata_path = FAISS_DIR / f"{jurisdiction}.metadata.json"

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

    model = _get_model()
    if model is not None and faiss is not None and np is not None:
        embeddings = model.encode(texts, convert_to_numpy=True, normalize_embeddings=True)
        embeddings = np.asarray(embeddings, dtype="float32")
        index = faiss.IndexFlatIP(embeddings.shape[1])
        index.add(embeddings)
        faiss.write_index(index, str(index_path))
    else:
        # Keep the metadata sidecar even when the embedding model is unavailable;
        # the search function can still do a deterministic lexical fallback.
        index_path.touch(exist_ok=True)

    with open(metadata_path, "w", encoding="utf-8") as f:
        json.dump(metadata, f)

    return index_path


_INDEX_CACHE: dict[tuple[str, str], tuple[int, int, object, list[dict]]] = {}


def load_index_for_jurisdiction(jurisdiction: str):
    """Load and cache the index and metadata for one jurisdiction keyed by directory and mtime."""
    if jurisdiction not in JURISDICTIONS:
        return None, []

    index_path = FAISS_DIR / f"{jurisdiction}.index"
    metadata_path = FAISS_DIR / f"{jurisdiction}.metadata.json"
    cache_key = (str(FAISS_DIR.resolve()), jurisdiction)

    meta_mtime = metadata_path.stat().st_mtime_ns if metadata_path.exists() else -1
    idx_mtime = index_path.stat().st_mtime_ns if index_path.exists() else -1
    cached = _INDEX_CACHE.get(cache_key)
    if cached is not None and cached[0:2] == (meta_mtime, idx_mtime):
        return cached[2], cached[3]

    try:
        with metadata_path.open(encoding="utf-8") as f:
            metadata = json.load(f)
        if not isinstance(metadata, list) or any(not isinstance(row, dict) for row in metadata):
            raise ValueError("Invalid lexical metadata")
    except (FileNotFoundError, ValueError):
        try:
            metadata = _lexical_metadata(jurisdiction, load_statute_text(jurisdiction))
        except FileNotFoundError:
            return None, []
        _INDEX_CACHE[cache_key] = (meta_mtime, idx_mtime, None, metadata)
        return None, metadata

    if faiss is None:
        _INDEX_CACHE[cache_key] = (meta_mtime, idx_mtime, None, metadata)
        return None, metadata

    try:
        index = faiss.read_index(str(index_path))
    except Exception:
        index = None

    _INDEX_CACHE[cache_key] = (meta_mtime, idx_mtime, index, metadata)
    return index, metadata


def _matches_jurisdiction(item: dict, jurisdiction: str) -> bool:
    node_id = str(item.get("node_id") or "")
    return item.get("jurisdiction", jurisdiction) == jurisdiction and (
        ":" not in node_id or node_id.startswith(jurisdiction + ":")
    )


def search(jurisdiction: str, query_text: str, top_k: int = 5) -> list[dict]:
    """Embed the query and return the top-k matches for this jurisdiction."""
    if not query_text or jurisdiction not in JURISDICTIONS:
        return []

    index, metadata = load_index_for_jurisdiction(jurisdiction)
    if not metadata:
        return []

    model = _get_model()
    if model is not None and index is not None and faiss is not None and np is not None:
        query_vector = model.encode([query_text], convert_to_numpy=True, normalize_embeddings=True)
        query_vector = np.asarray(query_vector, dtype="float32")
        k = min(top_k, len(metadata))
        scores, indices = index.search(query_vector, k)
        results = []
        for score, idx in zip(scores[0], indices[0]):
            if idx < 0 or idx >= len(metadata):
                continue
            item = dict(metadata[int(idx)])
            if not _matches_jurisdiction(item, jurisdiction):
                continue
            item["score"] = float(score)
            item.setdefault("jurisdiction", jurisdiction)
            results.append(item)
        return results

    ranked = []
    for item in metadata:
        if not _matches_jurisdiction(item, jurisdiction):
            continue
        title_low = (item.get("title") or "").lower()
        if title_low in {"definitions", "short title", "interpretation", "the second schedule", "costs"}:
            continue
        blob = f"{item.get('title', '')} {item.get('text', '')}"
        score = _lexical_similarity(query_text, blob)
        if score < 0.38:
            continue
        ranked.append({**item, "score": float(score), "jurisdiction": jurisdiction})
    ranked.sort(key=lambda hit: hit["score"], reverse=True)
    return ranked[:top_k]
