"""
POST /api/draft — guided-interview answers in, assembled draft + risk
report out. The report shape matches /api/check exactly, since it runs
through the identical pipeline (Section 3).
"""
import re

from starlette.concurrency import run_in_threadpool

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.api.routes_ask import remember
from app.api.report_serializer import serialize_report
from app.config import (
    canonical_domain,
    canonical_jurisdiction,
    canonical_party_role,
    is_supported,
)
from app.demo_policy import is_public_demo
from app.drafting.clause_bank import assemble_draft
from app.evaluator_auth import is_evaluator_authorized
from app.ingestion.parser import DocumentExtractionError
from app.pipeline import run_pipeline

router = APIRouter()


class DraftRequest(BaseModel, extra="forbid", str_max_length=2000):
    jurisdiction: str
    domain: str
    answers: dict = Field(max_length=24)
    party_role: str = "neutral"


# Canonical fields and legacy aliases accepted by the assembly function.
_DRAFT_FIELDS = {
    "nda_service": {
        "party_a": "partyA", "party_b": "partyB", "term_months": "term",
        "auto_renew": "autoRenew", "scope": "scope",
    },
    "rental_tenancy": {
        "landlord": "landlord", "tenant": "tenant", "term_months": "term",
        "deposit_amount": "deposit", "renewal_notice_days": "renewalNotice",
    },
}

# Optional commercial preferences (snake_case -> camelCase alias) with a max length each.
_OPTIONAL_FIELDS = {
    "nda_service": {
        "liability_cap_months": "liabilityCapMonths",
        "dispute_method": "disputeMethod",
        "confidentiality_years": "confidentialityYears",
    },
    "rental_tenancy": {
        "monthly_rent": "monthlyRent",
        "rent_due_day": "rentDueDay",
        "property_address": "propertyAddress",
    },
}
_OPTIONAL_MAX_LEN = 500


def _validate_answers(domain: str, answers: dict) -> dict[str, str]:
    cleaned = {}
    for field, alias in _DRAFT_FIELDS[domain].items():
        value = answers.get(field, answers.get(alias))
        if value is None or isinstance(value, bool) or not isinstance(value, (str, int, float)):
            raise ValueError(f"{field} requires a value.")
        value = str(value).strip()
        if not value or len(value) > 2000:
            raise ValueError(f"{field} must contain 1 to 2000 characters.")
        if field in ("term_months", "renewal_notice_days"):
            minimum, maximum = (1, 120) if field == "term_months" else (0, 365)
            if not re.fullmatch(r"[0-9]{1,3}", value) or not minimum <= int(value) <= maximum:
                raise ValueError(f"{field} must be an integer from {minimum} to {maximum}.")
        if field == "auto_renew":
            if value.casefold() not in ("yes", "no"):
                raise ValueError("auto_renew must be Yes or No.")
            value = value.capitalize()
        cleaned[field] = value
    for field, alias in _OPTIONAL_FIELDS[domain].items():
        value = answers.get(field, answers.get(alias))
        if value is None or (isinstance(value, str) and not value.strip()):
            continue  # optional: the clause bank supplies a default
        if isinstance(value, bool) or not isinstance(value, (str, int, float)):
            raise ValueError(f"{field} must be a string or number.")
        value = str(value).strip()
        if len(value) > _OPTIONAL_MAX_LEN:
            raise ValueError(f"{field} must contain at most {_OPTIONAL_MAX_LEN} characters.")
        cleaned[field] = value
    return cleaned


@router.post("/api/draft")
async def draft_contract(req: DraftRequest):
    if is_public_demo() and not is_evaluator_authorized():
        raise HTTPException(
            status_code=403,
            detail="DEMO_RESTRICTED: Custom contract drafting requires Evaluator Access in public demo mode.",
        )
    jurisdiction = canonical_jurisdiction(req.jurisdiction)
    domain = canonical_domain(req.domain)

    if not is_supported(jurisdiction, domain):
        raise HTTPException(status_code=400, detail="UNSUPPORTED_COMBINATION")

    try:
        normalized_role = canonical_party_role(req.party_role, domain)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="INVALID_PARTY_ROLE") from exc

    try:
        answers = _validate_answers(domain, req.answers)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"INVALID_DRAFT_ANSWER: {exc}") from exc

    draft_text = assemble_draft(jurisdiction, domain, answers)
    try:
        result = await run_in_threadpool(
            run_pipeline, draft_text, jurisdiction, domain, party_role=normalized_role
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

    report = remember(serialize_report(result, jurisdiction, domain))
    return {"draftText": draft_text, "report": report}
