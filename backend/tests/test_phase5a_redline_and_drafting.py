"""Phase 5A regression tests: clause spans, redlining, reanalysis delta, tracked-changes DOCX, JSON clause banks."""
import asyncio
import io
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest
from docx import Document
from fastapi import HTTPException

from app.api.routes_check import check_contract
from app.api.routes_draft import DraftRequest, draft_contract
from app.api.routes_redline import (
    ExportRedlineRequest,
    ReanalyzeRequest,
    RedlineRequest,
    export_redline_docx,
    reanalyze_contract,
    redline_clause,
)
from app.drafting.redliner import apply_redlines_to_text, compute_word_diff
from app.pipeline import run_pipeline
from app.api.report_serializer import serialize_report

DEMO_DIR = Path(__file__).resolve().parents[2] / "demo_contracts"
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _demo_text() -> str:
    return (DEMO_DIR / "01_india_nda_unfavorable.txt").read_text(encoding="utf-8")


def _report(text: str, jurisdiction: str = "india", domain: str = "nda_service") -> dict:
    return serialize_report(run_pipeline(text, jurisdiction, domain), jurisdiction, domain)


def _flagged(report: dict, severities=("high", "medium")) -> list[dict]:
    seen, out = set(), []
    for stage in report["stages"].values():
        for flag in stage:
            if flag["severity"] in severities and flag["clauseIndex"] not in seen:
                seen.add(flag["clauseIndex"])
                out.append(flag)
    return out


def _accepted_revisions(report: dict, jurisdiction="india", domain="nda_service") -> list[dict]:
    revisions = []
    for flag in _flagged(report):
        suggestion = asyncio.run(
            redline_clause(
                RedlineRequest(
                    jurisdiction=jurisdiction,
                    domain=domain,
                    clause_index=flag["clauseIndex"],
                    clause_text=flag["clauseText"],
                    clause_type=flag["clauseType"],
                    risk_title=flag["title"],
                    recommendation=flag["recommendation"],
                )
            )
        )
        revisions.append(
            {
                "documentId": report["documentId"], "documentVersion": report["documentVersion"],
                "clauseIndex": flag["clauseIndex"],
                "originalText": suggestion["originalText"],
                "proposedText": suggestion["proposedText"],
                "rationale": suggestion["rationale"],
                "startChar": flag["startChar"],
                "endChar": flag["endChar"],
            }
        )
    return revisions


# 1. Clause spans -----------------------------------------------------------
def test_check_exposes_clauses_and_flag_offsets():
    from fastapi import UploadFile

    upload = UploadFile(filename="c.txt", file=io.BytesIO(_demo_text().encode()))
    body = asyncio.run(check_contract("india", "nda_service", upload))
    assert body["clauses"], "top-level clauses missing"
    first = body["clauses"][0]
    assert {"index", "heading", "text", "startChar", "endChar", "clauseType", "clauseTypes"} <= set(first)

    by_index = {c["index"]: c for c in body["clauses"]}
    text = body["extractedText"]
    flags = [f for stage in body["stages"].values() for f in stage]
    assert flags and all(f["startChar"] is not None and f["endChar"] is not None for f in flags)
    for flag in flags:
        clause = by_index[flag["clauseIndex"]]
        assert (flag["startChar"], flag["endChar"]) == (clause["startChar"], clause["endChar"])
        # The span must land on the clause's own text in the extracted document.
        assert clause["text"][:30] in text[flag["startChar"] : flag["endChar"] + 5]


# 2. /api/redline -----------------------------------------------------------
def test_redline_returns_balanced_rewrite_with_word_diff():
    original = (
        "The Receiving Party shall indemnify the Disclosing Party against all losses, including indirect and "
        "consequential damages, regardless of fault. The liability of the Receiving Party is unlimited."
    )
    out = asyncio.run(
        redline_clause(
            RedlineRequest(
                jurisdiction="india",
                domain="nda_service",
                clause_index=4,
                clause_text=original,
                clause_type="Indemnification",
                risk_title="Unlimited, one-sided indemnification & liability exposure",
            )
        )
    )
    assert {"clauseIndex", "clauseType", "originalText", "proposedText", "rationale", "diffTokens", "source", "disclaimer"} <= set(out)
    assert out["source"] == "deterministic"
    assert "aggregate" in out["proposedText"] and "Each party" in out["proposedText"]
    ops = {t["op"] for t in out["diffTokens"]}
    assert {"delete", "insert"} <= ops
    # Diff tokens reconstruct both sides exactly.
    assert "".join(t["text"] for t in out["diffTokens"] if t["op"] != "insert") == original
    assert "".join(t["text"] for t in out["diffTokens"] if t["op"] != "delete") == out["proposedText"]


