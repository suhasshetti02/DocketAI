"""Run Docket's live API demonstration checks against an active local backend."""
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import fitz
import requests

ROOT = Path(__file__).resolve().parent.parent
base_url = os.getenv("DOCKET_AUDIT_URL", "http://127.0.0.1:8011")
rows = []
measurements = []
output = Path(os.getenv("DOCKET_API_RESULTS", ROOT / "final_validation" / "demo_audit_api.json"))
last_record = time.perf_counter()


def record(feature, scenario, source, expected, actual, passed):
    global last_record
    now = time.perf_counter()
    elapsed = round(now - last_record, 5)
    last_record = now
    rows.append(dict(seconds=elapsed, id=f"API-{len(rows)+1:02}", feature=feature, scenario=scenario,
                     input=source, expected=expected, actual=actual, status="PASS" if passed else "FAIL"))
    rows[-1]["requests"] = measurements.copy()
    measurements.clear()
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = output.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows, indent=2), encoding="utf-8")
    tmp.replace(output)


def post(path, **kwargs):
    started = time.perf_counter()
    response = requests.post(base_url + path, timeout=60, **kwargs)
    attempts = response.headers.get("X-Docket-Provider-Attempts")
    measurements.append(dict(route=path, status=response.status_code,
                             seconds=round(time.perf_counter() - started, 5),
                             timing=response.headers.get("Server-Timing"), attempts=attempts))
    if attempts is not None:
        assert attempts == "0"
    return response


def check(name, jurisdiction="india", domain="nda_service", content=None):
    return post("/api/check", data=dict(jurisdiction=jurisdiction, domain=domain),
                       files={"file": (name, (ROOT/"demo_contracts"/name).read_bytes() if content is None else content)})


def validate_report(report, jurisdiction):
    flags = [flag for group in report["stages"].values() for flag in group]
    citations = {f["citationId"] for f in flags if f.get("citationId")}
    citations.update(c["nodeId"] for f in flags for c in f["citations"] if c.get("nodeId"))
    clause_ids = [clause["index"] for clause in report["clauses"]]
    assert len(set(clause_ids)) == len(clause_ids) == report["clausesReviewed"]
    assert {flag["clauseIndex"] for flag in flags} == set(clause_ids)
    assert all(c.startswith(jurisdiction + ":") for c in citations)
    assert report["llmEnabled"] is False and report["llmConfigured"] is False
    return flags, citations


def main():
    global last_record
    rows.clear()
    measurements.clear()
    last_record = time.perf_counter()
    try:
        return run_cases()
    except (requests.RequestException, AssertionError, KeyError, TypeError, ValueError) as exc:
        record("Harness", "Scenario interrupted", f"case {len(rows)+1}",
               "Valid response within deadline", type(exc).__name__, False)
        return 1


