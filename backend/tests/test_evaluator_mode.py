import os
import secrets
import fitz
import pytest
from fastapi.testclient import TestClient

from app import evaluator_auth
from app.demo_policy import DEMO_SAMPLES
from app.main import app
from app.retrieval import local_embedder


def _make_pdf_bytes(text: str) -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 60), text)
    raw = doc.tobytes()
    doc.close()
    return raw


@pytest.fixture(autouse=True)
def _reset_eval_state():
    evaluator_auth.clear_evaluator_sessions()
    yield
    evaluator_auth.clear_evaluator_sessions()


def test_public_demo_evaluator_flow_and_limits(monkeypatch):
    monkeypatch.setenv("DOCKET_PUBLIC_DEMO", "1")
    monkeypatch.setenv("DOCKET_ALLOW_CLOUD", "0")
    monkeypatch.setenv("DOCKET_EVALUATOR_PASSWORD", "StrongEvalPass!2026")
    monkeypatch.setenv("DOCKET_EVALUATOR_UPLOAD_MB", "3")

    custom_pdf = _make_pdf_bytes(
        "FICTIONAL SERVICES AGREEMENT\n"
        "1. Payment Terms\n"
        "The Client may withhold any payment indefinitely without reason.\n"
        "2. Liability\n"
        "Provider liability is unlimited for all indirect losses.\n"
    )

    with TestClient(app) as client:
        # 1. Anonymous custom upload is rejected; approved sample still works with ONNX + FAISS + Ask.
        r_anon = client.post(
            "/api/check",
            files={"file": ("custom.pdf", custom_pdf, "application/pdf")},
            data={"jurisdiction": "india", "domain": "nda_service", "party_role": "receiving_party"},
        )
        assert r_anon.status_code == 403
        assert "DEMO_SAMPLE_ONLY" in r_anon.json()["detail"]

        ask_sess = secrets.token_hex(32)
        r_sample = client.post(
            "/api/check",
            headers={"X-Docket-Session": ask_sess},
            files={"file": ("india_nda.txt", DEMO_SAMPLES["india_nda_onesided"].encode("utf-8"), "text/plain")},
            data={"jurisdiction": "india", "domain": "nda_service", "party_role": "receiving_party"},
        )
        assert r_sample.status_code == 200
        sample_body = r_sample.json()
        if os.getenv("DOCKET_EMBEDDING_BACKEND", "auto").lower() != "off":
            assert sample_body["executionTrace"]["embedding"]["active"] is True
            assert sample_body["executionTrace"]["faiss"]["vectorCount"] == 1313
        assert sample_body["llmEnabled"] is False

        r_sample_ask = client.post(
            "/api/ask",
            headers={"X-Docket-Session": ask_sess},
            json={
                "documentId": sample_body["documentId"],
                "documentVersion": sample_body["documentVersion"],
                "question": "what should I push to soften before signing?",
                "focus": [],
                "history": [],
                "activePerspective": None,
            },
        )
        assert r_sample_ask.status_code == 200
        assert r_sample_ask.json()["mode"] == "local"
        if os.getenv("DOCKET_EMBEDDING_BACKEND", "auto").lower() != "off" and local_embedder.model_files_ready()[0]:
            assert "semantic" in r_sample_ask.json()["routing"]["method"]

        # 2. Failed login is rejected and rate-limited after 5 failures.
        for _ in range(5):
            r_bad = client.post("/api/evaluator/login", json={"password": "wrong-password"})
            assert r_bad.status_code == 401
        r_locked = client.post("/api/evaluator/login", json={"password": "StrongEvalPass!2026"})
        assert r_locked.status_code == 429

        # Reset rate-limit bucket and log in legitimately.
        evaluator_auth.clear_evaluator_sessions()
        r_login = client.post("/api/evaluator/login", json={"password": "StrongEvalPass!2026"})
        assert r_login.status_code == 200
        eval_token = r_login.json()["token"]
        assert r_login.json()["limits"]["maxUploadMb"] == 3

        # 3. Over-3MB upload is rejected even for authenticated evaluators.
        oversized = b"%PDF-1.4\n" + (b"A" * (3 * 1024 * 1024 + 128))
        r_big = client.post(
            "/api/check",
            headers={"X-Docket-Evaluator": eval_token},
            files={"file": ("big.pdf", oversized, "application/pdf")},
            data={"jurisdiction": "india", "domain": "nda_service", "party_role": "receiving_party"},
        )
        assert r_big.status_code == 413

        # 4. Authenticated fictional custom PDF is analyzed with ONNX + FAISS + Ask Docket.
        eval_ask_sess = secrets.token_hex(32)
        r_custom = client.post(
            "/api/check",
            headers={"X-Docket-Evaluator": eval_token, "X-Docket-Session": eval_ask_sess},
            files={"file": ("fictional_custom.pdf", custom_pdf, "application/pdf")},
            data={"jurisdiction": "india", "domain": "nda_service", "party_role": "receiving_party"},
        )
        assert r_custom.status_code == 200
        custom_body = r_custom.json()
        if os.getenv("DOCKET_EMBEDDING_BACKEND", "auto").lower() != "off":
            assert custom_body["executionTrace"]["embedding"]["active"] is True
            assert custom_body["executionTrace"]["faiss"]["vectorCount"] == 1313
        assert custom_body["llmEnabled"] is False

        r_custom_ask = client.post(
            "/api/ask",
            headers={"X-Docket-Evaluator": eval_token, "X-Docket-Session": eval_ask_sess},
            json={
                "documentId": custom_body["documentId"],
                "documentVersion": custom_body["documentVersion"],
                "question": "Explain Section 1",
                "focus": [],
                "history": [],
                "activePerspective": None,
            },
        )
        assert r_custom_ask.status_code == 200

        # 5. Expired / logged-out evaluator session is rejected on /api/check and /api/ask.
        with evaluator_auth._LOCK:
            evaluator_auth._SESSIONS[eval_token] = 0.0  # force expiry
        r_exp_ask = client.post(
            "/api/ask",
            headers={"X-Docket-Evaluator": eval_token, "X-Docket-Session": eval_ask_sess},
            json={
                "documentId": custom_body["documentId"],
                "documentVersion": custom_body["documentVersion"],
                "question": "Explain Section 1",
                "focus": [],
                "history": [],
                "activePerspective": None,
            },
        )
        assert r_exp_ask.status_code == 401
        assert "EVALUATOR_SESSION_EXPIRED" in r_exp_ask.json()["detail"]

        r_exp_check = client.post(
            "/api/check",
            headers={"X-Docket-Evaluator": eval_token},
            files={"file": ("fictional_custom.pdf", custom_pdf, "application/pdf")},
            data={"jurisdiction": "india", "domain": "nda_service", "party_role": "receiving_party"},
        )
        assert r_exp_check.status_code == 403


