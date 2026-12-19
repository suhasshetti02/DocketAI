"""
Role-aware ("My Role") risk perspective adapter (Phase 4).

Adjusts effective severity and exposure_status on pipeline risk flags based on
which party the user represents, while ALWAYS preserving base_severity and
never suppressing statutory unenforceability risks to "low".
"""
from __future__ import annotations

from app.config import canonical_domain, canonical_party_role

_STATUTORY_NODE_HINTS = ("ucta", "ica:27", "ha1988:21", "dpdp", "rra:", "cra:", "lta:11")


def _party_role_label(role: str) -> str:
    return {
        "disclosing_party": "Disclosing Party / Client",
        "receiving_party": "Receiving Party / Service Provider",
        "landlord": "Landlord",
        "tenant": "Tenant",
        "neutral": "Neutral",
    }.get(role, role.replace("_", " ").title())


def _resolve_disadvantaged_roles(flag: dict, domain: str) -> set[str]:
    """Map flag disadvantaged_party (and minimal clause fallback) to canonical role identifiers."""
    raw = (flag.get("disadvantaged_party") or "").strip().lower()
    if not raw or raw in {"neither party", "uncertain", "none"}:
        return set()

    if domain == "nda_service":
        roles: set[str] = set()
        if any(k in raw for k in ("receiving party", "receiver", "service provider", "vendor", "supplier", "consultant")):
            roles.add("receiving_party")
        if any(k in raw for k in ("disclosing party", "discloser", "client")):
            roles.add("disclosing_party")
        if not roles and raw == "counterparty":
            text_low = (flag.get("clause_text") or "").lower()
            if any(k in text_low for k in ("disclosing party may", "client may", "disclosing party accepts no liability", "receiving party shall")):
                roles.add("receiving_party")
            elif any(k in text_low for k in ("receiving party may", "service provider may", "supplier may", "disclosing party shall")):
                roles.add("disclosing_party")
        return roles

    if domain == "rental_tenancy":
        roles = set()
        if any(k in raw for k in ("tenant", "lessee", "occupier")):
            roles.add("tenant")
        if any(k in raw for k in ("landlord", "lessor")):
            roles.add("landlord")
        if not roles and raw == "counterparty":
            text_low = (flag.get("clause_text") or "").lower()
            if any(k in text_low for k in ("landlord may", "tenant shall")):
                roles.add("tenant")
            elif any(k in text_low for k in ("tenant may", "landlord shall")):
                roles.add("landlord")
        return roles

    return set()


def _is_statutory_risk(flag: dict) -> bool:
    if flag.get("risk_category") == "statutory_compliance_concern":
        return True
    citation = flag.get("citation") or {}
    node_id = str(citation.get("node_id") or "").lower()
    title_low = str(flag.get("title") or "").lower()
    if flag.get("evidence_status") == "direct_support" and (
        any(h in node_id for h in _STATUTORY_NODE_HINTS)
        or any(h in title_low for h in ("ucta", "section 21", "restraint of trade", "dpdp", "data protection"))
    ):
        return True
    return False


def apply_role_perspective(flags: list[dict], party_role: str, domain: str) -> list[dict]:
    """Return updated flag dicts annotated with base_severity, exposure_status, and role_impact_summary."""
    norm_domain = canonical_domain(domain)
    role = canonical_party_role(party_role, norm_domain)
    role_label = _party_role_label(role)
    counterparty_map = {
        "disclosing_party": "receiving_party",
        "receiving_party": "disclosing_party",
        "landlord": "tenant",
        "tenant": "landlord",
    }

    adapted: list[dict] = []
    for original in flags:
        flag = dict(original)
        base_sev = flag.get("base_severity") or flag.get("severity", "low")
        flag["base_severity"] = base_sev

        if role == "neutral":
            flag["exposure_status"] = "balanced" if base_sev == "low" else "neutral"
            flag["severity"] = base_sev
            flag["role_impact_summary"] = None
            adapted.append(flag)
            continue

        if base_sev in {"low", "uncertain"} or flag.get("risk_category") == "balanced":
            flag["severity"] = base_sev
            flag["exposure_status"] = "balanced" if base_sev == "low" else "neutral"
            flag["role_impact_summary"] = (
                None if base_sev == "uncertain" else f"Balanced provision with no elevated asymmetry for {role_label}."
            )
            adapted.append(flag)
            continue

        disadvantaged = _resolve_disadvantaged_roles(flag, norm_domain)
        counterparty = counterparty_map.get(role)

        if role in disadvantaged:
            flag["severity"] = base_sev
            flag["exposure_status"] = "adverse"
            flag["role_impact_summary"] = (
                f"Direct exposure for {role_label}: this clause places elevated contractual or statutory "
                "risk on your side and should be negotiated before execution."
            )
        elif counterparty and counterparty in disadvantaged:
            if _is_statutory_risk(flag):
                flag["severity"] = "medium" if base_sev == "high" else base_sev
                flag["exposure_status"] = "unenforceable_risk"
                flag["role_impact_summary"] = (
                    f"Drafted in favor of {role_label}, but raises statutory unenforceability or regulatory "
                    "compliance risk — a court or regulator may strike down or penalize this provision."
                )
            else:
                flag["severity"] = "low"
                flag["exposure_status"] = "favorable_to_you"
                flag["role_impact_summary"] = (
                    f"Commercially favorable to {role_label}: shifts leverage onto the counterparty, "
                    "though expect negotiation pushback during redlining."
                )
        else:
            flag["severity"] = base_sev
            flag["exposure_status"] = "neutral"
            flag["role_impact_summary"] = (
                f"Applies generally or affects an external party; verify impact on {role_label} manually."
            )

        adapted.append(flag)

    return adapted
