"""Compute ordered conflict fingerprints in an isolated baseline or candidate checkout."""
import hashlib
import json
import os
from pathlib import Path
import random
import sys

from app.classification.clause_classifier import ClauseClassifier
from app.classification.semantic_extractor import extract_all_semantics
from app.graph.contradiction_detector import detect_cross_clause_contradictions
from app.ingestion.segmenter import segment_into_clauses

SAMPLES = (
    "Each party's aggregate liability is capped at fees paid in the last 12 months.",
    "The supplier shall indemnify the client without limit.",
    "Subject to the liability cap, supplier shall indemnify the client.",
    "The client shall pay invoices within 30 days.",
    "The client shall pay invoices within 60 days.",
    "The party must dispute the invoice within 7 days.",
    "Either party may terminate upon 10 days written notice.",
    "Termination requires 45 days prior notice.",
    "This agreement is governed by the laws of India.",
    "The laws of England and Wales apply.",
    "The courts of Mumbai have jurisdiction.",
    "The courts of London have jurisdiction.",
    "The term of this agreement is 12 months.",
    "The initial term is 2 years.",
    "The agreement shall renew automatically.",
    "The agreement shall not renew automatically.",
    "The receiving party shall keep confidential information secret forever.",
    "Confidentiality shall apply for 3 years excluding public domain information.",
    "The tenant shall pay a deposit of INR 50,000.",
    "The deposit is INR 25,000.",
)


def generated():
    rng = random.Random(410)
    for i in range(100):
        yield "\n".join(rng.choices(SAMPLES, k=5 + i % 21))


def cases():
    for i, text in enumerate(generated()):
        yield f"generated_{i}", text, "india", "rental_tenancy" if i % 2 else "nda_service"
    for r in json.loads(Path("eval/datasets/benchmark_contracts.json").read_text(encoding="utf8")):
        yield r["id"], r["text"], r["jurisdiction"], r["domain"]
    for p in sorted(Path("../demo_contracts").glob("0[1-8]*.txt")):
        yield (p.stem, p.read_text(encoding="utf8"), "uk" if "uk" in p.name else "india",
               "rental_tenancy" if "rental" in p.name else "nda_service")


def main():
    if any(os.getenv(k) for k in ("GOOGLE_API_KEY", "GEMINI_API_KEY")) or Path(".env").exists():
        raise SystemExit("Use the isolated offline backend")
    from app.pipeline import run_pipeline
    from app.api.report_serializer import serialize_report
    rows = {}
    for name, text, jur, domain in cases():
        clauses = ClauseClassifier().classify(segment_into_clauses(text))
        semantics = extract_all_semantics(clauses, jur, domain)
        pairs = detect_cross_clause_contradictions(clauses, semantics, jur, domain)
        payload = json.dumps([c.model_dump() for c in pairs], sort_keys=True)
        rows[name] = [len(pairs), hashlib.sha256(payload.encode()).hexdigest()]
        if name[0].isdigit():
            report = serialize_report(run_pipeline(text, jur, domain), jur, domain)
            del report["generatedAt"]
            rows[name].append(hashlib.sha256(json.dumps(report, sort_keys=True).encode()).hexdigest())
    Path(sys.argv[1]).write_text(json.dumps(rows, indent=2))
    print(len(rows), "cases,", sum(v[0] for v in rows.values()), "conflicts")


if __name__ == "__main__":
    main()
