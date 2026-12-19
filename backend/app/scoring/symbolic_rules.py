"""
Deterministic symbolic statutory & semantic rule evaluator over ClauseSemantics.

Catches paraphrased high-risk clauses and jurisdiction-specific statutory
prohibitions (e.g., India ICA s.27 restraint of trade, UK UCTA s.2(1)
death/personal injury exclusion, UK HA1988 s.21 no-fault eviction).
"""
from __future__ import annotations

from app.classification.semantic_extractor import ClauseSemantics
from app.scoring.risk_scorer import RiskFlag


def _pick_citation(grounding: list[dict], preferred_id: str | None = None, *, jurisdiction: str | None = None) -> dict | None:
    if preferred_id:
        for hit in grounding:
            if hit.get("node_id") == preferred_id:
                return hit
        # Provide a deterministic reference stub if not already in top-k grounding
        return {
            "node_id": preferred_id,
            "section_id": preferred_id.split(":")[-1],
            "title": preferred_id,
            "jurisdiction": jurisdiction or preferred_id.split(":")[0],
            "source": "symbolic",
            "score": 1.0,
            "text": "",
        }
    return grounding[0] if grounding else None


def normalize_risk_family(title: str) -> str:
    """Map rule/symbolic flag titles into canonical deduplication families."""
    low = (title or "").lower()
    if any(t in low for t in ("scope", "deliverable")):
        return "scope_modification"
    if any(t in low for t in ("payment", "withhold", "suspend performance")):
        return "payment_withholding"
    if any(t in low for t in ("death", "personal injury", "ucta")):
        return "ucta_death_injury"
    if any(t in low for t in ("restraint of trade", "non-compete", "competing business")):
        return "restraint_of_trade"
    if any(t in low for t in ("section 21", "no-fault eviction", "without court order")):
        return "uk_section_21"
    if any(t in low for t in ("indemn", "unlimited", "liability", "uncapped")):
        return "liability_indemnity"
    if any(t in low for t in ("confidential", "secrecy", "perpetual")):
        return "confidentiality"
    if any(t in low for t in ("personal data", "data protection", "data sharing")):
        return "data_protection"
    if any(t in low for t in ("deposit", "structural", "repairing", "tenancy")):
        return "tenancy_balance"
    if any(t in low for t in ("auto-renewal", "automatic renewal", "termination")):
        return "term_termination"
    return low.strip()


