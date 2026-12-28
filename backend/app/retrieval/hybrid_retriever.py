"""
Weighted Reciprocal Rank Fusion (RRF) Hybrid GraphRAG retrieval:
combines Graph traversal (REQUIRES/INVOKES), BM25Plus lexical search, and
dense FAISS vector search with strict jurisdiction, sub-jurisdiction,
Act-applicability, and topical title filtering.
"""
import re
import json
from functools import lru_cache
from app.config import STATUTES_DIR

import networkx as nx

try:
    from rank_bm25 import BM25Plus  # type: ignore
except Exception:  # pragma: no cover
    BM25Plus = None

from app.retrieval import faiss_index

RRF_K = 60
RRF_WEIGHT_GRAPH = 0.45
RRF_WEIGHT_BM25 = 1.0
RRF_WEIGHT_VECTOR = 1.15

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
    "termination & notice period": "clause_type:termination_notice_period",
    "dispute resolution": "clause_type:dispute_resolution",
    "payment terms": "clause_type:payment_terms",
    "security deposit": "clause_type:security_deposit",
    "deposit protection scheme reference": "clause_type:deposit_protection_scheme_reference",
    "repairing obligations": "clause_type:repairing_obligations",
    "maintenance responsibility": "clause_type:repairing_obligations",
    "rent amount & due date": "clause_type:rent_amount_due_date",
}

_BOILERPLATE_TITLES: set[str] = {
    "definitions",
    "short title",
    "interpretation",
    "the second schedule",
    "costs",
    "power to make rules",
}

_OFF_TOPIC_TITLE_CUES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("licence", ("licence", "certifying authority", "electronic signature", "digital signature")),
    ("certifying authority", ("certifying authority", "digital signature")),
    ("motor fuel", ("motor fuel", "fuel", "petrol", "diesel")),
    ("foreign power", ("foreign power", "national security")),
    ("blacklisting", ("ticket", "resale", "re-sale", "sporting", "cultural event")),
    ("investigatory powers", ("investigatory", "enforcer", "competition authority")),
    ("excluded contracts", ("electricity", "gas supplier", "water", "utilities")),
    ("criminal act", ("criminal", "crime", "offence", "offense", "felony")),
    ("non-liability of employer", ("employer", "employment", "criminal", "agent")),
    ("acting in good faith", ("good faith", "agent", "principal")),
    ("agent's authority", ("agent", "principal", "power of attorney")),
    ("computer source documents", ("tamper", "conceal", "destroy source code", "alter source code")),
    ("tampering with computer", ("tamper", "conceal", "hack", "unauthorized access")),
    ("adr provider", ("adr", "alternative dispute resolution", "redress scheme", "ombudsman")),
    ("exempt redress", ("redress scheme", "adr", "ombudsman")),
    ("ratification", ("ratif", "ratification", "without authority", "on behalf of another")),
    ("unauthorized act", ("ratif", "unauthorized act", "on behalf of another")),
)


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


@lru_cache(maxsize=2)
def _source_records(jurisdiction, snapshot):
    """Read original sections, never normalized search text or draft templates."""
    manifest, *files = (path for path, _ in snapshot)
    try:
        sources = {m["file"]: m for m in json.loads(manifest.read_text(encoding="utf8"))["files"]}
    except (OSError, ValueError, KeyError):
        sources = {}
    records = {}
    for path in files:
        try:
            sections = json.loads(path.read_text(encoding="utf8"))
        except (OSError, ValueError):
            continue
        for row in sections:
            key = row.get("node_id", "")
            if (row.get("jurisdiction") != jurisdiction or not key.startswith(jurisdiction + ":")
                    or row.get("status", "in_force") != "in_force"
                    or row.get("oversized") or not row.get("text")):
                continue
            if key in records:
                records[key] = None  # ambiguous identity
                continue
            meta = sources.get(row.get("source_file"), {})
            records[key] = {
                "node_id": key, "jurisdiction": jurisdiction, "text": row["text"],
                "title": _display_citation_title(row.get("title"), row.get("act_short"), row.get("section_id")),
                "act": row.get("act"), "section_id": row.get("section_id"),
                "source_url": row.get("source_url") or meta.get("source_url"),
                "version": {k: row.get(k) or meta.get(k) for k in
                            ("year", "status", "version", "date_downloaded", "processed_on", "sha256")
                            if row.get(k) or meta.get(k)},
            }
    return records


