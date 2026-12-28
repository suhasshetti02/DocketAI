"""Phase 4 regression tests: cross-clause contradictions, role-aware scoring, and placeholder key guard."""
import asyncio
import io
from pathlib import Path

import pytest
from fastapi import HTTPException, UploadFile

from app.api.report_serializer import serialize_report
from app.api.routes_check import check_contract
from app.api.routes_draft import DraftRequest, draft_contract
from app.llm.gemini_client import is_gemini_enabled
from app.pipeline import run_pipeline

DEMO_DIR = Path(__file__).resolve().parents[2] / "demo_contracts"


@pytest.mark.parametrize(
    "bad_key",
    [
        "",
        "REPLACE_ME",
        "your_gemini_api_key_here",
        "YOUR_API_KEY_HERE",
        "changeme",
        "none",
        "null",
        "short123",
    ],
)
def test_placeholder_api_keys_rejected(bad_key, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", bad_key)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    from app.provider_policy import request_scope
    monkeypatch.setenv("DOCKET_ALLOW_CLOUD", "1")
    with request_scope(consent=True):
        assert is_gemini_enabled() is False


def test_liability_cap_vs_uncapped_indemnity_conflict_and_graph_edge():
    contract = (
        "MUTUAL SERVICES AGREEMENT\n\n"
        "This agreement is between Alpha Pvt Ltd and Beta LLP in Bengaluru, India.\n\n"
        "1. Scope of Services\n"
        "Service Provider shall deliver software modules as agreed in writing.\n\n"
        "2. Confidentiality\n"
        "Both parties shall keep confidential information secret for 3 years.\n\n"
        "3. Payment Terms\n"
        "Client shall pay invoices within 30 days of receipt.\n\n"
        "4. Limitation of Liability\n"
        "Each party's aggregate liability is capped at total fees paid in the preceding 12 months.\n\n"
        "5. Data Protection\n"
        "Personal data shall be processed in accordance with Indian law.\n\n"
        "6. Indemnification\n"
        "Receiving Party shall indemnify Disclosing Party against all third-party losses without limit.\n\n"
        "7. Governing Law\n"
        "This agreement is governed by the laws of India with courts of Bengaluru having jurisdiction.\n"
    )
    res = run_pipeline(contract, "india", "nda_service")
    report = serialize_report(res, "india", "nda_service")

    conflict_types = [c["conflictType"] for c in report["conflicts"]]
    assert "LIABILITY_CAP_VS_UNCAPPED_INDEMNITY" in conflict_types
    assert report["summary"]["conflicts"] >= 1

    edge_types = [e for e in report["contractGraph"]["edges"] if e.get("type") == "CONFLICTS_WITH"]
    assert edge_types, "Expected CONFLICTS_WITH edge in contractGraph.edges"
    assert any(e.get("conflict_type") == "LIABILITY_CAP_VS_UNCAPPED_INDEMNITY" for e in edge_types)


def test_subordinated_indemnity_does_not_false_positive():
    contract = (
        "1. Limitation of Liability\n"
        "Each party's aggregate liability is capped at fees paid in the preceding 12 months.\n\n"
        "2. Indemnification\n"
        "Subject to the aggregate liability cap, Service Provider shall indemnify Client for proven breach.\n"
    )
    res = run_pipeline(contract, "india", "nda_service")
    assert all(c["conflict_type"] != "LIABILITY_CAP_VS_UNCAPPED_INDEMNITY" for c in res.conflicts)


def test_payment_deadline_conflict():
    contract = (
        "1. Scope\n"
        "Supplier shall provide consulting services.\n\n"
        "2. Payment Terms\n"
        "Client shall pay invoices within 30 days of submission.\n\n"
        "3. Additional Payment Condition\n"
        "All milestone payment shall be completed within 60 days of delivery.\n"
    )
    res = run_pipeline(contract, "india", "nda_service")
    assert any(c["conflict_type"] == "PAYMENT_DEADLINE_CONFLICT" for c in res.conflicts)


def test_notice_period_conflict_vs_balanced_zero_conflicts():
    conflicting = (
        "1. Term and Termination\n"
        "Either party may terminate this Agreement upon 7 days written notice.\n\n"
        "2. Termination Notice Override\n"
        "Termination for convenience requires 60 days prior written notice.\n"
    )
    res_bad = run_pipeline(conflicting, "india", "nda_service")
    assert any(c["conflict_type"] == "NOTICE_PERIOD_CONFLICT" for c in res_bad.conflicts)

    balanced_text = (DEMO_DIR / "02_india_nda_balanced.txt").read_text(encoding="utf-8")
    res_bal = run_pipeline(balanced_text, "india", "nda_service")
    assert res_bal.conflicts == [], f"Unexpected false-positive conflicts on balanced NDA: {res_bal.conflicts}"


def test_governing_law_and_venue_conflict():
    contract = (
        "1. Scope\n"
        "Supplier shall deliver advisory reports.\n\n"
        "2. Governing Law\n"
        "This Agreement shall be governed by the laws of India and the courts of Bengaluru shall have jurisdiction.\n\n"
        "3. Dispute Venue\n"
        "This Agreement shall be governed by the laws of England and Wales and the courts of London shall have exclusive jurisdiction.\n"
    )
    res = run_pipeline(contract, "india", "nda_service")
    assert any(c["conflict_type"] == "GOVERNING_LAW_OR_VENUE_CONFLICT" for c in res.conflicts)


def test_term_and_auto_renewal_conflict():
    contract = (
        "1. Term\n"
        "This Agreement shall remain effective for twelve months and shall not renew automatically.\n\n"
        "2. Renewal\n"
        "At the end of each period, this Agreement shall renew automatically for another year.\n"
    )
    res = run_pipeline(contract, "india", "nda_service")
    assert any(c["conflict_type"] == "TERM_OR_RENEWAL_CONFLICT" for c in res.conflicts)


def test_confidentiality_and_deposit_conflicts():
    nda = (
        "1. Confidentiality\n"
        "Both parties shall keep confidential information secret for 3 years, excluding public domain information.\n\n"
        "2. Trade Secrets\n"
        "The Receiving Party shall keep all confidential information secret forever, including information already publicly available.\n"
    )
    res_nda = run_pipeline(nda, "india", "nda_service")
    assert any(c["conflict_type"] == "CONFIDENTIALITY_OR_DEPOSIT_CONFLICT" for c in res_nda.conflicts)

    lease = (
        "1. Security Deposit\n"
        "Tenant shall pay a refundable security deposit of INR 50,000 before move-in.\n\n"
        "2. Deposit Refund\n"
        "The security deposit of INR 1,00,000 shall be refunded within 30 days of handover.\n"
    )
    res_lease = run_pipeline(lease, "india", "rental_tenancy")
    assert any(c["conflict_type"] == "CONFIDENTIALITY_OR_DEPOSIT_CONFLICT" for c in res_lease.conflicts)


def test_role_aware_scoring_nda_unfavorable():
    text = (DEMO_DIR / "01_india_nda_unfavorable.txt").read_text(encoding="utf-8")

    recv_report = serialize_report(run_pipeline(text, "india", "nda_service", party_role="receiving_party"), "india", "nda_service")
    disc_report = serialize_report(run_pipeline(text, "india", "nda_service", party_role="disclosing_party"), "india", "nda_service")

    recv_flags = [f for fs in recv_report["stages"].values() for f in fs]
    disc_flags = [f for fs in disc_report["stages"].values() for f in fs]

    assert recv_report["partyRole"] == "receiving_party"
    assert disc_report["partyRole"] == "disclosing_party"

    # Commercial unilateral scope/payment stay high & adverse for receiving_party
    scope_recv = next(f for f in recv_flags if "scope" in f["title"].lower())
    pay_recv = next(f for f in recv_flags if "payment" in f["title"].lower())
    assert scope_recv["severity"] == "high"
    assert scope_recv["exposureStatus"] == "adverse"
    assert pay_recv["severity"] == "high"
    assert pay_recv["exposureStatus"] == "adverse"

    # For disclosing_party, purely commercial unilateral risks shift to low / favorable_to_you while preserving baseSeverity
    scope_disc = next(f for f in disc_flags if "scope" in f["title"].lower())
    pay_disc = next(f for f in disc_flags if "payment" in f["title"].lower())
    assert scope_disc["severity"] == "low"
    assert scope_disc["baseSeverity"] == "high"
    assert scope_disc["exposureStatus"] == "favorable_to_you"
    assert pay_disc["severity"] == "low"
    assert pay_disc["baseSeverity"] == "high"
    assert pay_disc["exposureStatus"] == "favorable_to_you"

    # Statutory compliance risk (e.g. DPDP / Data Protection) stays medium unenforceable_risk for disclosing_party
    dp_disc = next(f for f in disc_flags if "personal data" in f["title"].lower())
    if dp_disc["riskCategory"] == "statutory_compliance_concern":
        assert dp_disc["exposureStatus"] == "unenforceable_risk"
        assert dp_disc["severity"] == "medium"
        assert dp_disc["baseSeverity"] == "high"

    # High count must drop sharply for disclosing_party relative to receiving_party
    assert disc_report["summary"]["high"] < recv_report["summary"]["high"]


def test_role_aware_scoring_uk_tenancy():
    text = (DEMO_DIR / "06_uk_rental_tenancy.txt").read_text(encoding="utf-8")

    tenant_rep = serialize_report(run_pipeline(text, "uk", "rental_tenancy", party_role="tenant"), "uk", "rental_tenancy")
    landlord_rep = serialize_report(run_pipeline(text, "uk", "rental_tenancy", party_role="landlord"), "uk", "rental_tenancy")

    tenant_flags = [f for fs in tenant_rep["stages"].values() for f in fs]
    landlord_flags = [f for fs in landlord_rep["stages"].values() for f in fs]

    assert any(f["exposureStatus"] == "adverse" and f["severity"] == "high" for f in tenant_flags)
    assert any(f["exposureStatus"] == "unenforceable_risk" and f["severity"] == "medium" for f in landlord_flags)
    assert landlord_rep["summary"]["high"] < tenant_rep["summary"]["high"]


def test_api_party_role_accept_and_reject():
    bal_bytes = (DEMO_DIR / "02_india_nda_balanced.txt").read_bytes()
    unfav_bytes = (DEMO_DIR / "01_india_nda_unfavorable.txt").read_bytes()

    # /api/check default neutral
    resp_default = asyncio.run(
        check_contract("india", "nda_service", UploadFile(filename="balanced.txt", file=io.BytesIO(bal_bytes)))
    )
    assert resp_default["partyRole"] == "neutral"

    # /api/check alias 'vendor' -> 'receiving_party'
    resp_role = asyncio.run(
        check_contract(
            "india",
            "nda_service",
            UploadFile(filename="unfav.txt", file=io.BytesIO(unfav_bytes)),
            party_role="vendor",
        )
    )
    assert resp_role["partyRole"] == "receiving_party"

    # /api/check rejects invalid role for domain
    with pytest.raises(HTTPException) as exc_check:
        asyncio.run(
            check_contract(
                "india",
                "nda_service",
                UploadFile(filename="balanced.txt", file=io.BytesIO(bal_bytes)),
                party_role="tenant",
            )
        )
    assert exc_check.value.status_code == 400
    assert "INVALID_PARTY_ROLE" in str(exc_check.value.detail)

    # /api/draft accepts valid role and rejects invalid role
    draft_ok = asyncio.run(
        draft_contract(
            DraftRequest(
                jurisdiction="uk",
                domain="rental_tenancy",
                party_role="tenant",
                answers={
                    "landlord": "Crown Estates",
                    "tenant": "Oliver Bennett",
                    "term_months": 12,
                    "deposit_amount": "GBP 1200",
                    "renewal_notice_days": 30,
                },
            )
        )
    )
    assert draft_ok["report"]["partyRole"] == "tenant"

    with pytest.raises(HTTPException) as exc_draft:
        asyncio.run(
            draft_contract(
                DraftRequest(
                    jurisdiction="uk",
                    domain="rental_tenancy",
                    party_role="disclosing_party",
                    answers={
                        "landlord": "Crown Estates",
                        "tenant": "Oliver Bennett",
                        "term_months": 12,
                        "deposit_amount": "GBP 1200",
                        "renewal_notice_days": 30,
                    },
                )
            )
        )
    assert exc_draft.value.status_code == 400
    assert "INVALID_PARTY_ROLE" in str(exc_draft.value.detail)


@pytest.mark.parametrize(
    "filename,jurisdiction,domain,expect_zero_conflicts",
    [
        ("01_india_nda_unfavorable.txt", "india", "nda_service", False),
        ("02_india_nda_balanced.txt", "india", "nda_service", True),
        ("03_india_services_agreement.txt", "india", "nda_service", True),
        ("04_india_rental_tenancy.txt", "india", "rental_tenancy", True),
        ("05_uk_nda_service.txt", "uk", "nda_service", True),
        ("06_uk_rental_tenancy.txt", "uk", "rental_tenancy", False),
        ("07_india_missing_clauses.txt", "india", "nda_service", True),
        ("08_india_present_inadequate.txt", "india", "nda_service", True),
    ],
)
def test_demo_contracts_clean_execution_and_no_false_positives(
    filename, jurisdiction, domain, expect_zero_conflicts
):
    text = (DEMO_DIR / filename).read_text(encoding="utf-8")
    res = run_pipeline(text, jurisdiction, domain)
    assert res.clauses_reviewed >= 1
    if expect_zero_conflicts:
        assert res.conflicts == [], f"Unexpected conflicts in {filename}: {res.conflicts}"


def test_scoped_graph_paths_and_conditional_priority():
    from app.graph.build_dynamic_graph import related_clauses
    import networkx as nx

    text = ('1. The Client shall pay the Supplier GBP 100 within 30 days.\n'
            '2. Subject to Clause 1, the Client shall pay the Supplier GBP 100 within 60 days.\n'
            '3. Notwithstanding Clause 2, the Client may inspect records under Clause 4.\n'
            '4. The Supplier shall comply with Clause 3.')
    result = run_pipeline(text, "uk", "nda_service")
    payload = result.contract_graph
    assert not result.conflicts
    assert payload["comparisonCounts"]["conditional_exception"] == 1
    g = nx.MultiDiGraph()
    for edge in payload["edges"]:
        assert edge["origin"] in {"explicit", "inferred"}
        g.add_edge(edge["source"], edge["target"], type=edge["type"])
    assert 0 not in related_clauses(g, 2, hops=1)
    paths = related_clauses(g, 2)
    assert paths[0] == [("EXCEPTION_TO", "clause:1"), ("SUBJECT_TO", "clause:0")]
    assert 2 not in paths and len(related_clauses(g, 2, limit=1)) == 1
    assert {"BENEFITS", "HAS_AMOUNT", "HAS_DEADLINE", "PERMITS"} <= {e["type"] for e in payload["edges"]}


def test_distinct_payment_events_and_opposed_permissions():
    for pair in [
        "Payment must be made within 30 days.\nDisputed invoices may be resolved within 60 days.",
        "The client shall pay invoices within 30 days.\nThe supplier shall pay invoices within 60 days.",
    ]:
        assert not run_pipeline(pair, "india", "nda_service").conflicts
    clauses = ["The landlord may use Section 21 to evict the tenant.",
               "The landlord shall not use Section 21 to evict the tenant."]
    result = run_pipeline("\n".join(clauses), "uk", "rental_tenancy")
    conflict = next(c for c in result.conflicts if c["conflict_type"] == "MODALITY_CONFLICT")
    assert conflict["assessment"] == "direct_contradiction"
    assert [conflict["clause_a_excerpt"], conflict["clause_b_excerpt"]] == clauses
    survival = "Confidentiality shall survive termination for {} years."
    assert run_pipeline(survival.format(2) + "\n" + survival.format(3), "india", "nda_service").conflicts


def test_units_and_expiry_do_not_collapse():
    text = "The client shall pay within 10 business days.\nThe client shall pay within 10 calendar days."
    pair = run_pipeline(text, "india", "nda_service").conflicts[0]
    assert pair["value_a"] == "10 business days" and pair["value_b"] == "10 calendar days"
    assert pair["assessment"] == "potential_inconsistency"
    expiry = "The agreement automatically renews each year.\nThe agreement expires without renewal."
    assert run_pipeline(expiry, "india", "nda_service").conflicts
