"""
Hybrid GraphRAG retrieval (Section 3/5): combine FAISS/lexical search with
knowledge-graph traversal so every risk citation is grounded in verified
jurisdiction-isolated statutes.
"""
import re

import networkx as nx

from app.retrieval import faiss_index

_CLAUSE_TYPE_ID_ALIASES: dict[str, str] = {
    "confidentiality": "clause_type:confidentiality",
    "governing law": "clause_type:governing_law",
    "governing law (england & wales / scotland / ni)": "clause_type:governing_law",
    "data protection": "clause_type:data_protection",
    "indemnification": "clause_type:indemnification",
    "limitation of liability": "clause_type:limitation_of_liability",
    "term & termination": "clause_type:term_and_termination",
    "term and termination": "clause_type:term_and_termination",
    "termination": "clause_type:term_and_termination",
    "dispute resolution": "clause_type:dispute_resolution",
}


def normalize_clause_type_id(clause_type: str) -> str:
    """Convert display clause labels into canonical graph ClauseType node IDs."""
    raw = (clause_type or "").strip()
    if raw.startswith("clause_type:"):
        return raw
    lowered = raw.lower()
    if lowered in _CLAUSE_TYPE_ID_ALIASES:
        return _CLAUSE_TYPE_ID_ALIASES[lowered]
    slug = re.sub(r"[^a-z0-9]+", "_", lowered).strip("_")
    return f"clause_type:{slug}" if slug else "clause_type:unclassified"


def _metadata_lookup(jurisdiction: str) -> dict[str, dict]:
    _, metadata = faiss_index.load_index_for_jurisdiction(jurisdiction)
    return {
        str(item.get("node_id") or item.get("section_id")): item
        for item in metadata
        if item.get("node_id") or item.get("section_id")
    }


_BOILERPLATE_TITLES: set[str] = {
    "definitions",
    "short title",
    "interpretation",
    "the second schedule",
    "costs",
    "power to make rules",
}


def _act_applicable_to_clause(act_short: str | None, clause_text: str, node_id: str) -> bool:
    """Filter specialized statutes unless the clause text invokes their legal subject matter."""
    low = (clause_text or "").lower()
    code = (act_short or "").upper()
    if not code and ":" in node_id:
        parts = node_id.split(":")
        if len(parts) >= 2:
            code = parts[1].upper()

    if code == "ACA" and not any(t in low for t in ("arbitrat", "conciliat", "dispute resolution", "tribunal")):
        return False
    if code == "DPDP" and not any(t in low for t in ("personal data", "data protection", "data fiduciary", "data principal", "privacy")):
        return False
    if code == "ISA" and not any(t in low for t in ("stamp", "duty", "promissory", "bill of exchange")):
        return False
    if code == "CPA" and not any(t in low for t in ("consumer", "complainant", "defective", "deficiency in service", "unfair trade practice", "district commission")):
        return False
    if code in {"KRA", "KSA", "RA", "TPA"} and not any(
        t in low
        for t in (
            "tenant",
            "landlord",
            "evict",
            "rent",
            "premises",
            "lease",
            "tenancy",
            "sub-let",
            "sublet",
            "immovable",
            "mortgage",
            "stamp",
            "registration",
        )
    ):
        return False
    return True


_OFF_TOPIC_TITLE_CUES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("licence", ("licence", "certifying authority", "electronic signature", "digital signature")),
    ("certifying authority", ("certifying authority", "digital signature")),
    ("motor fuel", ("motor fuel", "fuel", "petrol", "diesel")),
    ("foreign power", ("foreign power", "national security")),
    ("blacklisting", ("ticket", "resale", "re-sale", "sporting", "cultural event")),
    ("investigatory powers", ("investigatory", "enforcer", "competition authority")),
    ("excluded contracts", ("electricity", "gas supplier", "water", "utilities")),
)


def _title_relevant_to_clause(raw_title: str | None, text_blob: str | None, clause_text: str) -> bool:
    """Suppress obviously off-domain statutory headings (e.g., CA licences, motor fuel, foreign power) unless invoked."""
    title_check = f"{raw_title or ''} {(text_blob or '')[:260]}".lower()
    clause_low = (clause_text or "").lower()
    for cue, required_clause_terms in _OFF_TOPIC_TITLE_CUES:
        if cue in title_check and not any(term in clause_low for term in required_clause_terms):
            return False
    return True


def _display_citation_title(title: str | None, act_short: str | None, section_id: str | None) -> str:
    base = (title or section_id or "Relevant statutory provision").strip()
    if act_short and section_id and act_short not in base:
        return f"{act_short} Sec. {section_id} — {base}"
    return base