def test_uk_liability_redline_preserves_death_injury_carve_out_and_clears_risk():
    out = asyncio.run(
        redline_clause(
            RedlineRequest(
                jurisdiction="uk",
                domain="nda_service",
                clause_index=3,
                clause_text="The Supplier excludes all liability, including for death or personal injury.",
                clause_type="Limitation of Liability",
                risk_title="Exclusion of liability for death or personal injury (UCTA s.2(1))",
            )
        )
    )
    assert "death or personal injury caused by negligence, or for fraud" in out["proposedText"]
    contract = "Limitation of Liability\n" + out["proposedText"]
    report = _report(contract, "uk", "nda_service")
    assert report["summary"]["high"] == 0


def test_redline_rejects_invalid_inputs():
    with pytest.raises(HTTPException) as err:
        asyncio.run(
            redline_clause(
                RedlineRequest(
                    jurisdiction="india", domain="nda_service", party_role="landlord", clause_index=0,
                    clause_text="x", clause_type="Scope of Services", risk_title="t",
                )
            )
        )
    assert err.value.status_code == 400


def test_word_diff_preserves_whitespace():
    tokens = compute_word_diff("a  b\nc", "a  x\nc")
    assert "".join(t.text for t in tokens if t.op != "insert") == "a  b\nc"
    assert "".join(t.text for t in tokens if t.op != "delete") == "a  x\nc"


def test_apply_redlines_falls_back_when_offsets_drift():
    text = "Alpha clause here.\n\nBeta clause there."
    revised = apply_redlines_to_text(
        text, [{"originalText": "Beta clause there.", "proposedText": "Beta fixed.", "startChar": 3, "endChar": 9}]
    )
    assert revised == "Alpha clause here.\n\nBeta fixed."


# 3. /api/reanalyze ---------------------------------------------------------
def test_reanalyze_lowers_risk_on_unfavorable_demo():
    text = _demo_text()
    revisions = _accepted_revisions(_report(text))
    out = asyncio.run(
        reanalyze_contract(
            ReanalyzeRequest(jurisdiction="india", domain="nda_service", contract_text=text, accepted_revisions=revisions)
        )
    )
    delta = out["delta"]
    assert delta["highAfter"] < delta["highBefore"]
    assert delta["resolvedHigh"] >= 3
    assert delta["conflictsAfter"] <= delta["conflictsBefore"]
    assert out["revisedText"] != text and out["report"]["summary"]["high"] == delta["highAfter"]


# 4. /api/export-redline-docx ----------------------------------------------
def test_export_redline_docx_contains_native_track_changes():
    text = _demo_text()
    revisions = _accepted_revisions(_report(text))
    response = asyncio.run(
        export_redline_docx(
            ExportRedlineRequest(
                jurisdiction="india", domain="nda_service", contract_text=text, accepted_revisions=revisions,
                delta={"highBefore": 6, "highAfter": 0, "mediumBefore": 0, "mediumAfter": 0,
                       "conflictsBefore": 0, "conflictsAfter": 0, "resolvedHigh": 6},
            )
        )
    )
    assert response.media_type == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    assert 'filename="docket_redlined_contract.docx"' in response.headers["content-disposition"]

    Document(io.BytesIO(response.body))  # readable by python-docx
    with zipfile.ZipFile(io.BytesIO(response.body)) as archive:
        root = ET.fromstring(archive.read("word/document.xml"))
    dels = root.findall(f".//{{{W_NS}}}del")
    inss = root.findall(f".//{{{W_NS}}}ins")
    assert dels and inss
    revisions = [e for e in root.iter() if e.tag in (f"{{{W_NS}}}del", f"{{{W_NS}}}ins")]
    assert all(e.get(f"{{{W_NS}}}author") == "DocketAI" for e in revisions)
    ids = [int(e.get(f"{{{W_NS}}}id")) for e in revisions]  # document order
    assert len(ids) == len(set(ids)) and ids == sorted(ids)
    assert root.findall(f".//{{{W_NS}}}delText")


# 5. JSON clause banks -------------------------------------------------------
_NDA = dict(party_a="Acme Ltd", party_b="Beta Ltd", term_months="12", auto_renew="No", scope="Software development services")
_RENTAL = dict(landlord="Acme Properties", tenant="Beta Services", term_months=13, deposit_amount="GBP 1250", renewal_notice_days=45)


@pytest.mark.parametrize(
    "jurisdiction,domain,answers",
    [
        ("india", "nda_service", _NDA),
        ("uk", "nda_service", _NDA),
        ("india", "rental_tenancy", _RENTAL | {"deposit_amount": "INR 50000"}),
        ("uk", "rental_tenancy", _RENTAL),
    ],
)
def test_draft_from_json_bank_is_clean(jurisdiction, domain, answers):
    body = asyncio.run(draft_contract(DraftRequest(jurisdiction=jurisdiction, domain=domain, answers=answers)))
    report = body["report"]
    assert report["summary"]["high"] == 0
    assert report["summary"]["conflicts"] == 0
    assert report["missingClauses"] == []
    assert len(body["draftText"]) > 1000
    assert re.search(r"^1\. .+\n.+", body["draftText"], re.M)
    assert answers.get("party_a", answers.get("landlord")) in body["draftText"]


