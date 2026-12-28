"""
Pipeline orchestration (Section 3): shared Stage 1b–5 sequence used by both
/api/check and /api/draft, upgraded with Phase 3 neuro-symbolic extraction,
symbolic statutory rules, and dynamic contract knowledge graph export.
"""
import os
import re
import time
from collections import OrderedDict
from dataclasses import dataclass, field

from app.classification.clause_classifier import ClauseClassifier
from app.classification.deal_type_classifier import _fallback_domain
from app.classification.jurisdiction_detector import (
    detect_jurisdiction_from_text,
    detect_sub_jurisdiction,
)
from app.classification.lifecycle_tagger import tag_lifecycle_stage
from app.classification.semantic_extractor import extract_all_semantics
from app.config import (
    canonical_domain,
    canonical_jurisdiction,
    canonical_party_role,
    is_supported,
)
from app.graph.build_dynamic_graph import (
    build_contract_knowledge_graph,
    commit_conflict_edges,
    export_contract_graph_payload,
    load_static_subgraph,
    merge_contract_clauses,
)
from app.graph.contradiction_detector import detect_cross_clause_contradictions
from app import limits
from app.ingestion.parser import DocumentExtractionError, validate_extracted_text
from app.ingestion.segmenter import segment_into_clauses
from app.retrieval import faiss_index, local_embedder
from app.retrieval.hybrid_retriever import retrieve_grounding, source_hits, statute_records
from app.scoring.evidence_verifier import verify_evidence
from app.scoring.missing_clause_checker import (
    analyze_checklist_coverage,
    find_missing_clauses,
)
from app.scoring.risk_scorer import (
    generate_plain_english_explanation,
    score_clause_risks,
)
from app.scoring.role_adapter import apply_role_perspective


@dataclass
class PipelineResult:
    jurisdiction: str
    domain: str
    flags: list
    missing_clauses: list[str]
    checklist_details: dict = field(default_factory=dict)
    extracted_text: str = ""
    classification_method: str = "deterministic_neuro_symbolic"
    warnings: list[dict] = field(default_factory=list)
    detected_sub_jurisdiction: str | None = None
    clauses_reviewed: int | None = None
    contract_graph: dict = field(default_factory=lambda: {"nodes": [], "edges": []})
    extracted_semantics: list[dict] = field(default_factory=list)
    conflicts: list[dict] = field(default_factory=list)
    party_role: str = "neutral"
    clauses: list[dict] = field(default_factory=list)
    execution_trace: dict = field(default_factory=dict)


_classifier = ClauseClassifier()

_INDIA_SUB_JURISDICTIONS = {"karnataka", "maharashtra", "delhi", "tamil_nadu"}


def _build_doc_context(classified: list, domain: str) -> dict:
    """Compute document-level cap references, confidentiality framework, and standalone-NDA status."""
    capped_sections: dict[str, dict] = {}
    conf_flags = {
        "is_mutual": False,
        "has_public": False,
        "has_independent": False,
        "has_prior_known": False,
        "has_third_party": False,
        "has_legal_required": False,
        "has_survival": False,
    }
    has_service_clause = False
    has_conf_clause = False

    for c in classified:
        t_low = (c.text or "").lower()
        h_low = (c.heading or "").lower()
        labels = set(c.clause_types or [c.clause_type])

        if "Confidentiality" in labels:
            has_conf_clause = True
        if labels & {"Scope of Services", "Payment Terms"}:
            has_service_clause = True

        # Mutual / carve-out framework signals across the entire agreement
        if any(k in t_low for k in ("both parties", "either party", "each recipient", "each party")):
            conf_flags["is_mutual"] = True
        if any(k in t_low for k in ("public without breach", "public domain", "already publicly available")) and "even public information" not in t_low and "including information already publicly available" not in t_low:
            conf_flags["has_public"] = True
        if any(k in t_low for k in ("developed independently", "independently developed")) and "treat even public" not in t_low:
            conf_flags["has_independent"] = True
        if any(k in t_low for k in ("already known", "previously known", "prior knowledge")):
            conf_flags["has_prior_known"] = True
        if any(k in t_low for k in ("lawfully obtained from a third party", "third-party")):
            conf_flags["has_third_party"] = True
        if any(k in t_low for k in ("required by law", "compelled by law")):
            conf_flags["has_legal_required"] = True
        if re.search(r"\bsurvive(?:s)?\s+(?:termination|expiry)\s+for\s+\w+\s+(?:years?|months?)", t_low):
            conf_flags["has_survival"] = True

        # Track explicit capped liability sections by original section number
        if any(k in t_low for k in ("limited to", "capped at", "shall not exceed", "maximum aggregate liability")):
            sec_m = re.match(r"^\s*(\d+)\.", c.heading or "")
            if sec_m:
                capped_sections[sec_m.group(1)] = {
                    "heading": c.heading,
                    "text": c.text,
                    "excludes_indirect": "indirect" in t_low or "consequential" in t_low,
                    "is_mutual": any(k in t_low for k in ("each party", "both parties", "neither party")),
                }

    return {
        "capped_sections": capped_sections,
        "confidentiality": conf_flags,
        "is_standalone_nda": domain == "nda_service" and has_conf_clause and not has_service_clause,
    }


