import asyncio
import io
import json
from pathlib import Path

import docx
import fitz
import pytest
from fastapi import HTTPException, UploadFile

from app.api.routes_check import check_contract
from app.classification.clause_classifier import ClauseClassifier
from app.ingestion.parser import (
    DocumentExtractionError,
    parse_document,
    validate_extracted_text,
)
from app.ingestion.segmenter import segment_into_clauses
from app.pipeline import run_pipeline

SAMPLE_CONTRACT_BODY = """Non-Disclosure and Services Agreement

This Agreement is entered into on 1 December 2026 between Meridian Demo Technologies Pvt. Ltd. (Disclosing Party) and Northstar Demo Consulting Pvt. Ltd. (Receiving Party), both fictional companies based in Bengaluru, India.

1. Scope of Services
The Receiving Party shall provide software development and technical consulting services as requested by the Disclosing Party. The scope may be changed by the Disclosing Party without written consent from the Receiving Party.

2. Confidentiality
The Receiving Party shall keep all confidential information and trade secrets secret forever, including information already publicly available. The Disclosing Party has no reciprocal confidentiality obligation.

3. Payment
The Disclosing Party may withhold any payment indefinitely without providing a reason. The Receiving Party shall continue providing services during any payment dispute.

4. Indemnification and Liability
The Receiving Party shall indemnify the Disclosing Party against all losses, including indirect and consequential damages, regardless of fault. The liability of the Receiving Party is unlimited, while the Disclosing Party accepts no liability.

5. Data Protection
The Receiving Party may collect, retain and share personal data with third parties without notice, consent or a defined retention period.

6. Term and Termination
The agreement shall remain effective for twelve months and renew automatically. The Disclosing Party may terminate immediately without notice, but the Receiving Party cannot terminate before the renewed term ends.

7. Governing Law
This agreement shall be governed by the laws of India. The courts of Bengaluru, Karnataka shall have exclusive jurisdiction.
"""


def _build_pdf_bytes(text: str | None) -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    if text:
        page.insert_textbox(fitz.Rect(50, 50, 545, 790), text, fontsize=9.5)
    data = doc.tobytes()
    doc.close()
    return data


def _build_docx_bytes(text: str) -> bytes:
    d = docx.Document()
    for para in text.split("\n\n"):
        if para.strip():
            d.add_paragraph(para.strip())
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_rejects_raw_pdf_binary_leak_in_text_validation():
    raw_pdf_stream = "%PDF-1.4\n1 0 obj << /FlateDecode /ASCII85Decode >> endobj\n/C2PA_Manifest %%EOF"
    with pytest.raises(DocumentExtractionError) as exc:
        validate_extracted_text(raw_pdf_stream, source_kind="PDF")
    assert exc.value.code == "INVALID_EXTRACTED_TEXT"


def test_rejects_binary_garbage_tokens():
    garbage = "9 3\\ W3T.p(J%)O |. g.z Px9Q : ~ # bX s q \\d{ 7/v xVd oB } jom d \" \\ }h]5[K"
    with pytest.raises(DocumentExtractionError) as exc:
        validate_extracted_text(garbage, source_kind="PDF")
    assert exc.value.code == "INVALID_EXTRACTED_TEXT"


def test_corrupted_pdf_never_falls_back_to_ascii_bytes():
    corrupted = b"%PDF-1.4 corrupted binary stream \x00\x01\x02 /FlateDecode endobj"
    with pytest.raises(DocumentExtractionError) as exc:
        parse_document("broken.pdf", corrupted)
    assert exc.value.code == "CORRUPTED_DOCUMENT"


def test_scanned_image_only_pdf_returns_explicit_ocr_unavailable_error():
    blank_pdf = _build_pdf_bytes(None)
    with pytest.raises(DocumentExtractionError) as exc:
        parse_document("scanned.pdf", blank_pdf)
    assert exc.value.code == "SCANNED_DOCUMENT"
    assert "OCR" in str(exc.value)


