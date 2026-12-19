"""
Redline endpoints: POST /api/redline, /api/reanalyze, /api/export-redline-docx.
"""
from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.api.report_serializer import serialize_report
from app.config import (
    canonical_domain,
    canonical_jurisdiction,
    canonical_party_role,
    is_supported,
)
from app.drafting.docx_redline_exporter import build_redlined_docx_bytes
from app.drafting.redliner import apply_redlines_to_text, generate_clause_redline
from app.ingestion.parser import DocumentExtractionError
from app.pipeline import run_pipeline

router = APIRouter()

_DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_MAX_TEXT = 2_000_000


class RedlineRequest(BaseModel):
    jurisdiction: str
    domain: str
    party_role: str = "neutral"
    clause_index: int
    clause_text: str = Field(max_length=100_000)
    clause_type: str
    risk_title: str
    recommendation: str = ""
    citation: str | None = None


class ReanalyzeRequest(BaseModel):
    jurisdiction: str
    domain: str
    party_role: str = "neutral"
    contract_text: str = Field(max_length=_MAX_TEXT)
    accepted_revisions: list[dict] = Field(default_factory=list)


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
        raise HTTPException(status_code=400, detail=f"INVALID_PARTY_ROLE: {exc}") from exc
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
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/redline")
async def redline_clause(req: RedlineRequest):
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
    return {
        "clauseIndex": suggestion.clause_index,
        "clauseType": suggestion.clause_type,
        "originalText": suggestion.original_text,
        "proposedText": suggestion.proposed_text,
        "rationale": suggestion.rationale,
        "diffTokens": [t.model_dump() for t in suggestion.diff_tokens],
        "source": suggestion.source,
        "disclaimer": suggestion.disclaimer,
    }


@router.post("/api/reanalyze")
async def reanalyze_contract(req: ReanalyzeRequest):
    jur, dom, role = _validate(req.jurisdiction, req.domain, req.party_role)
    revised_text = apply_redlines_to_text(req.contract_text, req.accepted_revisions)
    before = await run_in_threadpool(_pipeline_or_400, req.contract_text, jur, dom, role)
    after = await run_in_threadpool(_pipeline_or_400, revised_text, jur, dom, role)
    report_before = serialize_report(before, jur, dom)["summary"]
    report = serialize_report(after, jur, dom)
    summary = report["summary"]
    return {
        "revisedText": revised_text,
        "report": report,
        "delta": {
            "highBefore": report_before["high"],
            "highAfter": summary["high"],
            "mediumBefore": report_before["medium"],
            "mediumAfter": summary["medium"],
            "conflictsBefore": report_before["conflicts"],
            "conflictsAfter": summary["conflicts"],
            "resolvedHigh": max(0, report_before["high"] - summary["high"]),
        },
    }


@router.post("/api/export-redline-docx")
async def export_redline_docx(req: ExportRedlineRequest):
    jur, dom, role = _validate(req.jurisdiction, req.domain, req.party_role)
    data = await run_in_threadpool(
        lambda: build_redlined_docx_bytes(
            req.contract_text,
            req.accepted_revisions,
            jurisdiction=jur,
            domain=dom,
            party_role=role,
            delta=req.delta,
        )
    )
    return Response(
        content=data,
        media_type=_DOCX_MEDIA_TYPE,
        headers={"Content-Disposition": 'attachment; filename="docket_redlined_contract.docx"'},
    )
