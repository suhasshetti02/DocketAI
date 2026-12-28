"""
POST /api/check — upload a contract, extract & validate text, run the pipeline, return report.
"""
import os
import re
import time
from starlette.concurrency import run_in_threadpool

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from app.api.routes_ask import remember
from app.api.report_serializer import serialize_report
from app.config import (
    canonical_domain,
    canonical_jurisdiction,
    canonical_party_role,
    is_supported,
)
from app.demo_policy import is_approved_sample_text, is_public_demo
from app.evaluator_auth import (
    evaluator_max_chars,
    evaluator_max_pages,
    evaluator_upload_bytes,
    evaluator_upload_mb,
    is_evaluator_authorized,
)
from app.ingestion.parser import DocumentExtractionError, parse_document
from app.pipeline import run_pipeline
from app.provider_policy import stage_timer
from app.limits import UPLOAD as MAX_UPLOAD_BYTES

router = APIRouter()


def _safe_filename(raw_name: str | None) -> str:
    base = os.path.basename((raw_name or "document.txt").replace("\\", "/"))
    cleaned = re.sub(r"[\x00-\x1f\x7f]", "", base).strip()
    return cleaned or "document.txt"


@router.post("/api/check")
async def check_contract(
    jurisdiction: str = Form(...),
    domain: str = Form(...),
    file: UploadFile = File(...),
    party_role: str = Form("neutral"),
):
    jurisdiction = canonical_jurisdiction(jurisdiction)
    domain = canonical_domain(domain)

    if not is_supported(jurisdiction, domain):
        raise HTTPException(status_code=400, detail="UNSUPPORTED_COMBINATION")

    # Guard against direct Python invocation passing FastAPI's Form(...) descriptor.
    raw_role = party_role if isinstance(party_role, str) or party_role is None else "neutral"
    try:
        normalized_role = canonical_party_role(raw_role, domain)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="INVALID_PARTY_ROLE") from exc

    safe_name = _safe_filename(file.filename)
    demo_mode = is_public_demo()
    evaluator_mode = demo_mode and is_evaluator_authorized()
    upload_limit = evaluator_upload_bytes() if evaluator_mode else MAX_UPLOAD_BYTES
    try:
        file_bytes = await file.read(upload_limit + 1)
    finally:
        await file.close()
    if len(file_bytes) > upload_limit:
        limit_mb = evaluator_upload_mb() if evaluator_mode else (MAX_UPLOAD_BYTES // (1024 * 1024))
        raise HTTPException(
            status_code=413 if evaluator_mode else 400,
            detail=f"FILE_TOO_LARGE: Uploaded file exceeds the {limit_mb} MB size limit.",
        )

    try:
        t_parse0 = time.perf_counter()
        with stage_timer("parse"):
            parsed = await run_in_threadpool(
                parse_document,
                safe_name,
                file_bytes,
                max_chars=evaluator_max_chars() if evaluator_mode else None,
                max_pages=evaluator_max_pages() if evaluator_mode else None,
            )
        parse_ms = round((time.perf_counter() - t_parse0) * 1000, 1)
    except DocumentExtractionError as exc:
        status_code = 500 if exc.code == "MISSING_PARSER_DEPENDENCY" else 400
        raise HTTPException(status_code=status_code, detail=f"{exc.code}: {exc}") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"UNSUPPORTED_FILE_TYPE: {exc}") from exc

    if not parsed.raw_text.strip():
        raise HTTPException(status_code=400, detail="EMPTY_DOCUMENT")

    is_sample = is_approved_sample_text(parsed.raw_text)
    if demo_mode and not is_sample and not evaluator_mode:
        raise HTTPException(
            status_code=403,
            detail="DEMO_SAMPLE_ONLY: Public demo mode accepts only the three approved fictional sample contracts.",
        )

    try:
        result = await run_in_threadpool(
            run_pipeline, parsed.raw_text, jurisdiction, domain, party_role=normalized_role
        )
    except DocumentExtractionError as exc:
        raise HTTPException(status_code=400, detail=f"{exc.code}: {exc}") from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"CORPUS_UNAVAILABLE: Statutory knowledge base is not configured for {jurisdiction}/{domain}.",
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid contract input.") from exc

    affected = sorted(set(parsed.unreadable_pages + parsed.suspected_scan_pages))
    if affected:
        result.warnings.append({
            "code": "PARTIAL_EXTRACTION", "severity": "warning",
            "message": f"PDF pages {', '.join(map(str, affected))} may be blank, scanned or incomplete. "
                       "Review the original and run local OCR or upload a searchable PDF, DOCX or TXT. "
                       "Findings and checklist coverage may be incomplete.",
        })
    extraction_info = {
        "quality": parsed.quality,
        "pageRanges": parsed.page_ranges,
        "unreadablePages": parsed.unreadable_pages,
        "suspectedScanPages": parsed.suspected_scan_pages,
        "filename": safe_name,
        "parserUsed": parsed.parser_used,
        "pageCount": parsed.page_count,
        "characterCount": len(parsed.raw_text),
        "wasScanned": parsed.was_scanned,
    }
    if isinstance(result.execution_trace, dict):
        stages_list = list(result.execution_trace.get("stages") or [])
        stages_list.insert(0, {"id": "parse", "label": f"Document extraction ({parsed.parser_used})", "ms": parse_ms})
        result.execution_trace["stages"] = stages_list
        result.execution_trace["totalMs"] = round(float(result.execution_trace.get("totalMs") or 0) + parse_ms, 1)
    return remember(
        serialize_report(result, jurisdiction, domain, extraction_info=extraction_info),
        evaluator_only=(evaluator_mode and not is_sample),
    )
