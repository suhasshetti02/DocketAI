"""Local-only, repeatability and scaling checks with synthetic documents."""
import asyncio
import gc
import io
import json
import os
import socket
import sys
import tracemalloc
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
from types import SimpleNamespace

import pytest
from fastapi import UploadFile
from starlette.requests import Request
from starlette.responses import Response

from app.api.routes_check import check_contract
from app.api.routes_draft import DraftRequest, draft_contract
from app.api.routes_redline import RedlineRequest, ReanalyzeRequest, redline_clause, reanalyze_contract
from app.classification.clause_classifier import ClauseClassifier
from app.classification.semantic_extractor import extract_all_semantics
from app.graph import contradiction_detector as cd
from app.ingestion.segmenter import segment_into_clauses
from app.llm import gemini_client as gemini
from app.main import processing_policy
from app.pipeline import run_pipeline
from app.provider_policy import request_scope
from app.retrieval import faiss_index
from eval.sprint_benchmark import fixture
from eval.sprint_differential import generated

SCOPE = {"jurisdiction": "india", "domain": "nda_service"}


@pytest.fixture
def blocked(monkeypatch):
    attempts = []

    def fail(*args, **kwargs):
        attempts.append(1)
        raise RuntimeError("blocked test operation")

    connect = socket.socket.connect

    def restricted(sock, address):
        if isinstance(address, tuple) and address[0] in {"127.0.0.1", "::1"}:
            return connect(sock, address)  # Windows event loop socketpair
        return fail()

    monkeypatch.setattr(socket.socket, "connect", restricted)
    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-sprint-credential")
    monkeypatch.setenv("GOOGLE_API_KEY", "synthetic-backup-credential")
    monkeypatch.setenv("DOCKET_EMBEDDING_BACKEND", "gemini")
    monkeypatch.delenv("DOCKET_ALLOW_CLOUD", raising=False)
    fake = SimpleNamespace(Client=fail, types=SimpleNamespace())
    monkeypatch.setitem(sys.modules, "google", SimpleNamespace(genai=fake))
    monkeypatch.setitem(sys.modules, "google.genai", fake)
    return attempts


def test_default_denies_every_provider_path(blocked):
    async def exercise():
        text = fixture(5, "conflict").decode() + "The supplier shall indemnify the client without limit."
        report = await check_contract(**SCOPE, file=UploadFile(filename="test.txt", file=io.BytesIO(text.encode())))
        assert report["conflicts"] and report["llmConfigured"] is False
        assert report["summary"]["high"] > 0
        draft = await draft_contract(DraftRequest(**SCOPE, answers=dict(
            party_a="Alpha", party_b="Beta", scope="Software services", term_months=12, auto_renew="No")))
        assert draft["draftText"] and not draft["report"]["llmEnabled"]
        edit = await redline_clause(RedlineRequest(**SCOPE, clause_index=0, clause_text=text,
                                    clause_type="Indemnification", risk_title="Unlimited indemnification"))
        assert edit["source"] == "deterministic" and edit["proposedText"]
        revised = await reanalyze_contract(ReanalyzeRequest(**SCOPE, contract_text=text))
        assert revised["report"]["conflicts"] == report["conflicts"]
        assert gemini.generate_text(text) is None
        assert await gemini.agenerate_json(text) is None
        assert faiss_index._embed_texts([text]) is None

    with request_scope(consent=True) as state:
        asyncio.run(exercise())
        assert state.attempts == 0
    assert not blocked


def test_consent_and_provider_failure_are_request_scoped(blocked, monkeypatch):
    monkeypatch.setenv("DOCKET_ALLOW_CLOUD", "1")

    async def check(headers, allowed):
        req = Request({"type": "http", "headers": headers})

        async def handler(_):
            await asyncio.sleep(0)
            assert gemini.is_gemini_enabled() is allowed
            assert await asyncio.to_thread(gemini.is_gemini_enabled) is allowed
            assert gemini.generate_text("synthetic") is None
            return Response()

        await processing_policy(req, handler)

    async def run():
        header = (b"x-docket-processing", b"cloud")
        await asyncio.gather(check([header], True), check([], False),
                             check([header, header], False), check([(header[0], b"yes")], False))
        assert not gemini.is_gemini_enabled()

    asyncio.run(run())
    assert len(blocked) == 1  # Only the consenting request reached the fake constructor.


@pytest.mark.parametrize("payload", ["[]", "null", "false", '"text"', "{bad"])
def test_malformed_generation(payload):
    assert gemini._parse_json_response(payload) is None


@pytest.mark.parametrize("kind,n", [("repeated", 1500), ("distinct", 50), ("compatible", 50)])
def test_long_identity_and_compatible_clauses(kind, n):
    text = fixture(n, kind).decode().strip()
    result = run_pipeline(text, **SCOPE)
    assert not result.conflicts
    assert len(result.clauses) == len(result.extracted_semantics) == result.clauses_reviewed == n
    for i, (c, sem) in enumerate(zip(result.clauses, result.extracted_semantics)):
        assert c["index"] == i == sem["clause_index"]
        assert text[c["startChar"]:c["endChar"]] == c["text"]
    assert len({c["text"] for c in result.clauses}) == {"distinct": n, "repeated": 1, "compatible": 2}[kind]


