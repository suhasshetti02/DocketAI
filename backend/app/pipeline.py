"""
Pipeline orchestration (Section 3): shared Stage 1b–5 sequence used by both
/api/check and /api/draft.
"""
from dataclasses import dataclass, field

from app.classification.clause_classifier import ClauseClassifier
from app.classification.lifecycle_tagger import tag_lifecycle_stage
from app.config import canonical_domain, canonical_jurisdiction, is_supported
from app.graph.build_dynamic_graph import (
    commit_edges,
    extract_dynamic_edges,
    load_static_subgraph,
    merge_contract_clauses,
)
from app.ingestion.parser import validate_extracted_text
from app.ingestion.segmenter import segment_into_clauses
from app.retrieval.hybrid_retriever import retrieve_grounding
from app.scoring.missing_clause_checker import (
    analyze_checklist_coverage,
    find_missing_clauses,
)
from app.scoring.risk_scorer import (
    generate_plain_english_explanation,
    score_clause_risk,
)


@dataclass
class PipelineResult:
    jurisdiction: str
    domain: str
    flags: list
    missing_clauses: list[str]
    checklist_details: dict = field(default_factory=dict)
    extracted_text: str = ""
    classification_method: str = "deterministic_rules"


_classifier = ClauseClassifier()


def run_pipeline(contract_text: str, jurisdiction: str, domain: str) -> PipelineResult:
    """Run segmentation, multi-label classification, graph-first retrieval, and context-aware scoring."""
    jurisdiction = canonical_jurisdiction(jurisdiction)
    domain = canonical_domain(domain)

    if not is_supported(jurisdiction, domain):
        raise ValueError(f"Unsupported jurisdiction/domain combination: {jurisdiction}/{domain}")

    cleaned_text = validate_extracted_text(contract_text, source_kind="contract")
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
    present_types: set[str] = set()
    for entry in classified:
        labels = entry.clause_types or [entry.clause_type]
        present_types.update(labels)

    graph = load_static_subgraph(jurisdiction)
    graph = merge_contract_clauses(graph, classified)

    dynamic_edges = extract_dynamic_edges(cleaned_text, jurisdiction)
    if dynamic_edges:
        graph = commit_edges(graph, dynamic_edges, expected_jurisdiction=jurisdiction)

    flags: list[dict] = []
    grounding_by_query: dict[tuple[str, str, tuple[str, ...]], list[dict]] = {}
    for clause in classified:
        labels = clause.clause_types or [clause.clause_type]
        stage = tag_lifecycle_stage(clause.clause_type, clause.text)

        if clause.clause_type == "Parties & Recitals":
            grounding = []
        else:
            query = f"{clause.heading or ''} {clause.text}".strip()
            key = (query, clause.clause_type, tuple(labels[1:]))
            if key not in grounding_by_query:
                grounding_by_query[key] = retrieve_grounding(
                    graph, jurisdiction, query, clause.clause_type,
                    top_k=3, extra_clause_types=labels[1:],
                )
            grounding = grounding_by_query[key]

        risk_flag = score_clause_risk(
            clause.text,
            clause.clause_type,
            grounding,
            heading=clause.heading,
            clause_types=labels,
        )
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
                "evidence_status": risk_flag.evidence_status,
            }
        )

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
        classification_method="deterministic_rules",
    )