def test_draft_uses_optional_preferences_and_defaults():
    nda = asyncio.run(draft_contract(DraftRequest(
        jurisdiction="india", domain="nda_service",
        answers=_NDA | {"liabilityCapMonths": 6, "confidentiality_years": "5", "dispute_method": "mediation"},
    )))
    assert "preceding 6 months" in nda["draftText"] and "survives for 5 years" in nda["draftText"]
    assert "mediation" in nda["draftText"] and nda["report"]["summary"]["high"] == 0

    rental = asyncio.run(draft_contract(DraftRequest(jurisdiction="uk", domain="rental_tenancy", answers=_RENTAL)))
    assert "GBP 1,400" in rental["draftText"] and "1st of each month" in rental["draftText"]
    assert "tenancy deposit protection scheme" in rental["draftText"]

    with pytest.raises(HTTPException) as err:
        asyncio.run(draft_contract(DraftRequest(
            jurisdiction="uk", domain="rental_tenancy", answers=_RENTAL | {"property_address": "x" * 501},
        )))
    assert err.value.status_code == 400 and err.value.detail.startswith("INVALID_DRAFT_ANSWER")


def test_draft_with_auto_renewal_yes_has_no_high_risk():
    body = asyncio.run(draft_contract(DraftRequest(
        jurisdiction="uk", domain="nda_service", answers=_NDA | {"auto_renew": "Yes"},
    )))
    assert body["report"]["summary"]["high"] == 0 and body["report"]["summary"]["conflicts"] == 0


def test_repeated_clause_validation_and_tracked_output():
    clause = "The Client shall pay GBP 400 within 30 days unless Clause 7 applies."
    text = clause + "\n" + clause
    report = _report(text)
    second = report["clauses"][1]
    rev = dict(documentId=report["documentId"], documentVersion=report["documentVersion"],
               clauseIndex=1, originalText=clause, startChar=second["startChar"], endChar=second["endChar"],
               proposedText=clause.replace("400", "800"))
    scope = dict(jurisdiction="india", domain="nda_service")
    approved = dict(rev, approvedMaterialText=rev["proposedText"])
    for body, edits in [(text, [rev]), (text + " extra", [approved]),
                        (text, [approved, approved]), (text, [dict(approved, clauseIndex=0)])]:
        for handler, model in [(reanalyze_contract, ReanalyzeRequest), (export_redline_docx, ExportRedlineRequest)]:
            with pytest.raises(HTTPException) as err:
                asyncio.run(handler(model(**scope, contract_text=body, accepted_revisions=edits)))
            assert err.value.status_code == 409
            assert all(r["status"] == "rejected" for r in err.value.detail["revisionOutcomes"])
    args = dict(**scope, contract_text=text, accepted_revisions=[approved])
    preview = asyncio.run(reanalyze_contract(ReanalyzeRequest(**args)))
    assert preview["revisedText"] == clause + "\n" + approved["proposedText"]
    assert preview["delta"]["moneyAdded"] == ["Segment 2 · GBP 800"]
    assert preview["revisionOutcomes"][0]["status"] == "applied"
    doc = asyncio.run(export_redline_docx(ExportRedlineRequest(**args)))
    with zipfile.ZipFile(io.BytesIO(doc.body)) as archive:
        xml = ET.fromstring(archive.read("word/document.xml"))
    assert [t.text for t in xml.findall(f".//{{{W_NS}}}ins//{{{W_NS}}}t")] == ["800"]


def test_targeted_redline_preserves_negotiated_terms_and_detects_added_risk():
    text = 'Acme Ltd shall indemnify Beta Ltd without limit unless Clause 4.2 caps the "Fee" at GBP 300.'
    out = asyncio.run(redline_clause(RedlineRequest(jurisdiction="india", domain="nda_service",
        clause_index=0, clause_text=text, clause_type="Indemnification", risk_title="Unlimited indemnity")))
    assert out["proposedText"].startswith("Acme Ltd shall indemnify Beta Ltd")
    assert out["proposedText"].endswith('unless Clause 4.2 caps the "Fee" at GBP 300.')
    assert out["proposedText"] != text
    base = "The client must pay the invoice within 15 days."
    report = _report(base)
    proposal = "The client may withhold any payment indefinitely without providing a reason."
    edit = dict(documentId=report["documentId"], documentVersion=report["documentVersion"],
                clauseIndex=0, startChar=0, endChar=len(base), originalText=base,
                proposedText=proposal, approvedMaterialText=proposal)
    preview = asyncio.run(reanalyze_contract(ReanalyzeRequest(jurisdiction="india", domain="nda_service",
        contract_text=base, accepted_revisions=[edit])))
    assert preview["delta"]["introduced"] and preview["delta"]["deadlinesRemoved"]
