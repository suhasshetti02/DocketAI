"""
POST /api/check — upload a contract, extract & validate text, run the pipeline, return report.
"""
import os
import re
from starlette.concurrency import run_in_threadpool

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from app.api.report_serializer import serialize_report
from app.config import (
    canonical_domain,
    canonical_jurisdiction,
    canonical_party_role,
    is_supported,
)
from app.ingestion.parser import DocumentExtractionError, parse_document
from app.pipeline import run_pipeline

router = APIRouter()

MAX_UPLOAD_BYTES = 15 * 1024 * 1024  # 15 MB safeguard against oversized uploads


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
        raise HTTPException(status_code=400, detail=f"INVALID_PARTY_ROLE: {exc}") from exc

    safe_name = _safe_filename(file.filename)
    file_bytes = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(file_bytes) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=400,
            detail="FILE_TOO_LARGE: Uploaded file exceeds the 15 MB maximum limit.",
        )

    try:
        parsed = await run_in_threadpool(parse_document, safe_name, file_bytes)
    except DocumentExtractionError as exc:
        status_code = 500 if exc.code == "MISSING_PARSER_DEPENDENCY" else 400
        raise HTTPException(status_code=status_code, detail=f"{exc.code}: {exc}") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"UNSUPPORTED_FILE_TYPE: {exc}") from exc

    if not parsed.raw_text.strip():
        raise HTTPException(status_code=400, detail="EMPTY_DOCUMENT")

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
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    extraction_info = {
        "filename": safe_name,
        "parserUsed": parsed.parser_used,
        "pageCount": parsed.page_count,
        "characterCount": len(parsed.raw_text),
        "wasScanned": parsed.was_scanned,
    }
    return serialize_report(result, jurisdiction, domain, extraction_info=extraction_info)
