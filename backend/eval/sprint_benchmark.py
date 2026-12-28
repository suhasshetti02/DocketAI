"""Standalone offline benchmark. Run from an isolated backend copy without .env."""
import _thread
import argparse
import cProfile
import gc
import hashlib
import importlib
import json
import os
from pathlib import Path
import pstats
import shutil
import sys
import threading
import time
import tracemalloc
from collections import Counter
from functools import wraps

SIZES = (50, 100, 250, 500, 750, 1000, 1500)
KINDS = ("repeated", "distinct", "mixed", "conflict", "compatible")
LINE = "The supplier shall deliver the scheduled work and keep confidential information private."
PAY = "The client shall pay the invoice within {} days."


def fixture(size, kind):
    pool = [LINE, PAY.format(30), "The agreement is governed by the laws of India.",
            "The supplier shall indemnify the client for direct losses."]
    if kind == "distinct":
        pool = [f"The supplier shall keep confidential information for project item{x} private."
                for x in range(size)]
    if kind in ("conflict", "compatible"):
        pool = [PAY.format(30), PAY.format(45 if kind == "conflict" else 30)] + [LINE] * (size - 2)
    if kind == "repeated":
        pool = [LINE]
    return ("\n".join(pool[i % len(pool)] for i in range(size)) + "\n").encode()


def instrument(module, name, label):
    original = getattr(module, name)

    @wraps(original)
    def measured(*args, **kwargs):
        if label == "contradictions":
            n = sum(c.clause_type != "Parties & Recitals" and len(c.text.strip()) >= 15
                    for c in args[0])
            counts["possible_pairs"] = n * (n - 1) // 2
        if label == "retrieval":
            counts["misses"] += 1
        start = time.perf_counter()
        try:
            return original(*args, **kwargs)
        finally:
            timings[label] += (time.perf_counter() - start) * 1000
    setattr(module, name, measured)


def setup():
    global psutil, pipeline, parser, serialize_report, detector
    if Path(".env").exists():
        raise SystemExit("Use an isolated backend copy without .env")
    for key in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "DOCKET_ALLOW_CLOUD"):
        os.environ.pop(key, None)
    os.environ.update(DOCKET_EMBEDDING_BACKEND="off", HF_HUB_OFFLINE="1")
    sys.path.insert(0, str(Path.cwd()))
    import app.pipeline as pipeline
    import app.ingestion.parser as parser
    import app.graph.contradiction_detector as detector
    from app.api.report_serializer import serialize_report

    if os.getenv("SPRINT_PSUTIL_DIR"):
        sys.path.append(os.environ["SPRINT_PSUTIL_DIR"])
    psutil = importlib.import_module("psutil")

    def deny(event, args):
        if event == "socket.connect":
            counts["external_attempts"] += 1
            raise PermissionError("Offline benchmark")
    sys.addaudithook(deny)
    for name, label in {
        "segment_into_clauses": "segmentation", "extract_all_semantics": "semantics",
        "load_static_subgraph": "graph_load", "merge_contract_clauses": "graph_build",
        "retrieve_grounding": "retrieval", "score_clause_risks": "scoring",
        "verify_evidence": "evidence", "apply_role_perspective": "role",
        "detect_cross_clause_contradictions": "contradictions",
        "build_contract_knowledge_graph": "graph_build", "commit_conflict_edges": "graph_build",
        "export_contract_graph_payload": "graph_export", "find_missing_clauses": "checklist",
        "analyze_checklist_coverage": "checklist",
    }.items():
        instrument(pipeline, name, label)
    instrument(pipeline._classifier, "classify", "classification")
    if hasattr(detector, "_candidate_pairs"):
        original = detector._candidate_pairs

        def counted(*args):
            for pair in original(*args):
                counts["comparisons"] += 1
                yield pair
        detector._candidate_pairs = counted


def execute(blob, row):
    start = time.perf_counter()
    parsed = parser.parse_document("fixture.txt", blob)
    timings["parse_including_extraction"] = 1000 * (time.perf_counter() - start)
    result = pipeline.run_pipeline(parsed.raw_text, "india", "nda_service")
    assert result.clauses_reviewed == row["size"], result.clauses_reviewed
    counts["hits"] = sum(c["clauseType"] != "Parties & Recitals" for c in result.clauses) - counts["misses"]
    counts["nodes"] = len(result.contract_graph["nodes"])
    counts["edges"] = len(result.contract_graph["edges"])
    counts["conflicts"] = len(result.conflicts)
    if row["kind"] == "conflict":
        assert result.conflicts
    if row["kind"] == "compatible":
        assert not result.conflicts
    start = time.perf_counter()
    report = serialize_report(result, "india", "nda_service")
    json.dumps(report, ensure_ascii=False, separators=(",", ":"))
    timings["report_json"] = 1000 * (time.perf_counter() - start)
    return result.conflicts


