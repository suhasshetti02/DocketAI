"""
Pipeline orchestration (Section 3): shared Stage 1b–5 sequence used by both
/api/check and /api/draft, upgraded with Phase 3 neuro-symbolic extraction,
symbolic statutory rules, and dynamic contract knowledge graph export.
"""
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
from app.ingestion.parser import validate_extracted_text
from app.ingestion.segmenter import segment_into_clauses
from app.retrieval.hybrid_retriever import retrieve_grounding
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


_classifier = ClauseClassifier()

_INDIA_SUB_JURISDICTIONS = {"karnataka", "maharashtra", "delhi", "tamil_nadu"}


def run_pipeline(
    contract_text: str,
    jurisdiction: str,
    domain: str,
    *,
    party_role: str = "neutral",
) -> PipelineResult:
    """Run segmentation, classification, semantic extraction, RRF retrieval, symbolic scoring, contradictions, role adaptation, and dynamic KG."""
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

    clauses = segment_into_clauses(cleaned_text)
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

    classified = _classifier.classify(clauses)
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
        }
        for c in classified
    ]
    semantics_list = extract_all_semantics(classified, jurisdiction, domain)
    semantics_by_idx = {s.clause_index: s for s in semantics_list}
    used_gemini_extract = any(s.extraction_method == "gemini_structured" for s in semantics_list)
    classification_method = (
        "neuro_symbolic_hybrid" if used_gemini_extract else "deterministic_neuro_symbolic"
    )

    present_types: set[str] = set()
    for entry in classified:
        labels = entry.clause_types or [entry.clause_type]
        present_types.update(labels)

    graph = load_static_subgraph(jurisdiction)
    graph = merge_contract_clauses(graph, classified)

    flags: list[dict] = []
    grounding_by_query: dict[tuple[str, str, tuple[str, ...], str | None], list[dict]] = {}
    for clause in classified:
        labels = clause.clause_types or [clause.clause_type]
        stage = tag_lifecycle_stage(clause.clause_type, clause.text)
        sem = semantics_by_idx.get(clause.index)

        if clause.clause_type == "Parties & Recitals":
            grounding = []
        else:
            query = f"{clause.heading or ''} {clause.text}".strip()
            key = (query, clause.clause_type, tuple(labels[1:]), detected_sub)
            if key not in grounding_by_query:
                grounding_by_query[key] = retrieve_grounding(
                    graph,
                    jurisdiction,
                    query,
                    clause.clause_type,
                    top_k=3,
                    extra_clause_types=labels[1:],
                    sub_jurisdiction=detected_sub,
                )
            grounding = grounding_by_query[key]

        risk_flags = score_clause_risks(
            clause.text,
            clause.clause_type,
            grounding,
            heading=clause.heading,
            clause_types=labels,
            semantics=sem,
            jurisdiction=jurisdiction,
            domain=domain,
        )
        for risk_flag in risk_flags:
            verification = verify_evidence(risk_flag, grounding, clause.text)
            risk_flag.evidence_status = verification.status
            if verification.best_citation is not None:
                risk_flag.citation = verification.best_citation

            explanation, explanation_source = generate_plain_english_explanation(
                risk_flag, grounding
            )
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
                    "grounding_hits": grounding,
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
                    "start_char": spans.get(clause.index, (0, 0))[0],
                    "end_char": spans.get(clause.index, (0, 0))[1],
                }
            )

    # Apply role-aware ("My Role") perspective before exporting graph and report
    flags = apply_role_perspective(flags, party_role, domain)

    # Detect cross-clause contradictions and commit CONFLICTS_WITH edges
    conflicts = detect_cross_clause_contradictions(classified, semantics_list, jurisdiction, domain)

    # Materialize dynamic contract knowledge graph and export compact JSON subgraph
    graph = build_contract_knowledge_graph(graph, classified, semantics_list, jurisdiction, flags)
    graph = commit_conflict_edges(graph, conflicts)
    contract_graph_payload = export_contract_graph_payload(graph)

    missing_clauses = find_missing_clauses(jurisdiction, domain, present_types)
    checklist_details = analyze_checklist_coverage(
        jurisdiction, domain, present_types, flags
    )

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
    )