def statute_records(jurisdiction):
    if jurisdiction not in {"india", "uk"}:
        return {}
    files = [STATUTES_DIR / f"sources_{jurisdiction}.json",
             *sorted((STATUTES_DIR / jurisdiction).glob("*.json"))]
    return _source_records(jurisdiction, tuple(
        (p, p.stat().st_mtime_ns if p.is_file() else None) for p in files
    ))


def source_hits(hits, records, jurisdiction):
    for hit in hits:
        record = records.get(hit.get("node_id"))
        if record and hit.get("jurisdiction", jurisdiction) == jurisdiction:
            yield {**hit, **record}


def _metadata_lookup(jurisdiction: str) -> dict[str, dict]:
    _, metadata = faiss_index.load_index_for_jurisdiction(jurisdiction)
    return {
        str(item.get("node_id") or item.get("section_id")): item
        for item in metadata
        if item.get("node_id") or item.get("section_id")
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
            "tenant", "landlord", "evict", "rent", "premises", "lease",
            "tenancy", "sub-let", "sublet", "immovable", "mortgage",
            "stamp", "registration",
        )
    ):
        return False
    return True


def _title_relevant_to_clause(raw_title: str | None, text_blob: str | None, clause_text: str) -> bool:
    """Suppress obviously off-domain statutory headings unless explicitly invoked."""
    title_check = f"{raw_title or ''} {(text_blob or '')[:260]}".lower()
    clause_low = (clause_text or "").lower()
    for cue, required_clause_terms in _OFF_TOPIC_TITLE_CUES:
        if cue in title_check and not any(term in clause_low for term in required_clause_terms):
            return False
    return True


def _level_applicable(level: str | None, sub_jurisdiction: str | None) -> bool:
    """Prevent state-specific statutes (e.g., Karnataka Rent/Stamp) from applying to other states."""
    if not level or not str(level).startswith("state:"):
        return True
    state_name = str(level).split(":", 1)[1].strip().lower()
    if sub_jurisdiction and sub_jurisdiction.strip().lower() != state_name:
        return False
    return True


def _display_citation_title(title: str | None, act_short: str | None, section_id: str | None) -> str:
    base = (title or section_id or "Relevant statutory provision").strip()
    if act_short and section_id and act_short not in base:
        return f"{act_short} Sec. {section_id} — {base}"
    return base


