import asyncio
import io
import json
from types import SimpleNamespace

import networkx as nx
import numpy as np
import pytest
from fastapi import UploadFile

from app.api import routes_check
from app.graph import build_dynamic_graph, build_static_graph
from app.graph.validation import audit_graph_for_leaks
from app.retrieval import faiss_index, hybrid_retriever
from app.scoring.evidence_verifier import verify_evidence
from app.scoring.risk_scorer import RiskFlag


def test_bm25_ranks_specific_section_and_enforces_sub_jurisdiction(tmp_path, monkeypatch):
    monkeypatch.setattr(faiss_index, "FAISS_DIR", tmp_path)
    sections = [
        {
            "node_id": "india:ICA:124",
            "section_id": "124",
            "title": "Contract of indemnity defined",
            "text": "A contract of indemnity saves the promisee from loss caused by conduct of the promisor.",
            "jurisdiction": "india",
            "level": "central",
            "act_short": "ICA",
        },
        {
            "node_id": "india:ICA:73",
            "section_id": "73",
            "title": "Compensation for breach",
            "text": "When a contract has been broken, compensation is payable for loss or damage.",
            "jurisdiction": "india",
            "level": "central",
            "act_short": "ICA",
        },
        {
            "node_id": "india:KRA:32",
            "section_id": "32",
            "title": "Restriction on sub-letting",
            "text": "A tenant shall not sublet premises without consent; sub-letting restriction applies to indemnity rent.",
            "jurisdiction": "india",
            "level": "state:karnataka",
            "act_short": "KRA",
        },
        {
            "node_id": "uk:HA1988:5",
            "section_id": "5",
            "title": "Security of tenure indemnity",
            "text": "Assured tenancy contract of indemnity and sublet notice.",
            "jurisdiction": "uk",
            "level": "central",
            "act_short": "HA1988",
        },
    ]
    faiss_index.build_index_for_jurisdiction("india", sections, backend="off")

    hits_mh = faiss_index.bm25_search(
        "india", "contract of indemnity sublet loss", top_k=5, sub_jurisdiction="maharashtra"
    )
    ids_mh = [h["node_id"] for h in hits_mh]
    assert ids_mh[0] == "india:ICA:124"
    assert "india:KRA:32" not in ids_mh
    assert "uk:HA1988:5" not in ids_mh
    assert all(h["source"] == "bm25" for h in hits_mh)

    hits_ka = faiss_index.bm25_search(
        "india", "sublet premises restriction", top_k=5, sub_jurisdiction="karnataka"
    )
    assert any(h["node_id"] == "india:KRA:32" for h in hits_ka)


def test_faiss_dense_vector_search_roundtrip_with_mock_embedder(tmp_path, monkeypatch):
    monkeypatch.setattr(faiss_index, "FAISS_DIR", tmp_path)
    monkeypatch.setenv("DOCKET_EMBEDDING_BACKEND", "gemini")
    monkeypatch.setenv("GEMINI_EMBEDDING_MODEL", "mock-embed-v1")

    def _fake_embed(texts, *, task_type="RETRIEVAL_QUERY"):
        vecs = []
        for t in texts:
            low = t.lower()
            v = np.array(
                [
                    1.0 if ("indemn" in low or "loss" in low) else 0.0,
                    1.0 if ("data" in low or "privacy" in low) else 0.0,
                    1.0 if ("rent" in low or "deposit" in low) else 0.0,
                    0.05,
                ],
                dtype="float32",
            )
            vecs.append(v / np.linalg.norm(v))
        return np.vstack(vecs).astype("float32")

    monkeypatch.setattr(faiss_index, "_embed_texts", _fake_embed)
    monkeypatch.setattr(faiss_index, "_active_embedding_model_name", lambda: "mock-embed-v1")

    sections = [
        {
            "node_id": "india:DPDP:8",
            "section_id": "8",
            "title": "Data fiduciary obligations",
            "text": "General obligations for processing personal data and privacy safeguards.",
            "jurisdiction": "india",
            "level": "central",
            "act_short": "DPDP",
        },
        {
            "node_id": "india:ICA:124",
            "section_id": "124",
            "title": "Contract of indemnity",
            "text": "Promise to save the other from loss caused by conduct.",
            "jurisdiction": "india",
            "level": "central",
            "act_short": "ICA",
        },
    ]
    index_path = faiss_index.build_index_for_jurisdiction("india", sections)
    assert index_path.exists() and index_path.stat().st_size > 0
    meta_info = json.loads((tmp_path / "india.index_meta.json").read_text(encoding="utf-8"))
    assert meta_info["vector_count"] == 2
    assert meta_info["dimensions"] == 4

    hits = faiss_index.vector_search("india", "personal data privacy breach", top_k=2)
    assert hits and hits[0]["node_id"] == "india:DPDP:8"
    assert hits[0]["source"] == "vector"
    assert hits[0]["score"] > hits[1]["score"]


