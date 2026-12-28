"""Check local inputs without issuing model requests or rebuilding indexes on disk."""
from functools import lru_cache
from time import monotonic

from app import config
from app.graph.build_dynamic_graph import load_static_subgraph
from app.graph.build_static_graph import load_statute_text
from app.retrieval import faiss_index as retrieval
from app.scoring.missing_clause_checker import load_checklist
from app.drafting.clause_bank import load_clause_bank
from app.llm.gemini_client import has_gemini_key
from app.demo_policy import is_public_demo
from app.evaluator_auth import is_evaluator_configured
from app.provider_policy import cloud_available


def available(check):
    try:
        return bool(check())
    except Exception:
        return False


def retrieval_status(region):
    index, metadata, meta = retrieval._load_index_bundle(region)
    if not metadata or not all(retrieval._matches_jurisdiction(row, region) and row.get("text") for row in metadata):
        return False, False, False
    lexical = retrieval._get_bm25_index(region, metadata)[0] is not None
    model = retrieval._active_embedding_model_name()
    dense_available = bool(
        index is not None
        and index.ntotal == len(metadata)
        and meta
        and model != "none"
        and meta.get("embedding_model") == model
    )
    dense_loaded = bool(dense_available and retrieval._MODEL_CACHE.get(model) is not None)
    return lexical, dense_available, dense_loaded


@lru_cache(maxsize=1)
def local_status(interval):
    regions = {}
    for region in config.JURISDICTIONS:
        corpus = available(lambda: load_statute_text(region))
        graph = available(lambda: load_static_subgraph(region))
        try:
            lexical, dense_available, dense_loaded = retrieval_status(region)
        except Exception:
            lexical = dense_available = dense_loaded = False
        domains = {domain: available(lambda: load_checklist(region, domain) and load_clause_bank(region, domain))
                   for domain in config.SUPPORTED_COMBOS[region]}
        regions[region] = dict(
            corpus=corpus,
            graph=graph,
            bm25=lexical,
            dense=dense_available,
            denseAvailable=dense_available,
            denseLoaded=dense_loaded,
            domains=domains,
            ready=corpus and graph and lexical and all(domains.values()),
        )
    return regions


def capabilities():
    regions = local_status(int(monotonic() // 60))
    configured = has_gemini_key()
    return dict(status="ok", ready=all(r["ready"] for r in regions.values()), regions=regions,
                processingMode="local", publicDemo=is_public_demo(),
                evaluatorConfigured=is_evaluator_configured(),
                cloudAvailable=cloud_available() and configured,
                providerConfigured=configured, providerVerified=False, providerStatus="unverified")