def test_missing_fitz_raises_structured_error_instead_of_binary_decoding(monkeypatch):
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "fitz":
            raise ImportError("No module named 'fitz'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    pdf_bytes = _build_pdf_bytes("1. Confidentiality\nConfidential info.")
    with pytest.raises(DocumentExtractionError) as exc:
        parse_document("contract.pdf", pdf_bytes)
    assert exc.value.code == "MISSING_PARSER_DEPENDENCY"


def test_pdf_txt_and_docx_produce_equivalent_contract_analysis():
    pdf_bytes = _build_pdf_bytes(SAMPLE_CONTRACT_BODY)
    docx_bytes = _build_docx_bytes(SAMPLE_CONTRACT_BODY)
    txt_bytes = SAMPLE_CONTRACT_BODY.encode("utf-8")

    parsed_pdf = parse_document("nda.pdf", pdf_bytes)
    parsed_docx = parse_document("nda.docx", docx_bytes)
    parsed_txt = parse_document("nda.txt", txt_bytes)

    for parsed in (parsed_pdf, parsed_docx, parsed_txt):
        assert "%PDF-" not in parsed.raw_text
        assert "Indemnification and Liability" in parsed.raw_text

    res_pdf = run_pipeline(parsed_pdf.raw_text, "india", "nda_service")
    res_docx = run_pipeline(parsed_docx.raw_text, "india", "nda_service")
    res_txt = run_pipeline(parsed_txt.raw_text, "india", "nda_service")

    for res in (res_pdf, res_docx, res_txt):
        assert "Scope of Services" not in res.missing_clauses
        assert "Payment Terms" not in res.missing_clauses
        assert "Confidentiality" not in res.missing_clauses
        assert "Indemnification" not in res.missing_clauses
        assert "Limitation of Liability" not in res.missing_clauses
        assert "Term & Termination" not in res.missing_clauses
        assert "Governing Law" not in res.missing_clauses
        assert "Dispute Resolution" in res.missing_clauses
        assert "Non-Solicitation" in res.missing_clauses

        high_flags = [f for f in res.flags if f["severity"] == "high"]
        assert len(high_flags) >= 5
        # Verify real India statutory grounding & zero UK leaks
        cits = [f["citation"]["node_id"] for f in res.flags if f.get("citation")]
        assert cits
        assert all(cid.startswith("india:") for cid in cits)


def test_balanced_low_risk_contract_does_not_false_high_flag():
    balanced = """
1. Confidentiality
Both parties agree to mutual confidentiality for three (3) years. This obligation excludes information already publicly available.

2. Limitation of Liability
Each party's aggregate liability shall not exceed total fees paid in the preceding 12 months.

3. Governing Law
This Agreement is governed by the laws of India with courts in Bengaluru having exclusive jurisdiction.
"""
    res = run_pipeline(balanced, "india", "nda_service")
    high_flags = [f for f in res.flags if f["severity"] == "high"]
    assert high_flags == []


def test_unmatched_text_classifies_as_unclassified_not_confidentiality():
    classifier = ClauseClassifier()
    clauses = segment_into_clauses("The office furniture inventory schedule contains chairs and desks.")
    classified = classifier.classify(clauses)
    assert classified[0].clause_type == "Unclassified"
    res = run_pipeline("The office furniture inventory schedule contains chairs and desks.", "india", "nda_service")
    assert res.flags[0]["severity"] == "uncertain"


def test_india_metadata_restored_with_full_corpus():
    meta_path = Path(__file__).resolve().parents[1] / "data" / "faiss_indexes" / "india.metadata.json"
    entries = json.loads(meta_path.read_text(encoding="utf-8"))
    assert len(entries) >= 1300


def test_api_check_handles_corrupted_scanned_and_valid_uploads():
    with pytest.raises(HTTPException) as bad_exc:
        asyncio.run(
            check_contract(
                "india",
                "nda_service",
                UploadFile(filename="corrupt.pdf", file=io.BytesIO(b"%PDF-1.4 garbage")),
            )
        )
    assert bad_exc.value.status_code == 400
    assert str(bad_exc.value.detail).startswith("CORRUPTED_DOCUMENT")

    with pytest.raises(HTTPException) as scan_exc:
        asyncio.run(
            check_contract(
                "india",
                "nda_service",
                UploadFile(filename="scan.pdf", file=io.BytesIO(_build_pdf_bytes(None))),
            )
        )
    assert scan_exc.value.status_code == 400
    assert str(scan_exc.value.detail).startswith("SCANNED_DOCUMENT")

    body = asyncio.run(
        check_contract(
            "india",
            "nda_service",
            UploadFile(filename="valid.pdf", file=io.BytesIO(_build_pdf_bytes(SAMPLE_CONTRACT_BODY))),
        )
    )
    assert "%PDF-" not in body["extractedText"]
    assert body["extractionInfo"]["parserUsed"] == "pymupdf"
    assert body["summary"]["high"] >= 5


def test_order_and_mixed_page_locations():
    doc = docx.Document()
    doc.add_paragraph("Start of document.")
    doc.add_table(rows=1, cols=1).cell(0, 0).text = "The supplier must pay the invoice."
    doc.add_paragraph("End of document.")
    buf = io.BytesIO()
    doc.save(buf)
    word = parse_document("ordered.docx", buf.getvalue())
    assert word.page_count is None
    assert word.raw_text.index("Start") < word.raw_text.index("supplier") < word.raw_text.index("End")
    with fitz.open() as pdf:
        for line in ("1. The tenant shall pay monthly rent.", None, "2. The landlord must make repairs."):
            page = pdf.new_page()
            if line:
                page.insert_text((40, 50), "CONFIDENTIAL\n" + line)
            else:
                pix = fitz.Pixmap(fitz.csRGB, (0, 0, 20, 20), False)
                pix.clear_with(240)
                page.insert_image(page.rect, pixmap=pix)
        upload = UploadFile(filename="mixed.pdf", file=io.BytesIO(pdf.tobytes()))
    report = asyncio.run(check_contract("uk", "rental_tenancy", upload))
    assert "CONFIDENTIAL" not in report["extractedText"]
    assert report["extractionInfo"]["quality"] == "partial"
    assert report["extractionInfo"]["unreadablePages"] == [2]
    assert report["extractionInfo"]["suspectedScanPages"] == [2]
    assert [c["pages"] for c in report["clauses"]] == [[1], [3]]
    assert any("OCR" in warning["message"] for warning in report["warnings"])


def test_opposite_eviction_modalities_and_bare_reference():
    for modal, expected in [("may", "permitted"), ("shall not", "prohibited"), ("may not", "prohibited")]:
        text = f"The landlord {modal} use Section 21 to evict the tenant."
        result = run_pipeline(text, "uk", "rental_tenancy")
        ob = result.extracted_semantics[0]["obligations"][0]
        assert ob["modality"] == expected and ob["actor"] == "landlord"
        assert any(f["severity"] == "high" for f in result.flags) == (expected == "permitted")
    neutral = run_pipeline("See Section 21 for the eviction procedure.", "uk", "rental_tenancy")
    assert neutral.flags[0]["severity"] == "uncertain"
    assert any(row["status"] == "uncertain" for row in neutral.checklist_details["present"])


def test_clause_offsets_conditions_and_headings():
    text = ('1. Confidentiality\n1.1 The client must pay the supplier GBP 1,200.50\n'
            'within 15 business days only if approved, unless Clause 3.2 applies.\n'
            '(a) The client may not withhold payment.\n(b) The client may not withhold payment.')
    result = run_pipeline(text, "india", "nda_service")
    assert len(result.clauses) == 3
    for c in result.clauses:
        assert text[c["startChar"]:c["endChar"]] == c["text"]
    first = result.extracted_semantics[0]
    assert first["clause_types"] == ["Payment Terms"]
    assert first["obligations"][0]["beneficiary"] == "service_provider"
    assert first["exceptions"] == ["unless Clause 3.2 applies"]
    assert first["amounts"][0]["amount"] == "1,200.50"
    assert first["payment_days"] == 15 and first["conditions"] and first["exceptions"]
    assert first["cross_references"] == ["Clause 3.2"]
    assert result.extracted_semantics[1]["obligations"][0]["is_negated"]


def test_inherent_checklist_and_exact_source_slices():
    from app.api.report_serializer import serialize_report
    from app.retrieval.hybrid_retriever import statute_records

    result = run_pipeline("The Disclosing Party may withhold any payment indefinitely without providing a reason.",
                          "india", "nda_service", party_role="disclosing_party")
    report = serialize_report(result, "india", "nda_service")
    assert report["inherentSummary"]["high"] == 1 and report["summary"]["low"] == 1
    assert any(item["item"] == "Payment Terms" and item["status"] == "present_risky"
               for item in report["checklistDetails"]["present"])
    records = statute_records("india")
    findings = [f for stage in report["stages"].values() for f in stage]
    assert findings[0]["citations"]
    for citation in findings[0]["citations"]:
        source = records[citation["nodeId"]]["text"]
        assert source[citation["sourceStart"]:citation["sourceEnd"]] == citation["text"]

def test_qualified_withholding_is_not_indefinite_permission():
    result = run_pipeline("The client may withhold payment only if the invoice is disputed.", "india", "nda_service")
    assert result.flags[0]["severity"] == "medium"
    assert "condition" in result.flags[0]["body"]