def test_rrf_fusion_boosts_multi_stream_hit_and_attaches_signals(monkeypatch):
    g = nx.MultiDiGraph()
    g.add_node("clause_type:confidentiality", type="ClauseType", jurisdiction="india", attrs={})
    for nid, title, txt in [
        ("india:ITA:72", "Breach of confidentiality", "Penalty for breach of confidentiality and privacy."),
        ("india:ITA:72A", "Disclosure in breach of contract", "Disclosure of information in breach of lawful contract."),
    ]:
        g.add_node(nid, type="StatuteSection", jurisdiction="india", attrs={"title": title, "act_short": "ITA", "section_id": nid.split(":")[-1], "level": "central"})
        g.add_edge("clause_type:confidentiality", nid, type="REQUIRES", jurisdiction="india")

    monkeypatch.setattr(
        faiss_index,
        "load_index_for_jurisdiction",
        lambda jur: (
            None,
            [
                {"node_id": "india:ITA:72", "section_id": "72", "title": "Breach of confidentiality", "text": "Penalty for breach of confidentiality and privacy.", "jurisdiction": "india", "level": "central", "act_short": "ITA"},
                {"node_id": "india:ITA:72A", "section_id": "72A", "title": "Disclosure in breach of contract", "text": "Disclosure of information in breach of lawful contract.", "jurisdiction": "india", "level": "central", "act_short": "ITA"},
                {"node_id": "india:ICA:27", "section_id": "27", "title": "Restraint of trade", "text": "Restraint of trade is void.", "jurisdiction": "india", "level": "central", "act_short": "ICA"},
            ],
        ),
    )
    monkeypatch.setattr(
        faiss_index,
        "bm25_search",
        lambda jur, q, top_k=5, sub_jurisdiction=None: [
            {"node_id": "india:ITA:72A", "section_id": "72A", "title": "Disclosure in breach of contract", "text": "Disclosure of information in breach of lawful contract.", "jurisdiction": "india", "level": "central", "act_short": "ITA", "score": 5.0, "source": "bm25"},
            {"node_id": "india:ICA:27", "section_id": "27", "title": "Restraint of trade", "text": "Restraint of trade is void.", "jurisdiction": "india", "level": "central", "act_short": "ICA", "score": 2.0, "source": "bm25"},
        ],
    )
    monkeypatch.setattr(faiss_index, "vector_search", lambda *args, **kwargs: [])

    hits = hybrid_retriever.retrieve_grounding(
        g, "india", "disclosure in breach of confidentiality and lawful contract", "Confidentiality", top_k=3
    )
    by_id = {h["node_id"]: h for h in hits}
    assert by_id["india:ITA:72A"]["source"] == "hybrid"
    assert by_id["india:ITA:72A"]["retrieval_signals"]["graphRank"] is not None
    assert by_id["india:ITA:72A"]["retrieval_signals"]["bm25Rank"] == 1
    assert by_id["india:ITA:72A"]["score"] > by_id["india:ICA:27"]["score"]
    assert by_id["india:ICA:27"]["source"] == "bm25"