def run_cases():
    reports = {}
    positive = [
        ("01_india_nda_unfavorable.pdf","india","nda_service"),
        ("01_india_nda_unfavorable.docx","india","nda_service"),
        ("01_india_nda_unfavorable.txt","india","nda_service"),
        ("02_india_nda_balanced.txt","india","nda_service"),
        ("03_india_services_agreement.txt","india","nda_service"),
        ("04_india_rental_tenancy.txt","india","rental_tenancy"),
        ("05_uk_nda_service.txt","uk","nda_service"),
        ("06_uk_rental_tenancy.txt","uk","rental_tenancy"),
        ("07_india_missing_clauses.txt","india","nda_service"),
        ("08_india_present_inadequate.txt","india","nda_service"),
    ]
    for name, iso, domain in positive:
        res = check(name, iso, domain)
        actual = str(res.status_code)
        passed = False
        if res.ok:
            report = reports[name] = res.json()
            flags, citations = validate_report(report, iso)
            passed = bool(flags) and report["domain"] == domain and (
                bool(citations) or not name.startswith(("01", "05", "06")))
            actual = f"{report['clausesReviewed']} clauses, {len(flags)} findings, {report['summary']}, citations={sorted(citations)}"
        record("Review", f"{iso}/{domain}", name, "Deterministic report with scoped citations", actual, passed)
    identical = len({json.dumps(reports[n]["summary"], sort_keys=True) for n,_,_ in positive[:3]}) == 1
    record("Review", "Format equivalence", "01 PDF/DOCX/TXT", "Identical counts", str(identical), identical)
    pdf = fitz.open()
    pdf.new_page().insert_text((60, 60), "Confidential information must remain private.")
    encrypted = pdf.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="test")
    for name, content, code in [
        ("09_empty_whitespace.txt",None,"EMPTY_DOCUMENT"), ("10_corrupted_invalid.pdf",None,"CORRUPTED_DOCUMENT"),
        ("11_scanned_image_only.pdf",None,"SCANNED_DOCUMENT"), ("12_unsupported_extension.csv",None,"UNSUPPORTED_FILE_TYPE"),
        ("protected.pdf",encrypted,"ENCRYPTED_DOCUMENT"),
        ("oversized.txt",b"x"*(15*1024*1024+1),"FILE_TOO_LARGE"),
        ("incorrect.pdf",b"This is a synthetic plain-text contract.","CORRUPTED_DOCUMENT"),
    ]:
        res = check(name, content=content)
        detail = res.json().get("detail","")
        record("Ingestion",code,name,"HTTP 400 with matching code",f"{res.status_code} {detail.split(':')[0]}",res.status_code==400 and detail.startswith(code))
    for iso in ("india", "uk"):
        for domain, answers, expected in [
            ("nda_service", dict(party_a="Cafe Alpha", party_b="Beta Services", term_months=13, auto_renew="Yes", scope="Software services"), ("13 months","Auto-renewal is Yes","Software services")),
            ("rental_tenancy", dict(landlord="Alpha Estates", tenant="Beta Services", term_months=10, deposit_amount="1500", renewal_notice_days=45), ("10 months","1500","45 days")),
        ]:
            res = post("/api/draft", json=dict(jurisdiction=iso,domain=domain,answers=answers))
            data = res.json()
            passed = res.ok and all(token in data["draftText"] for token in expected)
            if passed:
                validate_report(data["report"], iso)
            record("Draft",f"{iso}/{domain}","Synthetic interview answers","Correct values and scoped analysis",str(res.status_code),passed)
    for iso,domain in [("us","rental_tenancy"),("france","nda_service"),("us","nda_service")]:
        res = check("01_india_nda_unfavorable.txt",iso,domain)
        record("Scope","Unsupported runtime",f"{iso}/{domain}","HTTP 400",str(res.status_code),res.status_code==400)
    with ThreadPoolExecutor(max_workers=4) as pool:
        cases = positive[:1]+positive[5:8]
        results = list(pool.map(lambda c: check(*c),cases))
    passed = all(res.ok and res.json()["jurisdiction"]==args[1] and validate_report(res.json(),args[1])[0] for res,args in zip(results,cases))
    record("Reliability","Concurrent mixed jurisdictions","Four simultaneous uploads","Independent reports",str([r.status_code for r in results]),passed)
    for name,data in [
        ("unicode.txt","Caf\u00e9 Alpha shall keep the information confidential.".encode("utf-16")),
        ("nested.txt",b"1. Services\nThe supplier shall perform the services.\n1.1 Scope\n(a) Maintain the service.\n(b) Deliver a written report."),
        ("long.txt",b"The supplier shall deliver the scheduled work and keep confidential information private.\n"*1500),
    ]:
        try:
            result = check(name, content=data)
            report = result.json()
            validate_report(report, "india")
            n = report["clausesReviewed"]
            passed = result.ok and n > 0 and (name != "long.txt" or n == 1500)
            attempts = result.headers.get("X-Docket-Provider-Attempts")
            if attempts is not None:
                passed = passed and attempts == "0"
            record("Ingestion", "Text variation", name, "Analyzed with nonzero clauses",
                   dict(status=result.status_code, clauses=n, attempts=attempts,
                        timing=result.headers.get("Server-Timing")), passed)
        except requests.Timeout:
            record("Ingestion", "Text variation", name, "Response within 60 seconds", "Timeout", False)
    print(f"{sum(r['status']=='PASS' for r in rows)}/{len(rows)} live API scenarios passed")
    return int(any(r["status"] != "PASS" for r in rows))


if __name__ == "__main__":
    raise SystemExit(main())
