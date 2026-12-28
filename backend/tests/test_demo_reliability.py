import asyncio
import io
import sys
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes_draft import DraftRequest, draft_contract
from app.graph import build_dynamic_graph
from app.ingestion.parser import DocumentExtractionError, parse_document
from app.llm.gemini_client import generate_text
from app.retrieval import faiss_index


@pytest.mark.parametrize("overrides", [
    {"scope": ""}, {"term_months": "-4"}, {"term_months": "1.5"},
    {"auto_renew": "sometimes"}, {"party_a": "a" * 2001}, {"party_b": []},
])
def test_draft_rejects_invalid_answers(overrides):
    answers = dict(party_a="Acme", party_b="Beta", term_months="12",
                   auto_renew="No", scope="Software services")
    with pytest.raises(HTTPException) as error:
        asyncio.run(draft_contract(DraftRequest(
            jurisdiction="india", domain="nda_service", answers=answers | overrides,
        )))
    assert error.value.status_code == 400
    assert error.value.detail.startswith("INVALID_DRAFT_ANSWER")


def test_draft_accepts_legacy_aliases():
    req = DraftRequest(jurisdiction="uk", domain="rental_tenancy", answers={
        "landlord": "Acme Properties", "tenant": "Beta Services", "term": 13,
        "deposit": "GBP 1250", "renewalNotice": 45,
    })
    result = asyncio.run(draft_contract(req))
    assert all(term in result["draftText"] for term in ("13 months", "GBP 1250", "45 days"))


def test_renamed_word_file_and_utf16_text():
    from docx import Document

    document = Document()
    document.add_paragraph("Each party shall preserve confidential material.")
    with io.BytesIO() as stream:
        document.save(stream)
        with pytest.raises(DocumentExtractionError, match="binary file"):
            parse_document("agreement.txt", stream.getvalue())
    assert "Café" in parse_document("agreement.txt", "Café Ltd shall fulfil the agreed undertakings.".encode("utf-16")).raw_text


def test_word_tables_retain_all_distinct_cells():
    from docx import Document

    document = Document()
    table = document.add_table(rows=24, cols=2)
    for index, row in enumerate(table.rows):
        row.cells[0].text = f"Confidential undertaking numbered {index}"
        row.cells[1].text = f"Service obligation numbered {index}"
    with io.BytesIO() as stream:
        document.save(stream)
        result = parse_document("agreement.docx", stream.getvalue())
    assert len(result.raw_text.splitlines()[::2]) == 24
    assert result.raw_text.endswith("Service obligation numbered 23")


def test_bad_graph_fails_with_typed_error(tmp_path, monkeypatch):
    monkeypatch.setattr(build_dynamic_graph, "GRAPHS_DIR", tmp_path)
    (tmp_path / "india.gpickle").write_bytes(b"")
    with pytest.raises(build_dynamic_graph.InvalidStaticGraphError):
        build_dynamic_graph.load_static_subgraph("india")


@pytest.mark.parametrize("corrupt", [False, True])
def test_metadata_fallback_is_read_only(tmp_path, monkeypatch, corrupt):
    monkeypatch.setattr(faiss_index, "FAISS_DIR", tmp_path)
    sidecar = tmp_path / "india.metadata.json"
    if corrupt:
        sidecar.write_text("{")
    _, rows = faiss_index.load_index_for_jurisdiction("india")
    assert rows and all(row["jurisdiction"] == "india" for row in rows)
    if corrupt:
        assert sidecar.read_text() == "{"
    else:
        assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("timeout", ["invalid", "NaN", "0"])
def test_invalid_model_timeout_uses_fallback(timeout, monkeypatch):
    from app.provider_policy import request_scope
    monkeypatch.setenv("DOCKET_ALLOW_CLOUD", "1")
    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-timeout-test")
    monkeypatch.setenv("GEMINI_TIMEOUT_SECONDS", timeout)
    def unexpected_client(**kwargs):
        pytest.fail("The SDK client should not be instantiated")
    fake_genai = SimpleNamespace(Client=unexpected_client)
    monkeypatch.setitem(sys.modules, "google", SimpleNamespace(genai=fake_genai))
    monkeypatch.setitem(sys.modules, "google.genai", fake_genai)
    with request_scope(consent=True):
        assert generate_text("Synthetic test") is None

def test_duplicate_clauses_reuse_retrieval_without_collapsing_flags(monkeypatch):
    from app import pipeline

    calls = []
    def retrieve(graph, jurisdiction, query, clause_type, **kwargs):
        calls.append(query)
        return []

    monkeypatch.setattr(pipeline, "retrieve_grounding", retrieve)
    clause = "Confidential information must be kept secret."
    result = pipeline.run_pipeline((clause + "\n") * 80, "india", "nda_service")
    assert len(result.flags) == 80
    assert len(calls) == 1

def test_lexical_search_rejects_mislabelled_citation_ids(monkeypatch):
    rows = [
        {"node_id": f"{iso}:TEST:1", "jurisdiction": "india",
         "title": "Confidential disclosure", "text": "confidential data disclosure"}
        for iso in ("uk", "india")
    ]
    monkeypatch.setattr(faiss_index, "load_index_for_jurisdiction", lambda iso: (None, rows))
    assert [hit["node_id"] for hit in faiss_index.search("india", "confidential disclosure")] == ["india:TEST:1"]

def test_mutual_consequential_loss_exclusion_is_not_broad_exposure():
    from app.scoring.risk_scorer import score_clause_risk

    wording = "Neither party shall be liable for consequential damages."
    assert score_clause_risk(wording, "Limitation of Liability", []).severity != "high"
    assert score_clause_risk(
        wording + " The supplier provides unlimited indemnity.", "Limitation of Liability", [],
    ).severity == "high"
