"""
Redline endpoints: POST /api/redline, /api/reanalyze, /api/export-redline-docx.
"""
from collections import Counter
from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator
from starlette.concurrency import run_in_threadpool

from app import limits

from app.api.routes_ask import remember
from app.api.report_serializer import serialize_report
from app.config import (
    canonical_domain,
    canonical_jurisdiction,
    canonical_party_role,
    is_supported,
)
from app.demo_policy import is_approved_sample_clause, is_approved_sample_text, is_public_demo
from app.evaluator_auth import is_evaluator_authorized
from app.drafting.docx_redline_exporter import build_redlined_docx_bytes
from app.drafting.redliner import (
    apply_redlines_to_text, generate_clause_redline, document_binding, material_changes, protected_terms,
)
from app.ingestion.parser import DocumentExtractionError
from app.pipeline import run_pipeline

router = APIRouter()

_DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_MAX_TEXT = limits.CHARS


class RedlineRequest(BaseModel, extra="forbid", str_max_length=100_000):
    jurisdiction: str
    domain: str
    party_role: str = "neutral"
    document_id: str | None = None
    document_version: str | None = None
    start_char: int | None = None
    end_char: int | None = None
    clause_index: int = Field(ge=0, lt=limits.CLAUSES)
    clause_text: str = Field(min_length=1, max_length=100_000)
    clause_type: str
    risk_title: str
    recommendation: str = ""
    citation: str | None = None


class ReanalyzeRequest(BaseModel, extra="forbid"):
    jurisdiction: str
    domain: str
    party_role: str = "neutral"
    contract_text: str = Field(min_length=1, max_length=_MAX_TEXT)
    accepted_revisions: list[dict] = Field(default_factory=list, max_length=limits.REVISIONS)

    @field_validator("accepted_revisions")
    @classmethod
    def validate_edits(cls, edits):
        numbers = {"clauseIndex", "startChar", "endChar", "start_char", "end_char"}
        fields = {"documentId", "documentVersion", "originalText", "proposedText", "approvedMaterialText",
                  "original_text", "proposed_text", "rationale", "citation"}
        total = 0
        for edit in edits:
            for key, value in edit.items():
                if key in numbers:
                    if value is not None and (type(value) is not int or not 0 <= value <= limits.CHARS):
                        raise ValueError("Invalid revision location")
                elif key in fields:
                    if value is not None:
                        if not isinstance(value, str) or len(value) > 100_000:
                            raise ValueError("Invalid revision field")
                        total += len(value)
                else:
                    raise ValueError("Unknown revision field")
        if total > 3 * limits.CHARS:
            raise ValueError("Revisions exceed size limit")
        return edits


class ExportRedlineRequest(ReanalyzeRequest):
    delta: dict | None = None


def _validate(jurisdiction: str, domain: str, party_role: str) -> tuple[str, str, str]:
    jur = canonical_jurisdiction(jurisdiction)
    dom = canonical_domain(domain)
    if not is_supported(jur, dom):
        raise HTTPException(status_code=400, detail="UNSUPPORTED_COMBINATION")
    try:
        role = canonical_party_role(party_role, dom)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="INVALID_PARTY_ROLE") from exc
    return jur, dom, role


def _pipeline_or_400(text: str, jur: str, dom: str, role: str):
    try:
        return run_pipeline(text, jur, dom, party_role=role)
    except DocumentExtractionError as exc:
        raise HTTPException(status_code=400, detail=f"{exc.code}: {exc}") from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"CORPUS_UNAVAILABLE: Statutory knowledge base is not configured for {jur}/{dom}.",
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid contract input.") from exc


