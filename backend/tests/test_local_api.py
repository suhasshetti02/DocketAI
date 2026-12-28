"""Synthetic local integration check. Never calls an external model."""
import socket
import threading
import time

import pytest
import requests
import uvicorn

from app.main import app
from app import limits
from app.readiness import local_status


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("DOCKET_ALLOW_CLOUD", "0")
    monkeypatch.setenv("DOCKET_PROFILE", "1")
    local_status.cache_clear()
    with socket.socket() as sock, requests.Session() as http:
        http.trust_env = False
        sock.bind(("127.0.0.1", 0))
        url = "http://127.0.0.1:%d/api/" % sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_level="error", loop="asyncio"))
        thread = threading.Thread(target=server.run, kwargs={"sockets":[sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(200):
                if server.started:
                    break
                time.sleep(.025)
            assert server.started
            def call(path, **options):
                response = http.request("POST" if options else "GET", url+path, timeout=30, **options)
                assert response.headers.get("X-Docket-Provider-Attempts","0") == "0"
                return response
            yield call
        finally:
            server.should_exit = True
            thread.join(5)
            assert not thread.is_alive()


def test_private_workflow(api):
    health = api("health")
    assert health.ok and health.json()["status"] == "ok"
    ready = api("ready")
    data = ready.json()
    assert ready.ok and data["ready"] and not data["providerVerified"], data
    assert set(data["regions"]) == {"india", "uk"}
    assert not data["cloudAvailable"]
    assert not any(r["dense"] for r in data["regions"].values())
    assert api("ask",headers={"Origin":"https://invalid.example"},json={}).status_code == 403
    assert api("ask",data=b"X"*8200).status_code == 413
    invalid = api("ask",json={"question":"private-marker"*60})
    assert invalid.status_code == 422 and "private-marker" not in invalid.text
    scope = dict(jurisdiction="india",domain="nda_service")
    assert api("check",data=scope,files={"file":("fake.pdf",b"not a PDF")}).status_code == 400
    text = "1. The Client may withhold any payment indefinitely without providing a reason."
    headers = {"X-Docket-Session":"a"*64,"Origin":"http://127.0.0.1:5174"}
    review = api("check",data=scope,headers=headers,files={"file":("sample.txt",text)})
    assert review.ok and review.headers["Access-Control-Allow-Origin"]==headers["Origin"], review.text[:200]
    report = review.json()
    assert report["inherentSummary"]["high"] and not report["llmEnabled"]
    question = dict(documentId=report["documentId"], documentVersion=report["documentVersion"],question="Explain clause 1")
    assert api("ask",json=question).status_code==410
    assert api("ask",json=question,headers=headers).json()["sources"][0]["quote"]==text
    draft = api("draft",json=scope | {"answers":dict(party_a="Alpha",party_b="Beta",term_months=12,
                auto_renew="No",scope="Software development services")},headers={"X-Docket-Session":"b"*64})
    assert draft.ok and draft.json()["draftText"]
    assert api("ask",json=question,headers={"X-Docket-Session":"b"*64}).status_code==409
    body = scope | dict(contract_text=text,accepted_revisions=[{}]*(limits.REVISIONS+1))
    assert api("reanalyze",json=body).status_code==422
    body["accepted_revisions"]=[dict(proposedText="a"*100001)]
    assert api("reanalyze",json=body).status_code==422
    revised = "1. The Client shall pay all undisputed invoices within 30 days."
    body["accepted_revisions"]=[dict(documentId=question["documentId"],documentVersion=question["documentVersion"],
        clauseIndex=0, startChar=0, endChar=len(text), originalText=text, proposedText=revised, approvedMaterialText=revised)]
    preview = api("reanalyze",json=body)
    assert preview.ok and preview.json()["delta"]["highAfter"]==0, preview.text[:200]
    export = api("export-redline-docx",json=body)
    assert export.content.startswith(b"PK") and "no-store" in export.headers["Cache-Control"]