def measure(size, kind, state, mode):
    gc.collect()
    row = dict(size=size, kind=kind, state=state, mode=mode)
    blob = fixture(size, kind)
    process = psutil.Process()
    stop = threading.Event()
    rss = [process.memory_info().rss]

    def watch():
        while not stop.wait(.05):
            rss[0] = max(rss[0], process.memory_info().rss)

    monitor = threading.Thread(target=watch)
    monitor.start()
    counts.clear()
    timings.clear()
    counts.update(external_attempts=0, comparisons=0, misses=0)
    profiler = cProfile.Profile()
    if mode == "alloc":
        tracemalloc.start()
    limit = threading.Timer(60, _thread.interrupt_main)
    limit.start()
    cpu = time.process_time()
    start = time.perf_counter()
    try:
        if mode == "profile":
            profiler.enable()
        conflicts = execute(blob, row)
        row["status"] = "ok"
    except KeyboardInterrupt:
        if time.perf_counter() - start < 59:
            raise
        row["status"] = "timeout"
    finally:
        profiler.disable()
        limit.cancel()
        elapsed = time.perf_counter() - start
        row.update(seconds=round(elapsed, 5), cpu_pct=round((time.process_time()-cpu)*100/elapsed, 2))
        stop.set()
        monitor.join()
    if mode == "alloc":
        row["python_peak_bytes"] = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
    if mode == "profile":
        stats = pstats.Stats(profiler)
        row["functions"] = [
            [Path(k[0]).name, k[1], k[2], v[1], round(v[2], 5), round(v[3], 5)]
            for k, v in sorted(stats.stats.items(), key=lambda item: -item[1][3])[:40]
        ]
    if row["status"] == "ok":
        row["conflict_sha256"] = hashlib.sha256(json.dumps(conflicts, sort_keys=True).encode()).hexdigest()
        if not hasattr(detector, "_candidate_pairs"):
            counts["comparisons"] = counts["possible_pairs"]
    else:
        counts.pop("comparisons", None)
    row.update(counts=counts.copy(), ms={k:round(v, 3) for k,v in timings.items()},
               peak_rss=max(rss[0], process.memory_info().rss),
               free_ram=psutil.virtual_memory().available, free_disk=shutil.disk_usage(OUTPUT.parent).free)
    return row


def clear_caches():
    from app.graph import build_dynamic_graph
    from app.retrieval import faiss_index as fi
    for cache in (build_dynamic_graph._STATIC_GRAPH_CACHE, fi._INDEX_CACHE, fi._BM25_CACHE):
        cache.clear()
    from app.api import report_serializer
    from app.scoring import evidence_verifier
    for fn in (report_serializer._format_citation_excerpt,
               getattr(evidence_verifier, "_statutory_windows", None)):
        if hasattr(fn, "cache_clear"):
            fn.cache_clear()


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    OUTPUT = args.output
    timings, counts = Counter(), Counter()
    setup()
    rows = json.loads(OUTPUT.read_text()) if OUTPUT.exists() else []
    # A resumed cold-only case must be measured again to establish warm state.
    if rows and rows[-1]["state"] == "cold" and rows[-1]["mode"] == "timed":
        rows.pop()
    cases = [(400, "repeated", "profile"), (50, "repeated", "profile"), (50, "distinct", "profile"), (50, "repeated", "alloc")]
    cases += [(n, k, "timed") for n in SIZES for k in KINDS]
    for size, kind, mode in cases:
        clear_caches()
        for state in (["cold", "warm"] if mode == "timed" else ["cold"]):
            if any((r["size"], r["kind"], r["mode"], r["state"]) == (size, kind, mode, state)
                   for r in rows):
                continue
            row = measure(size, kind, state, mode)
            rows.append(row)
            tmp = OUTPUT.with_suffix(".tmp")
            tmp.write_text(json.dumps(rows, indent=2))
            for retry in range(10):
                try:
                    tmp.replace(OUTPUT)
                    break
                except OSError:
                    if retry == 9:
                        raise
                    time.sleep(.15)
            print(size, kind, mode, state, row["status"], row["seconds"], flush=True)
