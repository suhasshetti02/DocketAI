"""
Drafting flow (Section 3): fixed-form guided interview per domain ->
assemble from a hand-vetted clause bank -> run through the identical
Stage 2-5 check pipeline used for Check.
"""
import json
import re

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
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _pick_answer(answers: dict, keys: tuple[str, ...], default: str) -> str:
    for key in keys:
        val = answers.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    return default



# Optional commercial preferences: key -> (camelCase alias, per-jurisdiction defaults).
_OPTIONAL_DEFAULTS: dict[str, dict[str, dict[str, str]]] = {
    "nda_service": {
        "liability_cap_months": {"alias": "liabilityCapMonths", "default": "12"},
        "dispute_method": {"alias": "disputeMethod", "default": "arbitration"},
        "confidentiality_years": {"alias": "confidentialityYears", "default": "3"},
    },
    "rental_tenancy": {
        "monthly_rent": {"alias": "monthlyRent", "default": "INR 25,000", "uk": "GBP 1,400"},
        "rent_due_day": {"alias": "rentDueDay", "default": "5th", "uk": "1st"},
        "property_address": {
            "alias": "propertyAddress",
            "default": "the residential premises specified in Schedule A",
        },
    },
}


def _render(template: str, values: dict[str, str]) -> str:
    """Substitute {placeholders}; unknown tokens are left intact rather than raising."""
    return re.sub(r"\{(\w+)\}", lambda m: values.get(m.group(1), m.group(0)), template)


def assemble_draft(jurisdiction: str, domain: str, answers: dict) -> str:
    """Render the JSON clause bank into numbered sections using interview answers plus defaults."""
    jurisdiction = canonical_jurisdiction(jurisdiction)
    normalized_domain = canonical_domain(domain)
    try:
        bank = load_clause_bank(jurisdiction, normalized_domain)
    except FileNotFoundError:
        return _assemble_legacy(jurisdiction, normalized_domain, answers)

    values: dict[str, str] = {
        "party_a": _pick_answer(answers, ("party_a", "partyA"), "Disclosing Party"),
        "party_b": _pick_answer(answers, ("party_b", "partyB"), "Receiving Party"),
        "scope": _pick_answer(answers, ("scope",), "the engagement described in the statement of work").rstrip().rstrip("."),
        "landlord": _pick_answer(answers, ("landlord",), "Landlord"),
        "tenant": _pick_answer(answers, ("tenant",), "Tenant"),
        "term": _pick_answer(answers, ("term_months", "term"), "12" if normalized_domain == "nda_service" else "11"),
        "deposit_amount": _pick_answer(answers, ("deposit_amount", "deposit"), "0"),
        "renewal_notice_days": _pick_answer(answers, ("renewal_notice_days", "renewalNotice"), "30"),
    }
    auto_renew = _pick_answer(answers, ("auto_renew", "autoRenew"), "No").capitalize()
    values["auto_renew"] = auto_renew
    values["renewal_sentence"] = (
        "This Agreement shall renew automatically for further periods equal to the initial term unless "
        "either party gives the other 30 days prior written notice of non-renewal."
        if auto_renew == "Yes"
        else "This Agreement shall not renew automatically; any renewal requires the written agreement of both parties."
    )
    for key, spec in _OPTIONAL_DEFAULTS.get(normalized_domain, {}).items():
        values[key] = _pick_answer(answers, (key, spec["alias"]), spec.get(jurisdiction, spec["default"]))

    sections: list[str] = [bank.get("title", "Agreement")]
    if bank.get("preamble"):
        sections.append(_render(bank["preamble"], values))
    for number, clause in enumerate(bank["clauses"], start=1):
        template = clause["template"]
        variant_key = clause.get("variantKey")
        if variant_key:
            choice = values.get(variant_key, "").strip().lower()
            template = clause.get("templateVariants", {}).get(choice, template)
        sections.append(f"{number}. {clause['heading']}\n{_render(template, values)}")

    # Ensure any referenced Schedule A actually exists in the generated agreement
    if normalized_domain == "rental_tenancy" and any("schedule a" in s.lower() for s in sections):
        raw_addr = _pick_answer(answers, ("property_address", "propertyAddress"), "")
        addr_line = raw_addr if raw_addr else "[Property address to be inserted before signing — incomplete]"
        rent_raw = _pick_answer(answers, ("monthly_rent", "monthlyRent"), "")
        rent_note = rent_raw if rent_raw else f"{values['monthly_rent']} (default template figure — confirm before signing)"
        sections.append(
            "Schedule A — Property Details\n"
            f"Premises: {addr_line}\n"
            f"Monthly Rent: {rent_note}\n"
            f"Security Deposit: {values['deposit_amount']}\n"
            f"Initial Term: {values['term']} months"
        )
    return "\n\n".join(sections)


def _assemble_legacy(jurisdiction: str, domain: str, answers: dict) -> str:
    """Fallback for combinations without a JSON clause bank (e.g. US NDA)."""
    normalized_domain = canonical_domain(domain)
    jur_label = "United Kingdom" if jurisdiction == "uk" else jurisdiction.title()

    if normalized_domain == "nda_service":
        party_a = _pick_answer(answers, ("party_a", "partyA"), "Disclosing Party")
        party_b = _pick_answer(answers, ("party_b", "partyB"), "Receiving Party")
        term = _pick_answer(answers, ("term_months", "term"), "12")
        auto_renew = _pick_answer(answers, ("auto_renew", "autoRenew"), "No")
        scope = _pick_answer(answers, ("scope",), "the engagement described in the statement of work").rstrip().rstrip(".")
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