@router.post("/api/redline")
async def redline_clause(req: RedlineRequest):
    if is_public_demo() and not is_evaluator_authorized() and not is_approved_sample_clause(req.clause_text):
        raise HTTPException(
            status_code=403,
            detail="DEMO_SAMPLE_ONLY: Redline suggestions in public demo mode are restricted to approved fictional samples.",
        )
    jur, dom, role = _validate(req.jurisdiction, req.domain, req.party_role)
    suggestion = await run_in_threadpool(
        generate_clause_redline,
        req.clause_index,
        req.clause_text,
        req.clause_type,
        req.risk_title,
        req.recommendation,
        jur,
        dom,
        party_role=role,
        citation=req.citation,
    )
    placeholders = re.findall(
        r"\[[^\]]*(?:reference|confirm|insert|tbd|amount|cap|clause|specify)[^\]]*\]",
        suggestion.proposed_text or "",
        re.IGNORECASE,
    )
    return {
        "clauseIndex": suggestion.clause_index,
        "documentId": req.document_id, "documentVersion": req.document_version,
        "startChar": req.start_char, "endChar": req.end_char,
        "riskAddressed": req.risk_title,
        "protectedTerms": protected_terms(req.clause_text),
        "materialChanges": material_changes(req.clause_text, suggestion.proposed_text),
        "incompletePlaceholders": placeholders,
        "requiresConfirmation": bool(placeholders),
        "remainingRisks": (
            ["Incomplete revision: unresolved placeholder(s) require explicit confirmation or editing before finalizing."]
            if placeholders
            else ["Confirm all commercial limits and exceptions. Preview the revised risks before signing."]
        ),

        "clauseType": suggestion.clause_type,
        "originalText": suggestion.original_text,
        "proposedText": suggestion.proposed_text,
        "rationale": suggestion.rationale,
        "diffTokens": [t.model_dump() for t in suggestion.diff_tokens],
        "source": suggestion.source,
        "disclaimer": suggestion.disclaimer,
    }


import re


def _source_clause_label(heading: str | None, clause_index: int) -> str:
    h = (heading or "").strip()
    m = re.match(r"^(?:(?:clause|section|article)\s+)?(\d+(?:\.\d+)*)(?:[.):-]\s*|\s+)", h, re.IGNORECASE)
    if m:
        return f"Section {m.group(1)}"
    return f"Segment {clause_index + 1}"


def _snapshot(result):
    heading_by_idx = {c["index"]: c.get("heading") for c in (getattr(result, "clauses", None) or [])}
    risks = Counter()
    money, deadlines = Counter(), Counter()
    for f in result.flags:
        if f["base_severity"] in {"high", "medium"}:
            risks[(f["clause_index"], f.get("heading") or heading_by_idx.get(f["clause_index"]), f["title"], f["base_severity"])] += 1
    for sem in result.extracted_semantics:
        label = _source_clause_label(heading_by_idx.get(sem["clause_index"]), sem["clause_index"])
        money.update(f"{label} · {a['text']}" for a in sem["amounts"] if a.get("text"))
        deadlines.update(f"{label} · {d}" for d in sem["deadlines"])
        if sem["notice_days"] is not None:
            deadlines[f"{label} · {sem['notice_days']} days notice"] += 1
    return {
        "risks": risks, "money": money, "deadlines": deadlines,
        "missing": result.missing_clauses, "conflicts": len(result.conflicts),
        "conflictItems": {
            f"{c.get('conflict_type')}::{c.get('value_a')}::{c.get('value_b')}": c.get("title") or c.get("conflict_type")
            for c in (result.conflicts or [])
            if c.get("reasoning_classification", "direct_conflict") in {"direct_conflict", "inconsistent_terms"}
        },
        "exceptions": Counter(
            ex for sem in result.extracted_semantics for ex in (sem.get("exceptions") or [])
        ),
        "obligations": Counter(
            f"{_source_clause_label(heading_by_idx.get(sem['clause_index']), sem['clause_index'])} · {ob.get('actor')}:{ob.get('modality')}:{ob.get('action')}"
            for sem in result.extracted_semantics
            for ob in (sem.get("obligations") or [])
        ),
        "high": sum(n for (_, _, _, level), n in risks.items() if level == "high"),
        "medium": sum(n for (_, _, _, level), n in risks.items() if level == "medium"),
        "exposure": dict(Counter(f["severity"] for f in result.flags)),
    }


