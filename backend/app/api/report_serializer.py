"""
Shared serialization helper for turning a PipelineResult into the JSON report
consumed by the frontend for both /api/check and /api/draft.
"""
from bisect import bisect_right
from functools import lru_cache
from datetime import datetime, timezone

from app.drafting.redliner import document_binding
from app.llm.gemini_client import is_gemini_enabled


@lru_cache(maxsize=128)
def _format_citation_excerpt(text: str | None, max_chars: int = 950) -> str | None:
    """A quotation is always one contiguous substring of the source record."""
    if not text or len(text) <= max_chars:
        return text
    cut = max(text.rfind(". ", 0, max_chars), text.rfind(".\n", 0, max_chars))
    return text[:cut + 1 if cut > max_chars // 2 else max_chars]


def _citation(hit, excerpt=None):
    body = hit.get("text") or ""
    start = body.find(excerpt) if excerpt else -1
    quote = _format_citation_excerpt(body)
    offset = 0
    if start >= 0 and excerpt not in quote:
        offset = start
        quote = excerpt
    return {
        "nodeId": hit.get("node_id"), "title": hit.get("title"),
        "actName": hit.get("act"), "sectionNumber": hit.get("section_id"),
        "jurisdiction": hit.get("jurisdiction"), "sourceUrl": hit.get("source_url"),
        "version": hit.get("version"), "text": quote,
        "sourceStart": offset, "sourceEnd": offset + len(quote),
        "supportingExcerpt": excerpt if start >= 0 else None,
        "excerptStart": start if start >= 0 else None,
        "excerptEnd": start + len(excerpt) if start >= 0 else None,
        "source": hit.get("source"), "score": hit.get("score"),
        "retrievalSignals": hit.get("retrieval_signals"),
        "amendmentNotices": hit.get("amendment_notices") or [],
    }


def _normalize_stage_name(stage: str) -> str:
    if stage == "signing":
        return "Signing"
    if stage == "performance":
        return "Performance"
    if stage == "termination":
        return "Termination"
    return stage.title()


def serialize_report(
    result,
    jurisdiction: str,
    domain: str,
    *,
    extraction_info: dict | None = None,
) -> dict:
    """Serialize PipelineResult into backward-compatible report JSON with rich verification metadata."""
    stages = {"Signing": [], "Performance": [], "Termination": []}
    seen_ids: set[str] = set()

    ranges = (extraction_info or {}).get("pageRanges", [])
    ends = [r["endChar"] for r in ranges]
    clauses = []
    locations = {}
    for raw in getattr(result, "clauses", None) or []:
        clause = dict(raw)
        if ranges:
            first = bisect_right(ends, clause["startChar"])
            pages = []
            for i in range(first, len(ranges)):
                if ranges[i]["startChar"] >= clause["endChar"]:
                    break
                pages.append(ranges[i]["page"])
            clause["pages"] = locations[clause["index"]] = pages
        clauses.append(clause)

    for idx, flag in enumerate(result.flags):
        stage_name = _normalize_stage_name(flag.get("lifecycle_stage", "performance"))
        clause_idx = flag.get("clause_index", idx)
        flag_id = f"{stage_name.lower()}-{clause_idx}"
        if flag_id in seen_ids:
            flag_id = f"{flag_id}-{idx}"
        seen_ids.add(flag_id)

        citation = flag.get("citation") or {}
        grounding_hits = flag.get("grounding_hits") or []
        primary = _citation(citation, flag.get("supporting_excerpt")) if citation.get("text") else {}
        serialized_citations = ([primary] if primary else []) + [
            _citation(hit) for hit in grounding_hits
            if hit.get("text") and hit.get("node_id") != citation.get("node_id")
        ]
        status = flag.get("evidence_status", "evidence_unavailable")
        if status in {"direct_support", "partial_support"} and not primary.get("supportingExcerpt"):
            status = "insufficient_evidence" if primary else "evidence_unavailable"

        entry = {
            "id": flag_id,
            "clauseIndex": clause_idx,
            "pages": locations.get(clause_idx, []),
            "classificationWeight": flag.get("classification_weight"),
            "exposureSeverity": flag["severity"],
            "heading": flag.get("heading"),
            "severity": flag["severity"],
            "title": flag["title"],
            "clauseType": flag.get("clause_type")
            or (flag["title"].split(" risk", 1)[0] if " risk" in flag["title"] else flag["title"]),
            "clauseTypes": flag.get("clause_types") or [flag.get("clause_type", "Unclassified")],
            "clauseText": flag.get("clause_text"),
            "body": flag["body"],
            "explanation": flag.get("explanation") or flag["body"],
            "explanationSource": flag.get("explanation_source", "deterministic"),
            "recommendation": flag.get("recommendation") or flag.get("explanation") or flag["body"],
            "confidence": float(flag.get("confidence", 0.5)),
            "riskStandard": flag.get("risk_allocation_standard"),
            "riskCategory": flag.get("risk_category", "contractual_risk"),
            "evidenceStatus": status,
            "evidenceReason": flag.get("evidence_reason"),
            "supportingExcerpt": primary.get("supportingExcerpt"),
            "evidenceVerificationSource": flag.get("evidence_verification_source", "deterministic"),
            "matchedSpan": flag.get("matched_span"),
            "startChar": flag.get("start_char"),
            "endChar": flag.get("end_char"),
            "baseSeverity": flag.get("base_severity", flag["severity"]),
            "exposureStatus": flag.get("exposure_status", "neutral"),
            "roleImpactSummary": flag.get("role_impact_summary"),
            "disadvantages": flag.get("disadvantaged_party"),
            "citationId": (citation.get("node_id") or citation.get("section_id")) if citation else None,
            "citationLabel": (citation.get("title") or citation.get("node_id")) if citation else None,
            "citationText": primary.get("text"),
            "citationJurisdiction": citation.get("jurisdiction") if citation else None,
            "citationSource": citation.get("source") if citation else None,
            "citations": serialized_citations,
        }
        stages.setdefault(stage_name, []).append(entry)

    all_entries = [flag for flags in stages.values() for flag in flags]
    # Exclude document metadata (titles, disclaimers, location headers) from risk/balanced finding totals.
    operative_entries = [flag for flag in all_entries if flag.get("clauseType") != "Parties & Recitals"]
    metadata_entries = [flag for flag in all_entries if flag.get("clauseType") == "Parties & Recitals"]
    high = sum(1 for flag in operative_entries if flag["severity"] == "high")
    medium = sum(1 for flag in operative_entries if flag["severity"] == "medium")
    low = sum(1 for flag in operative_entries if flag["severity"] == "low")
    uncertain = sum(1 for flag in operative_entries if flag["severity"] == "uncertain")
    missing_sev = sum(1 for flag in operative_entries if flag["severity"] == "missing")
    missing_checklist = list(getattr(result, "missing_clauses", []) or [])

    any_gemini = (
        any(f.get("explanation_source") == "gemini" or f.get("evidence_verification_source") == "gemini"
            for f in result.flags)
        or any(c.get("verification_source") == "gemini" for c in (getattr(result, "conflicts", None) or []))
        or any(s.get("extraction_method") == "gemini_structured" for s in (getattr(result, "extracted_semantics", None) or []))
    )

    raw_conflicts = list(getattr(result, "conflicts", []) or [])
    serialized_conflicts = [
        {
            "id": c.get("id"),
            "conflictType": c.get("conflict_type"),
            "assessment": c.get("assessment"),
            "reasoningClassification": c.get("reasoning_classification", "direct_conflict"),
            "reasoningTrace": c.get("reasoning_trace", []),
            "overrideDetected": bool(c.get("override_detected", False)),
            "exceptionDetected": bool(c.get("exception_detected", False)),
            "parties": c.get("parties", []),
            "conditions": c.get("conditions", []),
            "severity": c.get("severity"),
            "title": c.get("title"),
            "description": c.get("description"),
            "clauseAIndex": c.get("clause_a_index"),
            "clauseBIndex": c.get("clause_b_index"),
            "clauseAExcerpt": c.get("clause_a_excerpt"),
            "clauseBExcerpt": c.get("clause_b_excerpt"),
            "valueA": c.get("value_a"),
            "valueB": c.get("value_b"),
            "suggestedResolution": c.get("suggested_resolution"),
            "verificationSource": c.get("verification_source", "deterministic"),
        }
        for c in raw_conflicts
    ]

    payload = {
        **document_binding(getattr(result, "extracted_text", ""), jurisdiction, domain),
        "jurisdiction": jurisdiction,
        "domain": domain,
        "partyRole": getattr(result, "party_role", "neutral"),
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "inherentSummary": {level: sum(f["baseSeverity"] == level for f in operative_entries)
                            for level in ("high", "medium", "low", "uncertain")},
        "summary": {
            "high": high,
            "medium": medium,
            "low": low,
            "uncertain": uncertain,
            "missing": len(missing_checklist) if missing_checklist else missing_sev,
            "ok": low,
            "conflicts": len(serialized_conflicts),
        },
        "conflicts": serialized_conflicts,
        "stages": stages,
        "missingClauses": missing_checklist,
        "checklistDetails": getattr(result, "checklist_details", {}) or {},
        "documentMetadataCount": len(metadata_entries),
        "contractualProvisionsCount": len({f["clauseIndex"] for f in operative_entries}),
        "clausesReviewed": len({f["clauseIndex"] for f in operative_entries}),
        "warnings": list(getattr(result, "warnings", []) or []),
        "detectedSubJurisdiction": getattr(result, "detected_sub_jurisdiction", None),
        "contractGraph": getattr(result, "contract_graph", None) or {"nodes": [], "edges": []},
        "extractedSemantics": list(getattr(result, "extracted_semantics", []) or []),
        "classificationMethod": getattr(result, "classification_method", "deterministic_rules"),
        "extractedText": getattr(result, "extracted_text", ""),
        "clauses": clauses,
        "llmEnabled": any_gemini,
        "llmConfigured": is_gemini_enabled(),
        "executionTrace": getattr(result, "execution_trace", None) or {},
    }
    if extraction_info:
        payload["extractionInfo"] = extraction_info
    return payload