def _collect_graph_hits(
    graph: nx.MultiDiGraph | None,
    jurisdiction: str,
    clause_text: str,
    clause_type_id: str,
    *,
    extra_clause_types: list[str] | None = None,
    sub_jurisdiction: str | None = None,
) -> list[dict]:
    """Traverse direct REQUIRES/INVOKES edges and rank internally via BM25/token relevance."""
    if graph is None:
        return []

    candidate_ids = [normalize_clause_type_id(clause_type_id)]
    for extra in extra_clause_types or []:
        norm = normalize_clause_type_id(extra)
        if norm not in candidate_ids:
            candidate_ids.append(norm)

    meta_by_id = _metadata_lookup(jurisdiction)
    q_terms = faiss_index._content_tokens(clause_text or "")
    raw_hits: list[dict] = []
    seen_targets: set[str] = set()

    for node_id in candidate_ids:
        if node_id not in graph:
            continue
        for _, target_id, data in graph.out_edges(node_id, data=True):
            edge_type = data.get("type")
            if edge_type not in {"REQUIRES", "INVOKES"}:
                continue

            target_node = graph.nodes.get(target_id)
            if target_node is None:
                continue

            target_jurisdiction = target_node.get("jurisdiction") or jurisdiction
            if target_jurisdiction != jurisdiction:
                continue
            if target_id in seen_targets:
                continue
            seen_targets.add(target_id)

            target_attrs = target_node.get("attrs", {}) or {}
            meta_entry = meta_by_id.get(target_id, {})
            level = target_attrs.get("level") or meta_entry.get("level")
            if not _level_applicable(level, sub_jurisdiction):
                continue

            raw_title = target_node.get("title") or target_attrs.get("title") or meta_entry.get("title")
            title_low = (raw_title or "").strip().lower()
            if any(bp in title_low for bp in _BOILERPLATE_TITLES):
                continue

            act_short = target_attrs.get("act_short") or meta_entry.get("act_short")
            if not _act_applicable_to_clause(act_short, clause_text, target_id):
                continue

            section_id = (
                target_attrs.get("section_id")
                or target_node.get("section_id")
                or meta_entry.get("section_id")
                or target_id
            )
            full_text = (
                meta_entry.get("text")
                or target_attrs.get("text")
                or target_node.get("text")
                or raw_title
            )
            if not _title_relevant_to_clause(raw_title, full_text, clause_text):
                continue

            t_terms = faiss_index._content_tokens(f"{raw_title or ''} {full_text or ''}")
            overlap_cnt = len(q_terms & t_terms)
            tok_rel = (overlap_cnt / max(len(q_terms), 1)) if q_terms else 0.0
            raw_hits.append(
                {
                    "node_id": target_id,
                    "section_id": section_id,
                    "act": target_attrs.get("act"),
                    "act_short": act_short,
                    "level": level or "central",
                    "title": _display_citation_title(raw_title, act_short, section_id),
                    "text": full_text,
                    "jurisdiction": target_jurisdiction,
                    "source": "graph",
                    "edge_type": edge_type,
                    "_overlap": overlap_cnt,
                    "_tok_rel": float(tok_rel),
                }
            )

    if len(raw_hits) > 4:
        strong = [h for h in raw_hits if h.get("_overlap", 0) >= 1]
        raw_hits = strong

    if not raw_hits:
        return []

    # Rank graph hits internally using BM25Plus over the candidate pool + token overlap
    q_list = faiss_index._tokenize_list(clause_text or "")
    if BM25Plus is not None and len(raw_hits) > 1 and q_list:
        docs = [
            faiss_index._tokenize_list(f"{h.get('title', '')} {h.get('text', '')}") or ["_empty_"]
            for h in raw_hits
        ]
        scores = BM25Plus(docs).get_scores(q_list)
        for h, s in zip(raw_hits, scores):
            h["_bm25"] = float(s)
    else:
        for h in raw_hits:
            h["_bm25"] = float(h.get("_tok_rel", 0.0))

    raw_hits.sort(
        key=lambda item: (-float(item.get("_bm25", 0.0)), -float(item.get("_tok_rel", 0.0))),
    )
    for h in raw_hits:
        h["score"] = round(float(h.get("_bm25", 0.0)), 5)
    return raw_hits


def _filter_search_hits(
    hits: list[dict],
    jurisdiction: str,
    clause_text: str,
    *,
    sub_jurisdiction: str | None = None,
    source_name: str,
) -> list[dict]:
    filtered: list[dict] = []
    for raw in hits:
        item = dict(raw)
        if "node_id" not in item and "section_id" in item:
            item["node_id"] = item["section_id"]
        nid = str(item.get("node_id") or "")
        if item.get("jurisdiction", jurisdiction) != jurisdiction or (":" in nid and not nid.startswith(jurisdiction + ":")):
            continue
        if not _level_applicable(item.get("level"), sub_jurisdiction):
            continue
        title_low = (item.get("title") or "").strip().lower()
        if any(bp in title_low for bp in _BOILERPLATE_TITLES):
            continue
        if not _act_applicable_to_clause(item.get("act_short"), clause_text, nid):
            continue
        if not _title_relevant_to_clause(item.get("title"), item.get("text"), clause_text):
            continue
        item.setdefault("jurisdiction", jurisdiction)
        item["source"] = source_name
        filtered.append(item)
    return filtered