def _delta(old, new):
    def labels(changes):
        return [f"{_source_clause_label(h, i)} · {level} · {title}" for i, h, title, level in changes.elements()]
    resolved = old["risks"] - new["risks"]
    result = {
        "introduced": labels(new["risks"] - old["risks"]), "resolved": labels(resolved),
        "resolvedHigh": sum(n for (_, _, _, level), n in resolved.items() if level == "high"),
    }
    for name in ("high", "medium", "conflicts", "missing", "exposure"):
        result[name+"Before"], result[name+"After"] = old[name], new[name]
    for name in ("money", "deadlines"):
        result[name+"Removed"] = list((old[name] - new[name]).elements())
        result[name+"Added"] = list((new[name] - old[name]).elements())

    old_c, new_c = old["conflictItems"], new["conflictItems"]
    result["impactAnalysis"] = {
        "resolvedConflicts": [old_c[k] for k in old_c.keys() - new_c.keys()],
        "remainingConflicts": [new_c[k] for k in old_c.keys() & new_c.keys()],
        "newConflicts": [new_c[k] for k in new_c.keys() - old_c.keys()],
        "changedObligations": {
            "removed": list((old["obligations"] - new["obligations"]).elements())[:12],
            "added": list((new["obligations"] - old["obligations"]).elements())[:12],
        },
        "changedFinancialTerms": {
            "removed": result["moneyRemoved"],
            "added": result["moneyAdded"],
        },
        "changedDeadlines": {
            "removed": result["deadlinesRemoved"],
            "added": result["deadlinesAdded"],
        },
        "removedExceptions": list((old["exceptions"] - new["exceptions"]).elements())[:12],
        "exposureChanges": {"before": old["exposure"], "after": new["exposure"]},
        "residualRisks": labels(new["risks"])[:12],
    }
    return result


@router.post("/api/reanalyze")
async def reanalyze_contract(req: ReanalyzeRequest):
    is_sample = is_approved_sample_text(req.contract_text)
    if is_public_demo() and not is_evaluator_authorized() and not is_sample:
        raise HTTPException(
            status_code=403,
            detail="DEMO_SAMPLE_ONLY: Re-analysis in public demo mode is restricted to approved fictional samples.",
        )
    jur, dom, role = _validate(req.jurisdiction, req.domain, req.party_role)
    binding = document_binding(req.contract_text, jur, dom)
    try:
        revised_text = await run_in_threadpool(apply_redlines_to_text, req.contract_text, req.accepted_revisions, binding=binding)
    except ValueError as exc:
        if exc.args and isinstance(exc.args[0], list):
            raise HTTPException(409, detail={"revisionOutcomes": exc.args[0]}) from exc
        raise HTTPException(400, detail="Invalid revision content.") from exc
    before = await run_in_threadpool(_pipeline_or_400, req.contract_text, jur, dom, role)
    original = _snapshot(before)
    if revised_text == req.contract_text:
        after = before
    else:
        del before
        after = await run_in_threadpool(_pipeline_or_400, revised_text, jur, dom, role)
    delta = _delta(original, _snapshot(after))
    return {
        "revisedText": revised_text,
        "report": remember(
            serialize_report(after, jur, dom),
            delta,
            evaluator_only=(is_public_demo() and is_evaluator_authorized() and not is_approved_sample_text(revised_text)),
        ),
        "delta": delta,
        "revisionOutcomes": [{"revision": n, "clauseIndex": rev["clauseIndex"], "status": "applied"}
                             for n, rev in enumerate(req.accepted_revisions)],
    }


@router.post("/api/export-redline-docx")
async def export_redline_docx(req: ExportRedlineRequest):
    if is_public_demo() and not is_evaluator_authorized() and not is_approved_sample_text(req.contract_text):
        raise HTTPException(
            status_code=403,
            detail="DEMO_SAMPLE_ONLY: DOCX export in public demo mode is restricted to approved fictional samples.",
        )
    jur, dom, role = _validate(req.jurisdiction, req.domain, req.party_role)
    try:
        data = await run_in_threadpool(
            build_redlined_docx_bytes, req.contract_text, req.accepted_revisions,
            jurisdiction=jur, domain=dom, party_role=role,
        )
    except ValueError as exc:
        if exc.args and isinstance(exc.args[0], list):
            raise HTTPException(409, detail={"revisionOutcomes": exc.args[0]}) from exc
        raise HTTPException(400, detail="Invalid revision content.") from exc
    return Response(
        content=data,
        media_type=_DOCX_MEDIA_TYPE,
        headers={"X-Applied-Revisions": str(len(req.accepted_revisions)), "Content-Disposition": 'attachment; filename="docket_redlined_contract.docx"'},
    )
