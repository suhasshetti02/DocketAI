"""
Missing-clause and protective-provision detection against jurisdiction x domain checklists.
"""
import json

from app.config import CHECKLISTS_DIR, canonical_domain, canonical_jurisdiction

_CHECKLIST_SYNONYMS: dict[str, set[str]] = {
    "Confidentiality": {"Confidentiality"},
    "Term & Termination": {"Term & Termination", "Termination", "Term & Renewal", "Auto-Renewal", "Contract Duration"},
    "Scope of Services": {"Scope of Services", "Scope"},
    "Payment Terms": {"Payment Terms", "Payment"},
    "Indemnification": {"Indemnification"},
    "Limitation of Liability": {"Limitation of Liability", "Liability"},
    "Governing Law": {"Governing Law", "Governing Law (England & Wales / Scotland / NI)"},
    "Governing Law (England & Wales / Scotland / NI)": {"Governing Law", "Governing Law (England & Wales / Scotland / NI)"},
    "Dispute Resolution": {"Dispute Resolution"},
    "Return/Destruction of Materials on Termination": {"Return/Destruction of Materials on Termination"},
    "Non-Solicitation": {"Non-Solicitation"},
    "Rent Amount & Due Date": {"Rent Amount & Due Date"},
    "Security Deposit": {"Security Deposit", "Deposit Protection Scheme Reference"},
    "Deposit Protection Scheme Reference": {"Deposit Protection Scheme Reference"},
    "Term & Renewal": {"Term & Renewal", "Term & Termination", "Termination"},
    "Maintenance Responsibility": {"Maintenance Responsibility", "Repairing Obligations"},
    "Repairing Obligations": {"Repairing Obligations", "Maintenance Responsibility"},
    "Termination & Notice Period": {"Termination & Notice Period", "Term & Termination", "Termination"},
    "Utilities & Additional Charges": {"Utilities & Additional Charges"},
    "Subletting Restrictions": {"Subletting Restrictions"},
    "Unfair Terms Check (Consumer Rights Act 2015 Sch. 2)": {"Indemnification", "Limitation of Liability", "Term & Termination"},
}

_STATUTORY_SENSITIVE_ITEMS: set[str] = {
    "Deposit Protection Scheme Reference",
    "Unfair Terms Check (Consumer Rights Act 2015 Sch. 2)",
    "Governing Law",
    "Governing Law (England & Wales / Scotland / NI)",
    "Security Deposit",
}


def load_checklist(jurisdiction: str, domain: str) -> list[str]:
    """Load starter/draft required clause checklist for jurisdiction x domain."""
    normalized_jurisdiction = canonical_jurisdiction(jurisdiction)
    normalized_domain = canonical_domain(domain)
    path = CHECKLISTS_DIR / f"{normalized_jurisdiction}__{normalized_domain}.json"
    with open(path, encoding="utf-8") as f:
        return json.load(f)["required_clause_types"]


def _matches_requirement(req: str, present_types: set[str]) -> bool:
    accepted = _CHECKLIST_SYNONYMS.get(req, {req})
    return bool(present_types & accepted)


_SERVICE_ONLY_ITEMS: set[str] = {"Scope of Services", "Payment Terms"}


def find_missing_clauses(
    jurisdiction: str,
    domain: str,
    present_clause_types: set[str],
    *,
    is_standalone_nda: bool = False,
) -> list[str]:
    """Return genuinely absent applicable checklist clause categories."""
    required = load_checklist(jurisdiction, domain)
    return [
        req
        for req in required
        if not (is_standalone_nda and req in _SERVICE_ONLY_ITEMS)
        and not _matches_requirement(req, present_clause_types)
    ]


def analyze_checklist_coverage(
    jurisdiction: str,
    domain: str,
    present_clause_types: set[str],
    flags: list[dict],
    *,
    is_standalone_nda: bool = False,
) -> dict:
    """Distinguish present_adequate, present_risky, missing, uncertain, and not_applicable items."""
    required = load_checklist(jurisdiction, domain)
    present_items: list[dict] = []
    missing_items: list[dict] = []
    not_applicable_items: list[dict] = []

    for req in required:
        if is_standalone_nda and req in _SERVICE_ONLY_ITEMS and not _matches_requirement(req, present_clause_types):
            not_applicable_items.append(
                {
                    "item": req,
                    "status": "not_applicable",
                    "note": "Not applicable to a standalone NDA without service delivery or fee obligations.",
                }
            )
            continue

        accepted = _CHECKLIST_SYNONYMS.get(req, {req})
        matched = bool(present_clause_types & accepted)
        if not matched:
            level = (
                "statutory_recommended"
                if req in _STATUTORY_SENSITIVE_ITEMS
                else "recommended_protection"
            )
            missing_items.append(
                {
                    "item": req,
                    "requirementLevel": level,
                    "reason": "Not detected in segmented contract headings or clause text.",
                }
            )
            continue

        # Check whether matched clause carries elevated risk or lacks protective cap
        matching_flags = [
            f
            for f in flags
            if set(f.get("clause_types") or [f.get("clause_type")]) & accepted
        ]
        severe = [f for f in matching_flags if f.get("base_severity", f.get("severity")) in {"high", "medium"}]
        if severe:
            note = severe[0].get("checklist_note") or (
                "Clause is present in the agreement, but flagged provisions create material exposure."
            )
            present_items.append(
                {"item": req, "status": "present_risky", "note": note}
            )
        elif not matching_flags or any(f.get("severity") == "uncertain" for f in matching_flags):
            present_items.append({"item": req, "status": "uncertain",
                                  "note": "Possible coverage. The operative obligation could not be established."})
        else:
            present_items.append(
                {"item": req, "status": "present", "note": "Detected in contract text."}
            )

    return {
        "present": present_items,
        "missing": missing_items,
        "notApplicable": not_applicable_items,
    }