def retrieve_grounding(
    graph: nx.MultiDiGraph,
    jurisdiction: str,
    clause_text: str,
    clause_type_id: str,
    top_k: int = 3,
    extra_clause_types: list[str] | None = None,
    sub_jurisdiction: str | None = None,
    *, semantics=None, domain=None,
) -> list[dict]:
    """Lexical anchor with bounded, context-weighted reciprocal rank fusion."""
    try:
        graph_hits = _collect_graph_hits(
            graph, jurisdiction, clause_text, clause_type_id,
            extra_clause_types=extra_clause_types, sub_jurisdiction=sub_jurisdiction,
        ) if graph is not None else []
    except (OSError, ValueError, KeyError, nx.NetworkXException):
        graph_hits = []

    try:
        raw_bm25 = faiss_index.bm25_search(
            jurisdiction, clause_text, top_k=top_k * 3, sub_jurisdiction=sub_jurisdiction
        )
        bm25_hits = _filter_search_hits(
            raw_bm25, jurisdiction, clause_text, sub_jurisdiction=sub_jurisdiction, source_name="bm25"
        )
    except Exception:
        bm25_hits = []

    try:
        raw_vec = faiss_index.vector_search(
            jurisdiction, clause_text, top_k=top_k * 3, sub_jurisdiction=sub_jurisdiction
        )
        vector_hits = _filter_search_hits(
            raw_vec, jurisdiction, clause_text, sub_jurisdiction=sub_jurisdiction, source_name="vector"
        )
    except Exception:
        vector_hits = []

    fused: dict[str, dict] = {}
    ranks: dict[str, dict[str, int | None]] = {}
    scores_rrf: dict[str, float] = {}
    streams_seen: dict[str, list[str]] = {}

    def _register(hit_list: list[dict], stream: str, weight: float) -> None:
        for rank_idx, hit in enumerate(hit_list, start=1):
            key = str(hit.get("node_id") or hit.get("section_id") or hit.get("id") or "")
            if not key:
                continue
            if key not in fused:
                fused[key] = dict(hit)
                ranks[key] = {"graphRank": None, "bm25Rank": None, "vectorRank": None}
                scores_rrf[key] = 0.0
                streams_seen[key] = []
            elif stream == "graph":
                # Prefer rich graph display title & edge metadata
                existing = fused[key]
                existing["title"] = hit.get("title") or existing.get("title")
                existing["edge_type"] = hit.get("edge_type") or existing.get("edge_type")
                if not existing.get("text") and hit.get("text"):
                    existing["text"] = hit["text"]

            rank_key = f"{stream}Rank"
            if ranks[key][rank_key] is None:
                ranks[key][rank_key] = rank_idx
                scores_rrf[key] += weight / (RRF_K + rank_idx)
                streams_seen[key].append(stream)

    _register(graph_hits, "graph", RRF_WEIGHT_GRAPH)
    _register(bm25_hits, "bm25", RRF_WEIGHT_BM25)
    _register(vector_hits, "vector", RRF_WEIGHT_VECTOR)

    query = faiss_index._content_tokens(clause_text)
    obligations = getattr(semantics, "obligations", [])
    roles = {o.actor.replace("_", " ") for o in obligations if o.actor != "unknown"}
    actions = {word for o in obligations for word in o.action.split("_") if len(word) > 3}
    negated = any(o.is_negated for o in obligations) or bool(re.search(r"\b(?:not|never|cannot)\b", clause_text, re.I))
    qualified = bool(getattr(semantics, "exceptions", []) or re.search(r"\b(?:except|unless)\b", clause_text, re.I))
    reasons = {}
    for key, hit in fused.items():
        ranks_for_hit = ranks[key]
        lexical = ranks_for_hit["bm25Rank"]
        title = (hit.get("title") or "").lower()
        passage = title + " " + (hit.get("text") or "")[:750].lower()
        matches = sorted(query & faiss_index._content_tokens(title))
        signals = []
        boost = min(3, len(matches)) * .04
        if matches:
            signals.append("Title matches " + ", ".join(matches[:4]))
        for label, match in (
            ("Party", any(role in passage for role in roles)),
            ("Action", any(action in passage for action in actions)),
            ("Contract family", domain == "rental_tenancy" and any(t in passage for t in ("landlord", "tenant", "tenancy"))),
            ("Negation", negated and bool(re.search(r"\b(?:not|cannot|prohibited)\b", passage))),
            ("Exception", qualified and bool(re.search(r"\b(?:unless|except|subject to)\b", passage))),
        ):
            if match:
                boost += .035
                signals.append(label)
        if ranks_for_hit["graphRank"]:
            signals.append("Clause mapping · " + str(hit.get("edge_type") or clause_type_id))
        if lexical:
            # k=60 alone makes neighboring lexical ranks nearly indistinguishable.
            # Give the leading scoped lexical result priority over generic graph links.
            scores_rrf[key] += (1 + boost) / (30 * lexical)
            if lexical == 1:
                signals.insert(0, "Leading scoped BM25 result")
        elif ranks_for_hit["graphRank"]:
            scores_rrf[key] *= .5 + boost
        reasons[key] = signals
    ordered_keys = sorted(fused, key=lambda key: (ranks[key]["bm25Rank"] != 1, -scores_rrf[key], key))

    cleaned: list[dict] = []
    for key in ordered_keys[:top_k]:
        out = dict(fused[key])
        rrf_val = round(scores_rrf[key], 5)
        out["score"] = rrf_val
        streams = streams_seen[key]
        out["source"] = "hybrid" if len(streams) > 1 else streams[0]
        out["retrieval_signals"] = {
            **ranks[key],
            "rrfScore": rrf_val,
            "rankingReasons": reasons[key],
        }
        amendment_notices: list[dict] = []
        if graph is not None and key in graph:
            for _, target_id, edata in graph.out_edges(key, data=True):
                if edata.get("type") != "AMENDED_BY":
                    continue
                target_node = graph.nodes.get(target_id) or {}
                if target_node.get("jurisdiction") and target_node.get("jurisdiction") != jurisdiction:
                    continue
                t_attrs = target_node.get("attrs", {}) or {}
                amendment_notices.append(
                    {
                        "targetNodeId": target_id,
                        "targetTitle": _display_citation_title(
                            t_attrs.get("title") or target_node.get("title"),
                            t_attrs.get("act_short"),
                            t_attrs.get("section_id"),
                        ),
                        "reason": edata.get("reason") or "Amended or supplemented by subsequent statute.",
                    }
                )
        if amendment_notices:
            out["amendment_notices"] = amendment_notices
        out.pop("_overlap", None)
        out.pop("_tok_rel", None)
        out.pop("_bm25", None)
        cleaned.append(out)
    return cleaned