def _source_trigger(text, flag):
    """Resolve normalized rule snippets against original whitespace, never quote a paraphrase."""
    span = flag.matched_span
    if span and span in text:
        return span
    if span and " ".join(span.split()) in " ".join(text.split()):
        match = re.search(r"\s+".join(map(re.escape, span.split())), text)
        if match:
            return match[0]
    return text if flag.severity in {"high", "medium"} else None


def run_pipeline(
    contract_text: str,
    jurisdiction: str,
    domain: str,
    *,
    party_role: str = "neutral",
) -> PipelineResult:
    """Run segmentation, classification, semantic extraction, RRF retrieval, symbolic scoring, contradictions, role adaptation, and dynamic KG."""
    t_pipeline_start = time.perf_counter()
    local_embedder.reset_embed_metrics()
    jurisdiction = canonical_jurisdiction(jurisdiction)
    domain = canonical_domain(domain)

    if not is_supported(jurisdiction, domain):
        raise ValueError(f"Unsupported jurisdiction/domain combination: {jurisdiction}/{domain}")

    party_role = canonical_party_role(party_role, domain)

    cleaned_text = validate_extracted_text(contract_text, source_kind="contract")

    # Pre-flight jurisdiction, sub-jurisdiction, and domain advisory warnings
    warnings: list[dict] = []
    detected_jurisdiction = detect_jurisdiction_from_text(cleaned_text)
    detected_sub = detect_sub_jurisdiction(cleaned_text)
    detected_domain = _fallback_domain(cleaned_text)

    if detected_jurisdiction and detected_jurisdiction != jurisdiction:
        warnings.append(
            {
                "code": "JURISDICTION_MISMATCH",
                "severity": "warning",
                "message": (
                    f"Contract text indicates '{detected_jurisdiction}' governing law, "
                    f"but '{jurisdiction}' was selected for screening."
                ),
            }
        )

    if detected_domain and detected_domain != domain:
        warnings.append(
            {
                "code": "DOMAIN_MISMATCH",
                "severity": "warning",
                "message": (
                    f"Contract text appears closer to '{detected_domain}', "
                    f"but '{domain}' was selected for screening."
                ),
            }
        )

    if jurisdiction == "india" and detected_sub in (_INDIA_SUB_JURISDICTIONS - {"karnataka"}):
        state_label = detected_sub.replace("_", " ").title()
        warnings.append(
            {
                "code": "SUB_JURISDICTION_NOTICE",
                "severity": "info",
                "message": (
                    f"State-specific rent/stamp statutes for {state_label} are not loaded; "
                    "central Indian statutes applied."
                ),
            }
        )
    elif jurisdiction == "uk" and detected_sub in {"scotland", "northern_ireland"}:
        region_label = detected_sub.replace("_", " ").title()
        warnings.append(
            {
                "code": "SUB_JURISDICTION_NOTICE",
                "severity": "info",
                "message": (
                    f"Region-specific statutes for {region_label} are not fully loaded; "
                    "UK/England & Wales statutory corpus applied."
                ),
            }
        )

    t_seg0 = time.perf_counter()
    clauses = segment_into_clauses(cleaned_text)
    if len(clauses) > limits.CLAUSES:
        raise DocumentExtractionError("DOCUMENT_LIMIT", "Document exceeds the clause limit.")
    if not clauses:
        clauses = [
            type(
                "C",
                (),
                {
                    "index": 0,
                    "heading": None,
                    "text": cleaned_text,
                    "start_char": 0,
                    "end_char": len(cleaned_text),
                },
            )()
        ]
    seg_ms = (time.perf_counter() - t_seg0) * 1000

    t_clf0 = time.perf_counter()
    classified = _classifier.classify(clauses)
    doc_context = _build_doc_context(classified, domain)
    clf_ms = (time.perf_counter() - t_clf0) * 1000
    # ClassifiedClause carries no offsets; recover them from the segmented clauses by index.
    spans = {c.index: (c.start_char, c.end_char) for c in clauses}
    clause_payloads = [
        {
            "index": c.index,
            "heading": c.heading,
            "text": c.text,
            "startChar": spans.get(c.index, (0, 0))[0],
            "endChar": spans.get(c.index, (0, 0))[1],
            "clauseType": c.clause_type,
            "clauseTypes": c.clause_types or [c.clause_type],
            "classificationWeight": c.confidence,
        }
        for c in classified
    ]
    t_sem0 = time.perf_counter()
    semantics_list = extract_all_semantics(classified, jurisdiction, domain)
    sem_ms = (time.perf_counter() - t_sem0) * 1000
    semantics_by_idx = {s.clause_index: s for s in semantics_list}
    used_gemini_extract = any(s.extraction_method == "gemini_structured" for s in semantics_list)
    classification_method = (
        "neuro_symbolic_hybrid"
        if used_gemini_extract
        else "semantic_hybrid"
        if any(c.classification_method == "semantic_embedding" for c in classified)
        else "deterministic_neuro_symbolic"
    )

    present_types: set[str] = set()
    for entry in classified:
        labels = entry.clause_types or [entry.clause_type]
        present_types.update(labels)

    t_gload0 = time.perf_counter()
    graph = load_static_subgraph(jurisdiction)
    graph = merge_contract_clauses(graph, classified)

    flags: list[dict] = []
    # Bound even a single long contract. Never share query text between requests.
    records = statute_records(jurisdiction)
    gload_ms = (time.perf_counter() - t_gload0) * 1000
    retrieve_ms = 0.0
    score_ms = 0.0
    verify_ms = 0.0
    retrieval_counts = {"bm25": 0, "graph": 0, "hybrid": 0, "vector": 0}
    grounding_by_query = OrderedDict()
    for clause in classified:
        labels = clause.clause_types or [clause.clause_type]
        stage = tag_lifecycle_stage(clause.clause_type, clause.text)
        sem = semantics_by_idx.get(clause.index)

        t_r0 = time.perf_counter()
        if clause.clause_type == "Parties & Recitals":
            grounding = []
        else:
            query = f"{clause.heading or ''} {clause.text}".strip()
            key = (query, clause.clause_type, tuple(labels[1:]), detected_sub)
            if key in grounding_by_query:
                grounding_by_query.move_to_end(key)
            else:
                if len(grounding_by_query) >= 256:
                    grounding_by_query.popitem(last=False)
                hits = retrieve_grounding(
                    graph,
                    jurisdiction,
                    query,
                    clause.clause_type,
                    top_k=3,
                    extra_clause_types=labels[1:],
                    sub_jurisdiction=detected_sub,
                    semantics=sem, domain=domain,
                )
                grounding_by_query[key] = list(source_hits(hits, records, jurisdiction))
            grounding = grounding_by_query[key]
            for h in grounding:
                src = h.get("source")
                if src in retrieval_counts:
                    retrieval_counts[src] += 1
        retrieve_ms += (time.perf_counter() - t_r0) * 1000

        t_sc0 = time.perf_counter()
        risk_flags = score_clause_risks(
            clause.text,
            clause.clause_type,
            grounding,
            heading=clause.heading,
            clause_types=labels,
            semantics=sem,
            jurisdiction=jurisdiction,
            domain=domain,
            doc_context=doc_context,
        )
        score_ms += (time.perf_counter() - t_sc0) * 1000
        for risk_flag in risk_flags:
            t_v0 = time.perf_counter()
            candidates = grounding
            preferred = risk_flag.citation
            if preferred and preferred.get("source") == "symbolic":
                candidates = list(source_hits([preferred], records, jurisdiction)) + grounding
            risk_flag.matched_span = _source_trigger(clause.text, risk_flag)
            verification = verify_evidence(risk_flag, candidates, clause.text, jurisdiction=jurisdiction)
            risk_flag.evidence_status = verification.status
            risk_flag.citation = verification.best_citation

            explanation, explanation_source = generate_plain_english_explanation(
                risk_flag, grounding
            )
            verify_ms += (time.perf_counter() - t_v0) * 1000
            flags.append(
                {
                    "clause_index": clause.index,
                    "heading": clause.heading,
                    "clause_type": clause.clause_type,
                    "clause_types": labels,
                    "clause_text": clause.text,
                    "severity": risk_flag.severity,
                    "title": risk_flag.title,
                    "body": risk_flag.body,
                    "confidence": risk_flag.confidence,
                    "risk_allocation_standard": risk_flag.risk_allocation_standard,
                    "disadvantaged_party": risk_flag.disadvantaged_party,
                    "citation": risk_flag.citation,
                    "grounding_hits": candidates,
                    "lifecycle_stage": stage,
                    "explanation": explanation,
                    "recommendation": risk_flag.recommendation or explanation,
                    "explanation_source": explanation_source,
                    "risk_category": risk_flag.risk_category,
                    "checklist_note": risk_flag.checklist_note,
                    "evidence_status": verification.status,
                    "evidence_reason": verification.reason,
                    "supporting_excerpt": verification.supporting_excerpt,
                    "evidence_verification_source": verification.verification_source,
                    "matched_span": risk_flag.matched_span,
                    "classification_weight": clause.confidence,
                    "start_char": spans.get(clause.index, (0, 0))[0],
                    "end_char": spans.get(clause.index, (0, 0))[1],
                }
            )

    # Apply role-aware ("My Role") perspective before exporting graph and report
    flags = apply_role_perspective(flags, party_role, domain)

    t_kg0 = time.perf_counter()
    graph = build_contract_knowledge_graph(graph, classified, semantics_list, jurisdiction, flags)
    # Adaptive conflict matching: semantic candidate pairing adds ~82 ms without
    # improving F1 on held-out conflict eval (0.8696 vs 0.8696), so it is opt-in via
    # DOCKET_SEMANTIC_CONFLICTS=1. Neural statutory retrieval (FAISS) remains active.
    use_sem_conflicts = os.getenv("DOCKET_SEMANTIC_CONFLICTS", "0").lower() in {"1", "true", "yes", "on"}
    conflicts = detect_cross_clause_contradictions(
        classified,
        semantics_list,
        jurisdiction,
        domain,
        graph=graph,
        use_semantic_candidates=use_sem_conflicts and local_embedder.model_files_ready()[0],
    )
    graph = commit_conflict_edges(graph, conflicts)
    contract_graph_payload = export_contract_graph_payload(graph)
    kg_ms = (time.perf_counter() - t_kg0) * 1000

    t_chk0 = time.perf_counter()
    is_standalone = bool(doc_context.get("is_standalone_nda"))
    missing_clauses = find_missing_clauses(
        jurisdiction, domain, present_types, is_standalone_nda=is_standalone
    )
    checklist_details = analyze_checklist_coverage(
        jurisdiction, domain, present_types, flags, is_standalone_nda=is_standalone
    )
    checklist_ms = (time.perf_counter() - t_chk0) * 1000
    embed_metrics = local_embedder.get_embed_metrics()
    embed_status = local_embedder.get_embedder_status()
    faiss_status = faiss_index.get_faiss_status(jurisdiction)
    rule_clf_count = sum(1 for c in classified if c.classification_method == "deterministic_rules")
    sem_clf_count = sum(1 for c in classified if c.classification_method == "semantic_embedding")
    total_ms = (time.perf_counter() - t_pipeline_start) * 1000

    if sem_clf_count > 0:
        clf_summary = f"Hybrid ({rule_clf_count} rule · {sem_clf_count} semantic)"
    elif embed_status["filesReady"]:
        clf_summary = f"Deterministic rules ({rule_clf_count}; semantic fallback unused)"
    else:
        clf_summary = f"Deterministic rules ({rule_clf_count}; Legal-BERT inactive)"

    retrieval_mode = (
        "Graph + BM25Plus + FAISS (RRF)"
        if faiss_status["ready"]
        else "Graph + BM25Plus (RRF; lexical fallback)"
    )

    execution_trace = {
        "totalMs": round(total_ms, 1),
        "stages": [
            {"id": "segment", "label": "Clause segmentation", "ms": round(seg_ms, 1)},
            {"id": "classify", "label": "Clause classification", "ms": round(clf_ms, 1)},
            {"id": "semantics", "label": "Semantic predicate extraction", "ms": round(sem_ms, 1)},
            {"id": "graph_load", "label": "Static statutory graph load", "ms": round(gload_ms, 1)},
            {"id": "retrieval", "label": retrieval_mode, "ms": round(retrieve_ms, 1)},
            {"id": "scoring", "label": "Risk & symbolic rule scoring", "ms": round(score_ms, 1)},
            {"id": "verify", "label": "Evidence passage verification", "ms": round(verify_ms, 1)},
            {"id": "graph_conflicts", "label": "Contract graph & contradictions", "ms": round(kg_ms, 1)},
            {"id": "checklist", "label": "Checklist coverage check", "ms": round(checklist_ms, 1)},
        ],
        "counts": {
            "clausesSegmented": len(classified),
            "flagsEmitted": len(flags),
            "conflictsDetected": len(conflicts),
            "graphNodes": len(contract_graph_payload.get("nodes", [])),
            "graphEdges": len(contract_graph_payload.get("edges", [])),
            "ruleClassified": rule_clf_count,
            "semanticClassified": sem_clf_count,
        },
        "retrievalHits": retrieval_counts,
        "embedding": {
            "model": embed_status["model"] if embed_status["filesReady"] else "none",
            "runtime": embed_status["runtime"],
            "active": embed_metrics["calls"] > 0,
            "durationMs": embed_metrics["totalMs"],
            "calls": embed_metrics["calls"],
            "reason": embed_status["reason"],
        },
        "faiss": faiss_status,
        "engines": {
            "classifier": clf_summary,
            "semanticExtractor": "Gemini structured" if used_gemini_extract else "Deterministic NLP / regex",
            "retrieval": retrieval_mode,
            "vectorSearch": (
                f"Active ({faiss_status['vectorCount']} vectors · {faiss_status['dimensions']}d)"
                if faiss_status["ready"]
                else f"Inactive ({faiss_status['reason']})"
            ),
            "legalBert": "Inactive (weights not loaded)",
            "llm": "Active (Gemini)" if used_gemini_extract else "Inactive (local-only mode)",
        },
    }

    return PipelineResult(
        jurisdiction=jurisdiction,
        domain=domain,
        flags=flags,
        missing_clauses=missing_clauses,
        checklist_details=checklist_details,
        extracted_text=cleaned_text,
        classification_method=classification_method,
        warnings=warnings,
        detected_sub_jurisdiction=detected_sub,
        clauses_reviewed=len(classified),
        contract_graph=contract_graph_payload,
        extracted_semantics=[s.model_dump() for s in semantics_list],
        conflicts=[c.model_dump() for c in conflicts],
        party_role=party_role,
        clauses=clause_payloads,
        execution_trace=execution_trace,
    )
