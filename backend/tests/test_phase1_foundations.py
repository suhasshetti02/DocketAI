import asyncio
import io

import pytest
from fastapi import HTTPException, UploadFile

from app.api import routes_check
from app.pipeline import run_pipeline
from app.retrieval import faiss_index
from app.scoring.risk_scorer import score_clause_risks
from scripts import extract_statute_sections_uk


def test_negated_payment_and_liability_do_not_trigger_high_risk():
    pay_flags = score_clause_risks(
        "The client shall not withhold any payment indefinitely during the term.",
        "Payment Terms",
        [],
        clause_types=["Payment Terms"],
    )
    assert all(f.severity != "high" for f in pay_flags)

    liab_flags = score_clause_risks(
        "The supplier's liability shall not be unlimited under any circumstances.",
        "Limitation of Liability",
        [],
        clause_types=["Limitation of Liability"],
    )
    assert all(f.severity != "high" for f in liab_flags)


def test_single_clause_with_multiple_risks_emits_distinct_high_flags_with_spans():
    text = (
        "The scope may be changed by the Disclosing Party without written consent. "
        "The Disclosing Party may withhold any payment indefinitely without providing a reason. "
        "The Receiving Party shall indemnify the Disclosing Party with unlimited liability regardless of fault."
    )
    flags = score_clause_risks(
        text,
        "Scope of Services",
        [],
        clause_types=["Scope of Services", "Payment Terms", "Indemnification", "Limitation of Liability"],
    )
    high_flags = [f for f in flags if f.severity == "high"]
    assert len(high_flags) == 3
    assert all(f.matched_span for f in high_flags)
    titles = " | ".join(f.title.lower() for f in high_flags)
    assert "scope" in titles
    assert "payment" in titles
    assert "indemnif" in titles or "liability" in titles


def test_uk_contract_selected_as_india_emits_jurisdiction_mismatch_warning():
    uk_contract = (
        "1. Confidentiality\n"
        "Both parties shall keep confidential information secret for three years, excluding public domain.\n\n"
        "2. Governing Law\n"
        "This agreement shall be governed by the laws of England and Wales."
    )
    result = run_pipeline(uk_contract, "india", "nda_service")
    codes = [w["code"] for w in result.warnings]
    assert "JURISDICTION_MISMATCH" in codes


def test_mumbai_rental_excludes_karnataka_statutes_and_warns_sub_jurisdiction():
    mumbai_rental = (
        "1. Rent Amount & Due Date\n"
        "Tenant shall pay monthly rent of INR 35,000 for premises in Mumbai, Maharashtra.\n\n"
        "2. Security Deposit\n"
        "Tenant has paid a refundable interest-free security deposit of INR 1,00,000 refunded after normal wear and tear.\n\n"
        "3. Subletting Restrictions\n"
        "Tenant shall not sublet or assign the tenancy premises without Landlord's prior written consent.\n\n"
        "4. Governing Law\n"
        "This rental agreement shall be governed by the laws of India, courts of Mumbai."
    )
    result = run_pipeline(mumbai_rental, "india", "rental_tenancy")
    assert result.detected_sub_jurisdiction == "maharashtra"
    assert any(w["code"] == "SUB_JURISDICTION_NOTICE" for w in result.warnings)

    cited_ids: list[str] = []
    for f in result.flags:
        if f.get("citation") and f["citation"].get("node_id"):
            cited_ids.append(f["citation"]["node_id"])
        for hit in f.get("grounding_hits") or []:
            if hit.get("node_id"):
                cited_ids.append(hit["node_id"])
    assert not any(":KRA:" in cid or ":KSA:" in cid for cid in cited_ids)


def test_us_nda_returns_http_400_unsupported_combination():
    upload = UploadFile(
        filename="us_nda.txt",
        file=io.BytesIO(b"1. Confidentiality\nEach party shall keep confidential information secret."),
    )
    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(routes_check.check_contract("us", "nda_service", upload))
    assert exc_info.value.status_code == 400
    assert "UNSUPPORTED_COMBINATION" in str(exc_info.value.detail)


def test_lexical_metadata_does_not_duplicate_section_body():
    body = "27. Agreement in restraint of trade, void. Every agreement restraining lawful trade is void."
    sections = [
        {
            "node_id": "india:ICA:27",
            "section_id": "27",
            "title": "Agreement in restraint of trade, void",
            "text": body,
            "text_clean": body,
            "jurisdiction": "india",
            "level": "central",
            "act_short": "ICA",
        }
    ]
    rows = faiss_index._lexical_metadata("india", sections)
    assert len(rows) == 1
    assert rows[0]["text"].count("Every agreement restraining lawful trade is void.") == 1
    assert rows[0]["level"] == "central"
    assert rows[0]["act_short"] == "ICA"


def test_uk_extractor_parses_statutory_instrument_combined_headings():
    lines = [
        {"page": 1, "x0": 72, "size": 11.0, "bold": True, "italic": False, "text": '3. Meaning of "trade secret"'},
        {"page": 1, "x0": 72, "size": 11.0, "bold": False, "italic": False, "text": "(1) In these Regulations, a trade secret is secret information."},
        {"page": 1, "x0": 72, "size": 11.0, "bold": True, "italic": False, "text": "4 Unlawful acquisition"},
        {"page": 1, "x0": 72, "size": 11.0, "bold": False, "italic": False, "text": "(1) Acquisition without consent is unlawful."},
    ]
    items = extract_statute_sections_uk.split_sections(lines, left_margin=72, body_size=11.0)
    assert len(items) == 2
    assert items[0]["id"] == "3"
    assert 'Meaning of "trade secret"' in " ".join(items[0]["title_lines"])
    assert items[1]["id"] == "4"
    assert "Unlawful acquisition" in " ".join(items[1]["title_lines"])
