import asyncio
import io
import sys
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi import UploadFile

from app.api import routes_check
from app.classification.clause_classifier import ClassifiedClause
from app.classification.semantic_extractor import (
    ClauseSemantics,
    extract_all_semantics,
    extract_clause_semantics_deterministic,
)
from app.graph.build_dynamic_graph import (
    export_contract_graph_payload,
    load_static_subgraph,
)
from app.graph.validation import audit_graph_for_leaks
from app.pipeline import run_pipeline
from app.retrieval import faiss_index, hybrid_retriever
from app.scoring.risk_scorer import score_clause_risks


def test_paraphrased_and_statutory_void_clauses_flagged_high():
    # 1. Paraphrased scope change
    c1 = ClassifiedClause(
        index=0, clause_type="Scope of Services", confidence=0.8,
        text="The Client may amend deliverables at its sole discretion.",
        clause_types=["Scope of Services"],
    )
    f1 = score_clause_risks(
        c1.text, c1.clause_type, [], clause_types=c1.clause_types,
        semantics=extract_clause_semantics_deterministic(c1),
        jurisdiction="india", domain="nda_service",
    )
    assert any(f.severity == "high" for f in f1)

    # 2. Paraphrased forced continuation during billing dispute
    c2 = ClassifiedClause(
        index=1, clause_type="Payment Terms", confidence=0.8,
        text="Supplier waives any right to suspend performance pending billing disputes.",
        clause_types=["Payment Terms"],
    )
    f2 = score_clause_risks(
        c2.text, c2.clause_type, [], clause_types=c2.clause_types,
        semantics=extract_clause_semantics_deterministic(c2),
        jurisdiction="india", domain="nda_service",
    )
    assert any(f.severity == "high" for f in f2)

    # 3. India non-compete restraint of trade -> ICA s.27
    c3 = ClassifiedClause(
        index=2, clause_type="Non-Solicitation", confidence=0.8,
        text="Receiving Party shall not engage in any competing business for 24 months after termination.",
        clause_types=["Non-Solicitation"],
    )
    s3 = extract_clause_semantics_deterministic(c3)
    assert s3.post_termination_restraint_months == 24
    f3 = score_clause_risks(
        c3.text, c3.clause_type, [], clause_types=c3.clause_types,
        semantics=s3, jurisdiction="india", domain="nda_service",
    )
    assert any(
        f.severity == "high" and f.citation and f.citation.get("node_id") == "india:ICA:27"
        for f in f3
    )

    # 4. UK exclusion of death or personal injury -> UCTA s.2(1)
    c4 = ClassifiedClause(
        index=3, clause_type="Limitation of Liability", confidence=0.8,
        text="Supplier excludes all liability including for death or personal injury caused by negligence.",
        clause_types=["Limitation of Liability"],
    )
    s4 = extract_clause_semantics_deterministic(c4)
    assert s4.excludes_death_or_injury is True
    f4 = score_clause_risks(
        c4.text, c4.clause_type, [], clause_types=c4.clause_types,
        semantics=s4, jurisdiction="uk", domain="nda_service",
    )
    assert any(
        f.severity == "high" and f.citation and f.citation.get("node_id") == "uk:UCTA:2"
        for f in f4
    )


def test_negated_paraphrases_are_not_flagged_high():
    c1 = ClassifiedClause(
        index=0, clause_type="Limitation of Liability", confidence=0.8,
        text="Neither party excludes liability for death or personal injury.",
        clause_types=["Limitation of Liability"],
    )
    s1 = extract_clause_semantics_deterministic(c1)
    assert s1.excludes_death_or_injury is False
    f1 = score_clause_risks(
        c1.text, c1.clause_type, [], clause_types=c1.clause_types,
        semantics=s1, jurisdiction="uk", domain="nda_service",
    )
    assert all(f.severity != "high" for f in f1)

    c2 = ClassifiedClause(
        index=1, clause_type="Scope of Services", confidence=0.8,
        text="Client may not amend deliverables without mutual written consent.",
        clause_types=["Scope of Services"],
    )
    s2 = extract_clause_semantics_deterministic(c2)
    f2 = score_clause_risks(
        c2.text, c2.clause_type, [], clause_types=c2.clause_types,
        semantics=s2, jurisdiction="india", domain="nda_service",
    )
    assert all(f.severity != "high" for f in f2)