def test_candidate_index_matches_exhaustive_pairs(monkeypatch):
    optimized = cd._candidate_pairs
    for i, text in enumerate(generated()):
        domain = "rental_tenancy" if i % 2 else "nda_service"
        clauses = ClauseClassifier().classify(segment_into_clauses(text))
        semantics = extract_all_semantics(clauses, "india", domain)
        args = (clauses, semantics, "india", domain)
        monkeypatch.setattr(cd, "_candidate_pairs", optimized)
        indexed = cd.detect_cross_clause_contradictions(*args)
        monkeypatch.setattr(cd, "_candidate_pairs", lambda facts: combinations(range(len(facts)), 2))
        assert indexed == cd.detect_cross_clause_contradictions(*args)


def test_cache_invalidation(tmp_path, monkeypatch):
    monkeypatch.setattr(faiss_index, "FAISS_DIR", tmp_path)
    path = tmp_path / "india.metadata.json"
    for i, term in enumerate(["arbitration", "negligence"]):
        path.write_text(json.dumps([dict(jurisdiction="india", node_id="india:test", text=term)]))
        os.utime(path, (1700000000 + i, 1700000000 + i))
        assert bool(faiss_index.bm25_search("india", "arbitration")) == (i == 0)
        assert faiss_index.bm25_search("india", term)[0]["text"] == term


def test_parallel_reports_and_repeated_text_are_independent():
    def analyze(marker):
        return run_pipeline(f"Supplier shall keep confidential information for {marker} private.", **SCOPE)
    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.map(analyze, ["Alphatest", "Betatest"])
    assert "Betatest" not in str(a) and "Alphatest" not in str(b)
    a.flags[0]["title"] = "changed"
    assert "changed" != analyze("Alphatest").flags[0]["title"]


def test_memory_after_repeated_requests():
    text = fixture(20, "repeated").decode()
    run_pipeline(text, **SCOPE)
    tracemalloc.start()
    try:
        for _ in range(2):
            run_pipeline(text, **SCOPE)
        gc.collect()
        before = tracemalloc.get_traced_memory()[0]
        for _ in range(6):
            run_pipeline(text, **SCOPE)
        gc.collect()
        assert tracemalloc.get_traced_memory()[0] - before < 2 * 1024 * 1024
    finally:
        tracemalloc.stop()


def test_multi_finding_harness_and_checkpoint(tmp_path, monkeypatch):
    # The live harness is outside the importable backend package.
    import importlib.util
    from pathlib import Path
    from app.api.report_serializer import serialize_report

    script = Path(__file__).resolve().parents[2] / "final_validation/run_demo_api_audit.py"
    spec = importlib.util.spec_from_file_location("audit", script)
    audit = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(audit)
    text = (
        "1. Scope of Services\nThe scope may be changed by the Disclosing Party without written consent. "
        "The Disclosing Party may withhold any payment indefinitely without providing a reason. "
        "The Receiving Party shall indemnify the Disclosing Party with unlimited liability regardless of fault."
    )
    report = serialize_report(run_pipeline(text, **SCOPE), **SCOPE)
    findings, _ = audit.validate_report(report, "india")
    assert len(findings) >= 2 and report["clausesReviewed"] == 1
    findings[0]["clauseIndex"] = 999
    with pytest.raises(AssertionError):
        audit.validate_report(report, "india")

    monkeypatch.setattr(audit, "output", tmp_path / "rows.json")

    def interrupted():
        audit.record("Synthetic", "First", "demo", "ok", "ok", True)
        assert json.loads(audit.output.read_text())[0]["status"] == "PASS"
        raise audit.requests.Timeout()

    monkeypatch.setattr(audit, "run_cases", interrupted)
    assert audit.main() == 1
    assert [r["status"] for r in json.loads(audit.output.read_text())] == ["PASS", "FAIL"]


def test_invalid_content_does_not_call_provider(blocked):
    from fastapi import HTTPException
    upload = UploadFile(filename="invalid.pdf", file=io.BytesIO(b"invalid"))
    with pytest.raises(HTTPException) as exc:
        asyncio.run(check_contract(**SCOPE, file=upload))
    assert exc.value.status_code == 400
    assert not blocked


def test_duplicate_terms_have_separate_mutable_obligations():
    text = "The supplier shall indemnify the client without limit.\n" * 2
    clauses = ClauseClassifier().classify(segment_into_clauses(text))
    a, b = extract_all_semantics(clauses, **SCOPE)
    assert a.obligations == b.obligations and a.clause_index != b.clause_index
    assert a.obligations is not b.obligations
    assert a.clause_types is not b.clause_types