def evaluate_symbolic_rules(
    semantics: ClauseSemantics | None,
    jurisdiction: str | None,
    domain: str | None,
    grounding: list[dict],
) -> list[RiskFlag]:
    """Evaluate symbolic statutory and semantic rules over extracted ClauseSemantics."""
    if semantics is None:
        return []

    jur = (jurisdiction or "").lower()
    dom = (domain or "").lower()
    flags: list[RiskFlag] = []
    idx = semantics.clause_index

    # --- 1. India — Restraint of Trade (ICA s.27) ---
    has_non_compete = (
        (semantics.post_termination_restraint_months or 0) > 0
        or any(ob.action == "non_compete" and not ob.is_negated for ob in semantics.obligations)
    )
    if jur == "india" and has_non_compete:
        cit = _pick_citation(grounding, "india:ICA:27", jurisdiction="india")
        span = next(
            (ob.quote_span for ob in semantics.obligations if ob.action == "non_compete" and ob.quote_span),
            None,
        )
        months_note = (
            f" ({semantics.post_termination_restraint_months} months post-termination)"
            if semantics.post_termination_restraint_months
            else ""
        )
        flags.append(
            RiskFlag(
                clause_index=idx,
                severity="high",
                title="Post-termination restraint of trade (non-compete)",
                body=(
                    f"Imposes a post-termination non-compete / restraint of trade obligation{months_note}. "
                    "Under Section 27 of the Indian Contract Act, 1872, agreements restraining exercise of a lawful "
                    "profession, trade, or business are generally void subject to narrow statutory exceptions."
                ),
                confidence=0.92,
                risk_allocation_standard="control",
                disadvantaged_party="receiving party",
                citation=cit,
                risk_category="statutory_compliance_concern",
                recommendation="Remove post-termination non-compete restrictions or replace with narrowly tailored confidentiality and IP-protection covenants.",
                evidence_status="contextual_reference",
                matched_span=span,
            )
        )

    # --- 2. UK — Void Exclusion of Death or Personal Injury (UCTA s.2(1)) ---
    if jur == "uk" and semantics.excludes_death_or_injury:
        cit = _pick_citation(grounding, "uk:UCTA:2", jurisdiction="uk")
        flags.append(
            RiskFlag(
                clause_index=idx,
                severity="high",
                title="Exclusion of liability for death or personal injury (UCTA s.2(1))",
                body=(
                    "Attempts to exclude or limit liability for death or personal injury caused by negligence. "
                    "Under Section 2(1) of the Unfair Contract Terms Act 1977 (UK), such exclusions are void and unenforceable."
                ),
                confidence=0.95,
                risk_allocation_standard="foreseeability",
                disadvantaged_party="counterparty",
                citation=cit,
                risk_category="statutory_compliance_concern",
                recommendation="Explicitly carve out liability for death or personal injury caused by negligence and fraud from any exclusion or cap.",
                evidence_status="direct_support",
                matched_span=semantics.liability_cap_text or "Excludes liability for death or personal injury",
            )
        )

    # --- 3. UK — Section 21 / No-Fault Eviction (HA 1988 s.21 / RRA 2025) ---
    refs_low = " ".join(semantics.statutory_references).lower()
    term_without_order = any(
        ob.action == "terminate_without_notice" and not ob.is_negated
        and ob.quote_span
        and any(t in ob.quote_span.lower() for t in ("section 21", "no-fault", "without court order"))
        for ob in semantics.obligations
    )
    if jur == "uk" and dom == "rental_tenancy" and ("section 21" in refs_low or term_without_order):
        cit = _pick_citation(grounding, "uk:HA1988:21", jurisdiction="uk")
        span = next(
            (ob.quote_span for ob in semantics.obligations if ob.action == "terminate_without_notice" and ob.quote_span),
            "Section 21 / eviction without court order",
        )
        flags.append(
            RiskFlag(
                clause_index=idx,
                severity="high",
                title="Section 21 / no-fault eviction or termination without court order",
                body=(
                    "References Section 21 eviction or landlord termination without statutory ground / court order. "
                    "Assured tenancy possession recovery requires valid statutory procedure and is amended/reformed "
                    "by the Renters' Rights Act 2025."
                ),
                confidence=0.91,
                risk_allocation_standard="control",
                disadvantaged_party="tenant",
                citation=cit,
                risk_category="statutory_compliance_concern",
                recommendation="Align possession and notice clauses with current statutory grounds and required court-order procedures under the Housing Act 1988 as amended by the Renters' Rights Act 2025.",
                evidence_status="partial_support",
                matched_span=span,
            )
        )

    # --- 4. Cross-Jurisdiction Semantic Predicate Rules ---
    for ob in semantics.obligations:
        if ob.is_negated:
            continue
        if ob.action == "modify_scope" and not ob.is_mutual:
            flags.append(
                RiskFlag(
                    clause_index=idx,
                    severity="high",
                    title="Unilateral scope modification without consent",
                    body="Permits one party to amend or alter deliverables/scope unilaterally without mutual written consent.",
                    confidence=0.84,
                    risk_allocation_standard="control",
                    disadvantaged_party="service provider" if ob.actor == "client" else "receiving party",
                    citation=_pick_citation(grounding),
                    risk_category="contractual_risk",
                    recommendation="Require mutual written change orders detailing fee, schedule, and acceptance impacts.",
                    evidence_status="grounded" if grounding else "evidence_unavailable",
                    matched_span=ob.quote_span,
                )
            )
        elif ob.action == "withhold_payment":
            flags.append(
                RiskFlag(
                    clause_index=idx,
                    severity="high",
                    title="Indefinite payment withholding or forced continuation",
                    body="Allows withholding payments or waives the service provider's right to suspend performance during billing disputes.",
                    confidence=0.88,
                    risk_allocation_standard="control",
                    disadvantaged_party="service provider" if ob.actor in {"client", "service_provider"} else "receiving party",
                    citation=_pick_citation(grounding),
                    risk_category="contractual_risk",
                    recommendation="Limit withholding strictly to good-faith disputed amounts, mandate timely payment of undisputed sums, and preserve suspension rights for uncured arrears.",
                    evidence_status="grounded" if grounding else "evidence_unavailable",
                    matched_span=ob.quote_span,
                )
            )
        elif ob.action == "process_personal_data":
            flags.append(
                RiskFlag(
                    clause_index=idx,
                    severity="high",
                    title="Unrestricted personal data collection & third-party sharing",
                    body="Permits processing, retention, or sharing of personal data without notice, consent, or retention boundaries.",
                    confidence=0.88,
                    risk_allocation_standard="control",
                    disadvantaged_party="receiving party & data principals",
                    citation=_pick_citation(grounding),
                    risk_category="statutory_compliance_concern" if grounding else "contractual_risk",
                    recommendation="Add lawful-purpose limits, explicit notice/consent mechanics, security safeguards, and a retention/deletion schedule.",
                    evidence_status="grounded" if grounding else "evidence_unavailable",
                    matched_span=ob.quote_span,
                )
            )
        elif ob.action in {"repair_structure", "forfeit_deposit"} and dom == "rental_tenancy":
            flags.append(
                RiskFlag(
                    clause_index=idx,
                    severity="high",
                    title=f"Unbalanced tenancy {ob.action.replace('_', ' ')} obligation",
                    body="Shifts structural repair burdens to the tenant or imposes deposit forfeiture / non-protection.",
                    confidence=0.85,
                    risk_allocation_standard="control",
                    disadvantaged_party="tenant",
                    citation=_pick_citation(grounding),
                    risk_category="statutory_compliance_concern" if grounding else "contractual_risk",
                    recommendation="Verify mandatory landlord repairing obligations and statutory deposit protection requirements.",
                    evidence_status="grounded" if grounding else "evidence_unavailable",
                    matched_span=ob.quote_span,
                )
            )

    if semantics.liability_cap in {"uncapped", "excluded_all"} and (
        any(not ob.is_mutual for ob in semantics.obligations) or semantics.fault_required is False or not semantics.obligations
    ):
        flags.append(
            RiskFlag(
                clause_index=idx,
                severity="high",
                title="Unlimited, one-sided indemnification & liability exposure",
                body="Imposes uncapped liability or excludes all counterparty liability without a mutual monetary cap.",
                confidence=0.90,
                risk_allocation_standard="foreseeability",
                disadvantaged_party="receiving party",
                citation=_pick_citation(grounding),
                risk_category="statutory_compliance_concern" if grounding else "contractual_risk",
                recommendation="Introduce a mutual aggregate liability cap and limit indemnity to proven fault or third-party claims.",
                checklist_note="Provision is present, but liability is stated as unlimited or unilaterally excluded without a protective cap.",
                evidence_status="grounded" if grounding else "evidence_unavailable",
                matched_span=semantics.liability_cap_text,
            )
        )

    if semantics.is_perpetual or semantics.covers_public_information:
        flags.append(
            RiskFlag(
                clause_index=idx,
                severity="high",
                title="Perpetual, overbroad & non-reciprocal confidentiality",
                body="Imposes indefinite confidentiality duration or covers publicly available information.",
                confidence=0.86,
                risk_allocation_standard="reliance",
                disadvantaged_party="receiving party",
                citation=_pick_citation(grounding),
                risk_category="statutory_compliance_concern" if grounding else "contractual_risk",
                recommendation="Exclude public-domain/independently developed information and cap survival to a reasonable period (e.g., 3–5 years).",
                evidence_status="grounded" if grounding else "evidence_unavailable",
                matched_span=next((ob.quote_span for ob in semantics.obligations if ob.action == "keep_confidential"), None),
            )
        )

    return flags