def test_extract_all_semantics_merges_async_gemini_and_falls_back(monkeypatch):
    monkeypatch.setenv("DOCKET_AI_EXTRACTION", "1")
    monkeypatch.setattr("app.classification.semantic_extractor.is_gemini_enabled", lambda: True)

    async def _fake_agenerate_json(prompt, *, system_prompt=None, model=None, response_schema=None, timeout_seconds=None):
        if "Clause index: 0" in prompt:
            return {"term_months": 36, "auto_renews": True, "notice_days": 45}
        raise TimeoutError("simulated timeout")

    monkeypatch.setattr("app.classification.semantic_extractor.agenerate_json", _fake_agenerate_json)

    clauses = [
        ClassifiedClause(index=0, clause_type="Term & Termination", confidence=0.9, text="This agreement remains in force with renewal provisions described in annex."),
        ClassifiedClause(index=1, clause_type="Confidentiality", confidence=0.9, text="Receiving party shall protect all confidential information disclosed during the engagement."),
    ]
    out = extract_all_semantics(clauses, "india", "nda_service")
    assert len(out) == 2
    assert out[0].extraction_method == "gemini_structured"
    assert out[0].term_months == 36
    assert out[0].auto_renews is True
    assert out[0].notice_days == 45
    assert out[1].extraction_method == "deterministic_nlp"


def test_uk_static_graph_contains_amended_by_and_attaches_notices():
    uk_graph = load_static_subgraph("uk")
    assert audit_graph_for_leaks(uk_graph, "uk") == []

    ha_targets = [
        dst for _, dst, d in uk_graph.out_edges("uk:HA1988:21", data=True)
        if d.get("type") == "AMENDED_BY"
    ]
    lta_targets = [
        dst for _, dst, d in uk_graph.out_edges("uk:LTA:11", data=True)
        if d.get("type") == "AMENDED_BY"
    ]
    assert "uk:RRA:1" in ha_targets
    assert "uk:HFHHA:1" in lta_targets

    hits = hybrid_retriever.retrieve_grounding(
        uk_graph,
        "uk",
        "recovery of possession assured shorthold tenancy section 21 notice",
        "Term & Termination",
        top_k=5,
    )
    ha_hit = next((h for h in hits if h.get("node_id") == "uk:HA1988:21"), None)
    if ha_hit is not None:
        notices = ha_hit.get("amendment_notices") or []
        assert any(n["targetNodeId"] == "uk:RRA:1" for n in notices)


def test_dynamic_contract_graph_materializes_and_serializes_in_api():
    contract = (
        "1. Scope of Services\n"
        "The Client may amend deliverables at its sole discretion. Term is 12 months with 30 days written notice.\n\n"
        "2. Confidentiality\n"
        "The Receiving Party shall keep all confidential information and trade secrets secret forever, including information already publicly available.\n\n"
        "3. Indemnification and Liability\n"
        "The Receiving Party shall indemnify the Disclosing Party against all losses regardless of fault. Liability is unlimited.\n\n"
        "4. Governing Law\n"
        "This Agreement shall be governed by the laws of India."
    )
    upload = UploadFile(filename="phase3_kg.txt", file=io.BytesIO(contract.encode("utf-8")))
    body = asyncio.run(routes_check.check_contract("india", "nda_service", upload))

    cg = body.get("contractGraph")
    assert isinstance(cg, dict)
    nodes = cg["nodes"]
    edges = cg["edges"]
    assert 0 < len(nodes) < 150
    node_types = {n["type"] for n in nodes}
    edge_types = {e["type"] for e in edges}
    assert {"Clause", "Party", "Obligation", "ContractParameter", "LifecycleStage"} <= node_types
    assert {"BELONGS_TO_TYPE", "HAS_STAGE", "OBLIGATES", "HAS_PARAMETER", "DISADVANTAGES"} <= edge_types
    assert body["classificationMethod"] in {"deterministic_neuro_symbolic", "neuro_symbolic_hybrid"}
    assert len(body["extractedSemantics"]) >= 4


def test_embed_texts_truncates_oversized_sections(monkeypatch):
    captured_lengths: list[int] = []

    class _FakeModels:
        def embed_content(self, model, contents, config=None):
            captured_lengths.extend(len(c) for c in contents)
            return SimpleNamespace(
                embeddings=[SimpleNamespace(values=[1.0, 0.0, 0.0, 0.0]) for _ in contents]
            )

    class _FakeClient:
        def __init__(self, api_key):
            self.models = _FakeModels()

    fake_types = SimpleNamespace(EmbedContentConfig=lambda **kwargs: SimpleNamespace(**kwargs))
    fake_genai = SimpleNamespace(Client=_FakeClient, types=fake_types)
    monkeypatch.setitem(sys.modules, "google", SimpleNamespace(genai=fake_genai))
    monkeypatch.setitem(sys.modules, "google.genai", fake_genai)
    monkeypatch.setitem(sys.modules, "google.genai.types", fake_types)
    from app.provider_policy import request_scope
    monkeypatch.setenv("DOCKET_ALLOW_CLOUD", "1")
    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-embedding-test")
    monkeypatch.setenv("DOCKET_EMBEDDING_BACKEND", "gemini")

    huge = "A" * 12000
    with request_scope(consent=True) as state:
        arr = faiss_index._embed_texts([huge, "short"], task_type="RETRIEVAL_DOCUMENT")
    assert state.attempts == 1
    assert arr is not None and arr.shape == (2, 4)
    assert captured_lengths[0] == 5500
    assert captured_lengths[1] == 5