def test_two_evaluator_sessions_are_isolated_and_logout_revokes(monkeypatch):
    monkeypatch.setenv("DOCKET_PUBLIC_DEMO", "1")
    monkeypatch.setenv("DOCKET_ALLOW_CLOUD", "0")
    monkeypatch.setenv("DOCKET_EVALUATOR_PASSWORD", "StrongEvalPass!2026")

    pdf_a = _make_pdf_bytes("1. Payment\nAlpha Corp shall pay INR 10,000 within 10 days.")
    pdf_b = _make_pdf_bytes("1. Liability\nBeta Ltd liability is unlimited for all claims.")

    with TestClient(app) as client:
        tok_a = client.post("/api/evaluator/login", json={"password": "StrongEvalPass!2026"}).json()["token"]
        tok_b = client.post("/api/evaluator/login", json={"password": "StrongEvalPass!2026"}).json()["token"]
        assert tok_a != tok_b

        sess_a = secrets.token_hex(32)
        sess_b = secrets.token_hex(32)
        body_a = client.post(
            "/api/check",
            headers={"X-Docket-Evaluator": tok_a, "X-Docket-Session": sess_a},
            files={"file": ("alpha.pdf", pdf_a, "application/pdf")},
            data={"jurisdiction": "india", "domain": "nda_service", "party_role": "receiving_party"},
        ).json()
        body_b = client.post(
            "/api/check",
            headers={"X-Docket-Evaluator": tok_b, "X-Docket-Session": sess_b},
            files={"file": ("beta.pdf", pdf_b, "application/pdf")},
            data={"jurisdiction": "india", "domain": "nda_service", "party_role": "receiving_party"},
        ).json()

        # Evaluator B cannot query Evaluator A's snapshot with own session (410) OR even A's session (401).
        r_cross_own = client.post(
            "/api/ask",
            headers={"X-Docket-Evaluator": tok_b, "X-Docket-Session": sess_b},
            json={"documentId": body_a["documentId"], "documentVersion": body_a["documentVersion"], "question": "Explain Section 1", "focus": [], "history": []},
        )
        assert r_cross_own.status_code == 409

        r_cross_hijack = client.post(
            "/api/ask",
            headers={"X-Docket-Evaluator": tok_b, "X-Docket-Session": sess_a},
            json={"documentId": body_a["documentId"], "documentVersion": body_a["documentVersion"], "question": "Explain Section 1", "focus": [], "history": []},
        )
        assert r_cross_hijack.status_code == 401

        # Logout invalidates tok_a server-side on /api/check and /api/ask while tok_b still works.
        assert client.post("/api/evaluator/logout", headers={"X-Docket-Evaluator": tok_a}).status_code == 200
        assert client.post(
            "/api/ask",
            headers={"X-Docket-Evaluator": tok_a, "X-Docket-Session": sess_a},
            json={"documentId": body_a["documentId"], "documentVersion": body_a["documentVersion"], "question": "Explain Section 1", "focus": [], "history": []},
        ).status_code == 401
        assert client.post(
            "/api/check",
            headers={"X-Docket-Evaluator": tok_a},
            files={"file": ("alpha.pdf", pdf_a, "application/pdf")},
            data={"jurisdiction": "india", "domain": "nda_service", "party_role": "receiving_party"},
        ).status_code == 403
        assert client.post(
            "/api/ask",
            headers={"X-Docket-Evaluator": tok_b, "X-Docket-Session": sess_b},
            json={"documentId": body_b["documentId"], "documentVersion": body_b["documentVersion"], "question": "Explain Section 1", "focus": [], "history": []},
        ).status_code == 200


def test_localhost_remains_unrestricted_without_evaluator(monkeypatch):
    monkeypatch.setenv("DOCKET_PUBLIC_DEMO", "0")
    custom_pdf = _make_pdf_bytes("1. Scope\nThe Supplier shall deliver software within 14 days.")
    with TestClient(app) as client:
        r = client.post(
            "/api/check",
            files={"file": ("local.pdf", custom_pdf, "application/pdf")},
            data={"jurisdiction": "uk", "domain": "nda_service", "party_role": "service_provider"},
        )
        assert r.status_code == 200
        if os.getenv("DOCKET_EMBEDDING_BACKEND", "auto").lower() != "off":
            assert r.json()["executionTrace"]["faiss"]["vectorCount"] == 1233