def test_verify_evidence_distinguishes_tiers_and_extracts_excerpt(monkeypatch):
    monkeypatch.setattr("app.scoring.evidence_verifier.is_gemini_enabled", lambda: False)
    flag = RiskFlag(
        clause_index=0,
        severity="high",
        title="Unlimited indemnity and liability exposure",
        body="Imposes uncapped indemnification and compensation for loss and damage.",
        confidence=0.9,
        risk_allocation_standard="foreseeability",
        disadvantaged_party="receiving party",
        citation=None,
        matched_span="The Receiving Party shall indemnify for all loss and damage with unlimited liability",
    )

    assert verify_evidence(flag, [], flag.matched_span).status == "evidence_unavailable"

    definition_hit = [
        {
            "node_id": "india:ICA:124",
            "title": "ICA Sec. 124 — Contract of indemnity",
            "text": "Preamble note. A contract of indemnity is a promise to save the other from loss and damage caused by breach or conduct.",
            "source": "hybrid",
            "retrieval_signals": {"graphRank": 1, "bm25Rank": 1, "vectorRank": None, "rrfScore": 0.036},
        }
    ]
    definition = verify_evidence(flag, definition_hit, flag.matched_span)
    assert definition.status == "partial_support"  # Definition alone cannot establish unlimited exposure.
    assert definition.supporting_excerpt and "indemnity" in definition.supporting_excerpt.lower()

    records = hybrid_retriever.statute_records("india")
    mismatch = verify_evidence(flag, [records["india:ICA:224"]], flag.matched_span, jurisdiction="india")
    assert mismatch.status in {"contextual_reference", "insufficient_evidence"}
    assert not mismatch.supporting_excerpt
    uk = hybrid_retriever.statute_records("uk")["uk:UCTA:2"]
    clause = "The supplier excludes all liability for death or personal injury caused by negligence."
    exclusion = SimpleNamespace(title="Exclusion of liability for death or personal injury", matched_span=clause)
    direct = verify_evidence(exclusion, [uk], clause, jurisdiction="uk")
    assert direct.status == "direct_support" and direct.supporting_excerpt in uk["text"]
    assert verify_evidence(exclusion, [uk], clause, jurisdiction="india").status == "evidence_unavailable"
    assert verify_evidence(exclusion, [uk], "Unless agreed, " + clause).status != "direct_support"

    context_hit = [
        {
            "node_id": "india:ICA:10",
            "title": "ICA Sec. 10 — What agreements are contracts",
            "text": "All agreements are contracts if made by free consent of parties competent to contract.",
            "source": "graph",
            "retrieval_signals": {"graphRank": 1, "bm25Rank": None, "vectorRank": None, "rrfScore": 0.020},
        }
    ]
    v_ctx = verify_evidence(flag, context_hit, flag.matched_span)
    assert v_ctx.status == "contextual_reference"

    weak_hit = [
        {
            "node_id": "india:TEST:999",
            "title": "Miscellaneous schedule",
            "text": "Procedural archive entry regarding registry ledger indexing.",
            "source": "bm25",
            "retrieval_signals": {"graphRank": None, "bm25Rank": 5, "vectorRank": None, "rrfScore": 0.015},
        }
    ]
    v_insuff = verify_evidence(flag, weak_hit, flag.matched_span)
    assert v_insuff.status == "insufficient_evidence"


def test_json_graph_roundtrip_and_corrupt_json_rejection(tmp_path, monkeypatch):
    monkeypatch.setattr(build_static_graph, "GRAPHS_DIR", tmp_path)
    monkeypatch.setattr(build_dynamic_graph, "GRAPHS_DIR", tmp_path)

    g = nx.MultiDiGraph()
    g.add_node("clause_type:confidentiality", id="clause_type:confidentiality", type="ClauseType", jurisdiction="india", attrs={"approved": True})
    g.add_node("india:ITA:72", id="india:ITA:72", type="StatuteSection", jurisdiction="india", attrs={"title": "Breach of confidentiality", "level": "central"})
    g.add_edge("clause_type:confidentiality", "india:ITA:72", key="REQUIRES:0", type="REQUIRES", jurisdiction="india")

    out_path = build_static_graph.save_jurisdiction_graph("india", g)
    assert out_path.name == "india.graph.json"
    loaded = build_dynamic_graph.load_static_subgraph("india")
    assert loaded.number_of_nodes() == 2
    assert loaded.number_of_edges() == 1
    assert audit_graph_for_leaks(loaded, "india") == []

    # Corrupt JSON must raise InvalidStaticGraphError
    out_path.write_text("{bad json", encoding="utf-8")
    with pytest.raises(build_dynamic_graph.InvalidStaticGraphError):
        build_dynamic_graph.load_static_subgraph("india")


def test_check_api_exposes_phase2_evidence_fields_and_rrf_signals():
    sample = (
        "1. Confidentiality\n"
        "The Receiving Party shall keep confidential information secret forever, including publicly available data.\n\n"
        "2. Governing Law\n"
        "This Agreement shall be governed by the laws of India."
    )
    upload = UploadFile(filename="phase2_sample.txt", file=io.BytesIO(sample.encode("utf-8")))
    body = asyncio.run(routes_check.check_contract("india", "nda_service", upload))

    all_flags = [f for items in body["stages"].values() for f in items]
    assert all_flags
    valid_tiers = {
        "direct_support", "partial_support", "contextual_reference",
        "insufficient_evidence", "evidence_unavailable",
    }
    for f in all_flags:
        assert f["evidenceStatus"] in valid_tiers
        assert "evidenceReason" in f
        assert "supportingExcerpt" in f
        for cit in f.get("citations") or []:
            sig = cit.get("retrievalSignals")
            assert isinstance(sig, dict)
            assert {"graphRank", "bm25Rank", "vectorRank", "rrfScore"} <= set(sig.keys())
