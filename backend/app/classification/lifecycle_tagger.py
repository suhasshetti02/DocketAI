"""
Stage 2d — Lifecycle-stage tagging (signing / performance / termination).
"""
from typing import Literal

Stage = Literal["signing", "performance", "termination"]

RULE_BASED_STAGE_MAP: dict[str, Stage] = {
    "Parties & Recitals": "signing",
    "Signature Block": "signing",
    "Effective Date": "signing",
    "Governing Law": "signing",
    "Governing Law (England & Wales / Scotland / NI)": "signing",
    "Security Deposit": "signing",
    "Deposit Protection Scheme Reference": "signing",
    "Scope of Services": "performance",
    "Payment Terms": "performance",
    "Confidentiality": "performance",
    "Indemnification": "performance",
    "Limitation of Liability": "performance",
    "Data Protection": "performance",
    "Intellectual Property": "performance",
    "Rent Amount & Due Date": "performance",
    "Repairing Obligations": "performance",
    "Maintenance Responsibility": "performance",
    "Utilities & Additional Charges": "performance",
    "Subletting Restrictions": "performance",
    "Term & Termination": "termination",
    "Termination": "termination",
    "Auto-Renewal": "termination",
    "Term & Renewal": "termination",
    "Termination & Notice Period": "termination",
    "Dispute Resolution": "termination",
    "Return/Destruction of Materials on Termination": "termination",
    "Non-Solicitation": "termination",
}


def tag_lifecycle_stage(clause_type: str, clause_text: str) -> Stage:
    """Map clause category and text cues to Signing, Performance, or Termination."""
    if clause_type in RULE_BASED_STAGE_MAP:
        return RULE_BASED_STAGE_MAP[clause_type]
    lowered = (clause_text or "").lower()
    if any(token in lowered for token in ["termination", "terminate", "expire", "renew", "arbitration"]):
        return "termination"
    if any(token in lowered for token in ["effective date", "signature", "governing law", "entered into"]):
        return "signing"
    return "performance"