def retrieve_bm25_only(
    jurisdiction: str,
    clause_text: str,
    top_k: int = 3,
    sub_jurisdiction: str | None = None,
) -> list[dict]:
    """BM25-only retrieval baseline with shared jurisdiction/topic guards."""
    raw = faiss_index.bm25_search(
        jurisdiction, clause_text, top_k=top_k * 2, sub_jurisdiction=sub_jurisdiction
    )
    return _filter_search_hits(
        raw, jurisdiction, clause_text, sub_jurisdiction=sub_jurisdiction, source_name="bm25"
    )[:top_k]


def retrieve_vector_only(
    jurisdiction: str,
    clause_text: str,
    top_k: int = 3,
    sub_jurisdiction: str | None = None,
) -> list[dict]:
    """Vector-only FAISS retrieval baseline with shared jurisdiction/topic guards."""
    raw = faiss_index.vector_search(
        jurisdiction, clause_text, top_k=top_k * 2, sub_jurisdiction=sub_jurisdiction
    )
    return _filter_search_hits(
        raw, jurisdiction, clause_text, sub_jurisdiction=sub_jurisdiction, source_name="vector"
    )[:top_k]


def retrieve_graph_only(
    graph: nx.MultiDiGraph,
    jurisdiction: str,
    clause_text: str,
    clause_type_id: str,
    top_k: int = 3,
    extra_clause_types: list[str] | None = None,
    sub_jurisdiction: str | None = None,
) -> list[dict]:
    """Graph-only traversal baseline with shared jurisdiction/topic guards."""
    hits = _collect_graph_hits(
        graph,
        jurisdiction,
        clause_text,
        clause_type_id,
        extra_clause_types=extra_clause_types,
        sub_jurisdiction=sub_jurisdiction,
    )
    cleaned: list[dict] = []
    for h in hits[:top_k]:
        out = dict(h)
        out.pop("_overlap", None)
        out.pop("_tok_rel", None)
        out.pop("_bm25", None)
        cleaned.append(out)
    return cleaned
