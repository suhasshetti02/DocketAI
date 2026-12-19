"""
Drafting flow (Section 3): fixed-form guided interview per domain ->
assemble from a hand-vetted clause bank -> run through the identical
Stage 2-5 check pipeline used for Check.
"""
import json

from app.config import CLAUSE_BANK_DIR, canonical_domain, canonical_jurisdiction

# Interview field schema per domain. Keep this in sync with
# frontend/src/data/jurisdictions.js:INTERVIEW_FIELDS.
INTERVIEW_SCHEMA = {
    "nda_service": ["party_a", "party_b", "term_months", "auto_renew", "scope"],
    "rental_tenancy": ["landlord", "tenant", "term_months", "deposit_amount", "renewal_notice_days"],
}


def load_clause_bank(jurisdiction: str, domain: str) -> dict:
    """
    Clause bank lives at data/clause_bank/<jurisdiction>__<domain>.json.

    TODO(human): every clause in the bank needs the same legal review as
    the graph edges (Section 7, item 1) — this is text that gets handed
    directly to a real person to sign, which is a higher real-world stake
    than a review flag (Section 7, item 6).
    """
    normalized_jurisdiction = canonical_jurisdiction(jurisdiction)
    normalized_domain = canonical_domain(domain)
    path = CLAUSE_BANK_DIR / f"{normalized_jurisdiction}__{normalized_domain}.json"
    with open(path) as f:
        return json.load(f)


def _pick_answer(answers: dict, keys: tuple[str, ...], default: str) -> str:
    for key in keys:
        val = answers.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    return default


def assemble_draft(jurisdiction: str, domain: str, answers: dict) -> str:
    """Build a deterministic draft honoring both snake_case and camelCase interview keys."""
    normalized_domain = canonical_domain(domain)
    jur_label = "United Kingdom" if jurisdiction == "uk" else jurisdiction.title()

    if normalized_domain == "nda_service":
        party_a = _pick_answer(answers, ("party_a", "partyA"), "Disclosing Party")
        party_b = _pick_answer(answers, ("party_b", "partyB"), "Receiving Party")
        term = _pick_answer(answers, ("term_months", "term"), "12")
        auto_renew = _pick_answer(answers, ("auto_renew", "autoRenew"), "No")
        scope = _pick_answer(answers, ("scope",), "the engagement described in the statement of work")
        clauses = [
            f"PARTIES. This Non-Disclosure and Services Agreement is entered into between {party_a} (Disclosing Party) and {party_b} (Receiving Party).",
            f"CONFIDENTIALITY. {party_b} shall keep confidential information belonging to {party_a} strictly confidential.",
            f"TERM. This agreement shall commence on the date of signing and continue for {term} months.",
            f"GOVERNING LAW. This agreement shall be governed by the laws of {jur_label}.",
            f"AUTO-RENEWAL. Auto-renewal is {auto_renew}.",
            f"SCOPE. The services relate to {scope}.",
        ]
    else:
        landlord = _pick_answer(answers, ("landlord",), "Landlord")
        tenant = _pick_answer(answers, ("tenant",), "Tenant")
        term = _pick_answer(answers, ("term_months", "term"), "11")
        deposit = _pick_answer(answers, ("deposit_amount", "deposit"), "0")
        renewal_notice = _pick_answer(answers, ("renewal_notice_days", "renewalNotice"), "30")
        clauses = [
            f"TENANCY. {landlord} (Landlord) grants {tenant} (Tenant) possession of the premises for an initial term of {term} months.",
            f"DEPOSIT. Security deposit is {deposit}.",
            f"RENEWAL NOTICE. Renewal notice shall be given {renewal_notice} days in advance.",
            f"GOVERNING LAW. This agreement shall be governed by the laws of {jur_label}.",
        ]
    return "\n\n".join(clauses)
