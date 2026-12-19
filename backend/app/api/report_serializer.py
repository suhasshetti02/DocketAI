"""
Shared serialization helper for turning a PipelineResult into the JSON report
consumed by the frontend for both /api/check and /api/draft.
"""
import re
from datetime import datetime, timezone

from app.llm.gemini_client import is_gemini_enabled


def _format_citation_excerpt(text: str | None, max_chars: int = 950) -> str | None:
    """Collapse duplicated statutory text dumps and trim long sections at sentence boundaries."""
    if not text:
        return text
    cleaned = re.sub(r"\s+", " ", str(text)).strip()
    if len(cleaned) > 160:
        # India statute dataset often concatenates two identical copies of the section body.
        probe = cleaned[100:180]
        dup_pos = cleaned.find(probe, 180)
        if dup_pos != -1:
            # Trim back to the sentence/section boundary just before the repeated fragment.
            anchor_region = cleaned[:dup_pos]
            match = list(re.finditer(r"(?:\.\s+|\s+\d+[A-Z]?\.\s+)", anchor_region))
            if match:
                cleaned = anchor_region[: match[-1].end()].strip()
                cleaned = re.sub(r"\s+\d+[A-Z]?\.$", "", cleaned).strip()
            else:
                cleaned = anchor_region.strip()
    if len(cleaned) <= max_chars:
        return cleaned
    window = cleaned[:max_chars]
    last_period = max(window.rfind(". "), window.rfind(".\n"), window.rfind("; "))
    if last_period > max_chars // 2:
        return window[: last_period + 1].strip() + " [...]"
    last_space = window.rfind(" ")
    return (window[:last_space].strip() if last_space > 0 else window.strip()) + " [...]"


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

    for idx, flag in enumerate(result.flags):
        stage_name = _normalize_stage_name(flag.get("lifecycle_stage", "performance"))
        clause_idx = flag.get("clause_index", idx)
        flag_id = f"{stage_name.lower()}-{clause_idx}"
        if flag_id in seen_ids:
            flag_id = f"{flag_id}-{idx}"
        seen_ids.add(flag_id)

        citation = flag.get("citation") or {}
        grounding_hits = flag.get("grounding_hits") or []
        serialized_citations = [
            {
                "nodeId": hit.get("node_id") or hit.get("section_id"),
                "title": hit.get("title") or hit.get("node_id"),
                "text": _format_citation_excerpt(hit.get("text")),
                "jurisdiction": hit.get("jurisdiction"),
                "source": hit.get("source"),
                "score": float(hit.get("score") or 0.0),
                "retrievalSignals": hit.get("retrieval_signals"),
                "amendmentNotices": hit.get("amendment_notices") or [],
            }
            for hit in grounding_hits
            if hit.get("text") or hit.get("title")
        ]

        entry = {
            "id": flag_id,
            "clauseIndex": clause_idx,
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
            "evidenceStatus": flag.get("evidence_status", "grounded" if citation else "evidence_unavailable"),
            "evidenceReason": flag.get("evidence_reason"),
            "supportingExcerpt": flag.get("supporting_excerpt"),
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
            "citationText": _format_citation_excerpt(citation.get("text")) if citation else None,
            "citationJurisdiction": citation.get("jurisdiction") if citation else None,
            "citationSource": citation.get("source") if citation else None,
            "citations": serialized_citations,
        }
        stages.setdefault(stage_name, []).append(entry)

    all_entries = [flag for flags in stages.values() for flag in flags]
    high = sum(1 for flag in all_entries if flag["severity"] == "high")
    medium = sum(1 for flag in all_entries if flag["severity"] == "medium")
    low = sum(1 for flag in all_entries if flag["severity"] == "low")
    uncertain = sum(1 for flag in all_entries if flag["severity"] == "uncertain")
    missing_sev = sum(1 for flag in all_entries if flag["severity"] == "missing")
    missing_checklist = list(getattr(result, "missing_clauses", []) or [])

    any_gemini = any(f.get("explanation_source") == "gemini" for f in result.flags)

    raw_conflicts = list(getattr(result, "conflicts", []) or [])
    serialized_conflicts = [
        {
            "id": c.get("id"),
            "conflictType": c.get("conflict_type"),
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
        "jurisdiction": jurisdiction,
        "domain": domain,
        "partyRole": getattr(result, "party_role", "neutral"),
        "generatedAt": datetime.now(timezone.utc).isoformat(),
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
        "clausesReviewed": (
            getattr(result, "clauses_reviewed", None)
            if getattr(result, "clauses_reviewed", None) is not None
            else len({f.get("clause_index", i) for i, f in enumerate(result.flags)})
        ),
        "warnings": list(getattr(result, "warnings", []) or []),
        "detectedSubJurisdiction": getattr(result, "detected_sub_jurisdiction", None),
        "contractGraph": getattr(result, "contract_graph", None) or {"nodes": [], "edges": []},
        "extractedSemantics": list(getattr(result, "extracted_semantics", []) or []),
        "classificationMethod": getattr(result, "classification_method", "deterministic_rules"),
        "extractedText": getattr(result, "extracted_text", ""),
        "clauses": list(getattr(result, "clauses", []) or []),
        "llmEnabled": any_gemini,
        "llmConfigured": is_gemini_enabled(),
    }
    if extraction_info:
        payload["extractionInfo"] = extraction_info
    return payload