def retrieve_grounding(
    graph: nx.MultiDiGraph,
    jurisdiction: str,
    clause_text: str,
    clause_type_id: str,
    top_k: int = 3,
    extra_clause_types: list[str] | None = None,
) -> list[dict]:
    """
    Walk direct graph links for canonical clause type(s), hydrate full statute text
    from the jurisdiction metadata sidecar, then merge with scoped vector/lexical search.
    """
    if graph is None:
        return []

    candidate_ids = [normalize_clause_type_id(clause_type_id)]
    for extra in extra_clause_types or []:
        norm = normalize_clause_type_id(extra)
        if norm not in candidate_ids:
            candidate_ids.append(norm)

    meta_by_id = _metadata_lookup(jurisdiction)
    graph_hits: list[dict] = []
    seen_graph_targets: set[str] = set()

    for node_id in candidate_ids:
        if node_id not in graph:
            continue
        out_edges = list(graph.out_edges(node_id, data=True))
        for _, target_id, data in out_edges:
            edge_type = data.get("type")
            if edge_type not in {"REQUIRES", "INVOKES"}:
                continue

            target_node = graph.nodes.get(target_id)
            if target_node is None:
                continue

            target_jurisdiction = target_node.get("jurisdiction") or jurisdiction
            if target_jurisdiction != jurisdiction:
                continue

            if target_id in seen_graph_targets:
                continue
            seen_graph_targets.add(target_id)

            target_attrs = target_node.get("attrs", {}) or {}
            meta_entry = meta_by_id.get(target_id, {})
            raw_title = target_node.get("title") or target_attrs.get("title") or meta_entry.get("title")
            title_low = (raw_title or "").strip().lower()
            if any(bp in title_low for bp in _BOILERPLATE_TITLES):
                continue
            act_short = target_attrs.get("act_short")
            if not _act_applicable_to_clause(act_short, clause_text, target_id):
                continue
            section_id = target_attrs.get("section_id") or target_node.get("section_id") or meta_entry.get("section_id") or target_id
            full_text = (
                meta_entry.get("text")
                or target_attrs.get("text")
                or target_node.get("text")
                or raw_title
            )
            if not _title_relevant_to_clause(raw_title, full_text, clause_text):
                continue
            # Measure relevance cleanly without the strict 3-word cutoff of search()
            q_terms = faiss_index._content_tokens(clause_text or "")
            t_terms = faiss_index._content_tokens(f"{raw_title or ''} {full_text or ''}")
            overlap_cnt = len(q_terms & t_terms)
            relevance = (overlap_cnt / max(len(q_terms), 1)) if q_terms else 0.0
            graph_hits.append(
                {
                    "node_id": target_id,
                    "section_id": section_id,
                    "act": target_attrs.get("act"),
                    "act_short": act_short,
                    "title": _display_citation_title(raw_title, act_short, section_id),
                    "text": full_text,
                    "jurisdiction": target_jurisdiction,
                    "score": 1.0,
                    "_relevance": float(relevance),
                    "_overlap": overlap_cnt,
                    "source": "graph",
                    "edge_type": edge_type,
                }
            )

    # For large candidate buckets (> 4), retain only links sharing substantive lexical signal,
    # or explicitly keep targeted statutory matches when no spurious bucket flood occurs.
    if len(graph_hits) > 4:
        strong = [h for h in graph_hits if h.get("_overlap", 0) >= 1]
        graph_hits = strong

    vector_hits: list[dict] = []
    try:
        raw_vec_hits = faiss_index.search(jurisdiction, clause_text, top_k=top_k * 2)
        vector_hits = [
            h
            for h in raw_vec_hits
            if _act_applicable_to_clause(h.get("act_short"), clause_text, str(h.get("node_id") or ""))
            and _title_relevant_to_clause(h.get("title"), h.get("text"), clause_text)
        ][:top_k]
    except (NotImplementedError, AttributeError):
        vector_hits = []
    except Exception:
        vector_hits = []

    normalized_vector_hits: list[dict] = []
    for hit in vector_hits:
        item = dict(hit)
        if "node_id" not in item and "section_id" in item:
            item["node_id"] = item["section_id"]
        item.setdefault("jurisdiction", jurisdiction)
        item.setdefault("source", "vector")
        item.setdefault("score", 0.0)
        item["_relevance"] = float(item["score"])
        normalized_vector_hits.append(item)

    combined: dict[str, dict] = {}
    for hit in graph_hits + normalized_vector_hits:
        key = hit.get("node_id") or hit.get("section_id") or hit.get("id")
        if not key:
            continue
        existing = combined.get(key)
        if existing is None:
            combined[key] = hit
            continue
        if hit.get("source") == "graph" and existing.get("source") != "graph":
            combined[key] = hit
        elif hit.get("source") == "graph" and existing.get("source") == "graph":
            if hit.get("_relevance", 0.0) > existing.get("_relevance", 0.0):
                combined[key] = hit

    ranked = sorted(
        combined.values(),
        key=lambda item: (
            0 if item.get("source") == "graph" else 1,
            -float(item.get("_relevance") or 0.0),
            -float(item.get("score") or 0.0),
        ),
    )

    cleaned: list[dict] = []
    for item in ranked[:top_k]:
        out = dict(item)
        out.pop("_relevance", None)
        out.pop("_overlap", None)
        cleaned.append(out)
    return cleaned


def retrieve_vector_only(jurisdiction: str, clause_text: str, top_k: int = 3) -> list[dict]:
    """Vector-only baseline, used by the ablation test (Section 6)."""
    return faiss_index.search(jurisdiction, clause_text, top_k=top_k)
