"""
Server-enforced public demonstration policy.

Enabled ONLY when DOCKET_PUBLIC_DEMO=1. Local development mode (default 0)
remains completely unrestricted. Never logs contract bodies or secrets.
"""
from __future__ import annotations

import hashlib
import os
import re

DEMO_SAMPLES: dict[str, str] = {
    "india_nda_onesided": "\n".join([
        "Non-disclosure agreement",
        "Bengaluru, Karnataka, India | Effective 1 January 2027",
        "",
        "1. Parties and purpose",
        "Copper Finch Labs Pvt Ltd and Lakepine Systems Pvt Ltd will evaluate a joint inventory forecasting project. Either party may disclose information for this evaluation.",
        "",
        "2. Confidential information",
        "Confidential information includes non-public source code, pricing, customer lists and design notes shared during the evaluation.",
        "",
        "3. Scope of restrictions",
        "Lakepine shall treat even public information and its own independently developed designs as confidential.",
        "",
        "4. Use and disclosure",
        "Each recipient shall use confidential information only for the evaluation. Disclosure required by law is permitted.",
        "",
        "5. Duration and termination",
        "Copper Finch may terminate this agreement without notice. Lakepine cannot terminate it. Lakepine's confidentiality obligations continue indefinitely.",
        "",
        "6. Return or destruction",
        "Within 15 days after termination, each recipient shall return or destroy confidential materials, except copies it must retain by law.",
        "",
        "7. Liability",
        "Each party's aggregate liability under this agreement is limited to INR 500,000. Neither party is liable for indirect losses.",
        "",
        "8. Indemnification",
        "Lakepine shall indemnify Copper Finch for all losses regardless of fault. Lakepine has unlimited liability for these claims, including indirect losses.",
        "",
        "9. Governing law and disputes",
        "Indian law governs this agreement. The parties will negotiate for 15 days before referring unresolved disputes to the courts in Bengaluru.",
    ]),
    "uk_services_conflicts": "\n".join([
        "Software services agreement",
        "Manchester, England, UK | Effective 1 January 2027",
        "",
        "1. Parties and term",
        "Harbour Kite Ltd (Client) engages Elm Signal Ltd (Provider) from 1 January to 30 June 2027 to develop a stock reporting dashboard.",
        "",
        "2. Scope of services",
        "The Provider will deliver a dashboard and monthly updates. The Client may change the scope without written consent and without adjusting the fee.",
        "",
        "3. Fees and payment",
        "The Client shall pay GBP 4,800 per month. All undisputed invoices must be paid within 30 days of receipt.",
        "",
        "4. Confidentiality",
        "Both parties shall restrict access to project data to assigned staff and delete the other party's files within 14 days of termination.",
        "",
        "5. Liability",
        "Each party's aggregate liability is limited to GBP 12,000. Neither party shall be liable for indirect losses.",
        "",
        "6. Termination",
        "Either party may terminate for convenience by giving 30 days' written notice.",
        "",
        "7. Billing schedule",
        "The Client must pay all undisputed invoices within 60 days of receipt.",
        "",
        "8. Notice schedule",
        "Either party may terminate for convenience by giving 90 days' written notice.",
        "",
        "9. Governing law",
        "The laws of England and Wales govern this agreement. The courts of England and Wales will hear unresolved disputes.",
    ]),
    "india_tenancy_balanced": "\n".join([
        "Residential tenancy agreement",
        "Bengaluru, Karnataka, India | Effective 1 January 2027",
        "",
        "1. Parties and premises",
        "Mira Sen, the Landlord, rents Flat 4B, 17 Fictional Grove, Bengaluru, to Dev Rao, the Tenant, for residential use only.",
        "",
        "2. Term",
        "The tenancy runs from 1 January to 31 December 2027. Renewal requires both parties' written agreement at least 30 days before expiry.",
        "",
        "3. Rent and due date",
        "The Tenant shall pay INR 28,000 per month by bank transfer on or before the fifth day of each month.",
        "",
        "4. Security deposit",
        "The Tenant shall pay INR 56,000 before taking possession. The Landlord shall refund it within 21 days of handover, less documented arrears or damage beyond ordinary wear.",
        "",
        "5. Maintenance and repairs",
        "The Landlord shall maintain the structure and plumbing. The Tenant shall report leaks promptly and pay for damage caused by the Tenant or guests.",
        "",
        "6. Utilities",
        "The Tenant pays metered electricity and water charges. The Landlord pays building association fees.",
        "",
        "7. Subletting and access",
        "The Tenant may not sublet without prior written consent. Except in emergencies, the Landlord shall give 48 hours' notice before entering.",
        "",
        "8. Termination",
        "Either party may end the tenancy with 60 days' written notice. The Tenant shall return all keys at handover.",
        "",
        "9. Governing law",
        "The parties select the laws applicable in Karnataka, India, and the courts in Bengaluru for unresolved disputes.",
    ]),
}


def _norm(text: str) -> str:
    return re.sub(r"\r\n?", "\n", text or "").strip()


def _sha256(text: str) -> str:
    return hashlib.sha256(_norm(text).encode("utf-8")).hexdigest()


_APPROVED_HASHES: frozenset[str] = frozenset(_sha256(t) for t in DEMO_SAMPLES.values())
_APPROVED_NORM_TEXTS: tuple[str, ...] = tuple(_norm(t) for t in DEMO_SAMPLES.values())


def is_public_demo() -> bool:
    return os.getenv("DOCKET_PUBLIC_DEMO", "0").strip() == "1"


def is_approved_sample_text(text: str | None) -> bool:
    if not text:
        return False
    return _sha256(text) in _APPROVED_HASHES


def is_approved_sample_clause(clause_text: str | None) -> bool:
    """Allow redline preview only for clauses belonging to an approved sample."""
    norm = re.sub(r"\s+", " ", (clause_text or "")).strip()
    if len(norm) < 10:
        return False
    return any(norm in re.sub(r"\s+", " ", sample) for sample in _APPROVED_NORM_TEXTS)
