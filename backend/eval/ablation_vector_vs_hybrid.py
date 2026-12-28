"""
Retrieval ablation study (Phase 6): compares bm25_only, graph_only,
vector_only (honestly skipped when local FAISS index is empty/offline),
and hybrid_rrf on retrieval_ground_truth.json.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from app.graph.build_dynamic_graph import load_static_subgraph
from app.retrieval import faiss_index
from app.retrieval.hybrid_retriever import (
    retrieve_bm25_only,
    retrieve_graph_only,
    retrieve_grounding,
    retrieve_vector_only,
)

DEFAULT_DATASET = Path(__file__).resolve().parent / "datasets" / "retrieval_ground_truth.json"
DEFAULT_OUT_DIR = Path(__file__).resolve().parent / "results"


def _has_populated_faiss_indexes(jurisdictions: set[str]) -> bool:
    for jur in jurisdictions:
        index_obj, _ = faiss_index.load_index_for_jurisdiction(jur)
        if index_obj is None or getattr(index_obj, "ntotal", 0) == 0:
            return False
    return bool(jurisdictions)


def _eval_mode(mode: str, queries: list[dict], graphs: dict) -> dict:
    if mode == "vector_only":
        jurs = {q["jurisdiction"] for q in queries}
        if not _has_populated_faiss_indexes(jurs) or faiss_index._embed_texts(["probe"]) is None:
            return {
                "mode": mode,
                "status": "skipped_offline_no_embeddings",
                "queries": len(queries),
                "recall_at_1": None,
                "recall_at_3": None,
                "recall_at_5": None,
                "mrr": None,
                "jurisdiction_leakage_rate": None,
                "mean_latency_ms": None,
            }

    r1 = r3 = r5 = 0
    rr_sum = macro = 0.0
    leaks = 0
    latencies: list[float] = []
    per_query: list[dict] = []

    for q in queries:
        jur = q["jurisdiction"]
        text = q["query"]
        ctype = q["clause_type"]
        sub = q.get("sub_jurisdiction")
        relevant = set(q.get("relevant_node_ids") or [])

        t0 = time.perf_counter()
        if mode == "bm25_only":
            hits = retrieve_bm25_only(jur, text, top_k=5, sub_jurisdiction=sub)
        elif mode == "graph_only":
            hits = retrieve_graph_only(graphs[jur], jur, text, ctype, top_k=5, sub_jurisdiction=sub)
        elif mode == "vector_only":
            hits = retrieve_vector_only(jur, text, top_k=5, sub_jurisdiction=sub)
        else:
            hits = retrieve_grounding(graphs[jur], jur, text, ctype, top_k=5, sub_jurisdiction=sub)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        latencies.append(elapsed_ms)

        ids = [str(h.get("node_id") or "") for h in hits]
        if any(nid and ":" in nid and not nid.startswith(f"{jur}:") for nid in ids):
            leaks += 1

        macro += len(relevant.intersection(ids[:3])) / max(1, len(relevant))
        rank_hit: int | None = None
        for idx, nid in enumerate(ids, start=1):
            if nid in relevant:
                rank_hit = idx
                break

        if rank_hit is not None:
            if rank_hit <= 1:
                r1 += 1
            if rank_hit <= 3:
                r3 += 1
            if rank_hit <= 5:
                r5 += 1
            rr_sum += 1.0 / rank_hit

        per_query.append(
            {
                "id": q["id"],
                "jurisdiction": jur,
                "expected": sorted(relevant),
                "top_5": ids,
                "first_hit_rank": rank_hit,
            }
        )

    n = max(len(queries), 1)
    return {
        "mode": mode,
        "status": "completed",
        "queries": len(queries),
        "hit_at_1": round(r1 / n, 4),
        "hit_at_3": round(r3 / n, 4),
        "macro_recall_at_3": round(macro / n, 4),
        "recall_at_1": round(r1 / n, 4),  # historical hit-rate aliases
        "recall_at_3": round(r3 / n, 4),
        "recall_at_5": round(r5 / n, 4),
        "mrr": round(rr_sum / n, 4),
        "jurisdiction_leakage_rate": round(leaks / n, 4),
        "mean_latency_ms": round(sum(latencies) / n, 2),
        "per_query": per_query,
    }


def run_ablation(test_set: list[dict]) -> dict:
    """Run all retrieval modes against test_set and return structured comparison metrics."""
    graphs = {jur: load_static_subgraph(jur) for jur in sorted({q["jurisdiction"] for q in test_set})}
    modes = ["bm25_only", "graph_only", "vector_only", "hybrid_rrf"]
    results = [_eval_mode(m, test_set, graphs) for m in modes]
    return {
        "total_queries": len(test_set),
        "modes": results,
    }


def format_markdown(summary: dict) -> str:
    lines = [
        f"# DocketAI Retrieval Ablation Study ({summary['total_queries']} Queries)",
        "",
        "| Mode | Status | Recall@1 | Recall@3 | Recall@5 | MRR | Leakage Rate | Mean Latency (ms) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for m in summary["modes"]:
        if m["status"] != "completed":
            lines.append(f"| `{m['mode']}` | `{m['status']}` | — | — | — | — | — | — |")
        else:
            lines.append(
                f"| `{m['mode']}` | `{m['status']}` | {m['recall_at_1']:.4f} | {m['recall_at_3']:.4f} "
                f"| {m['recall_at_5']:.4f} | {m['mrr']:.4f} | {m['jurisdiction_leakage_rate']:.4f} "
                f"| {m['mean_latency_ms']:.2f} |"
            )
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Run retrieval ablation study (BM25 vs Graph vs Vector vs Hybrid RRF).")
    parser.add_argument("--dataset-path", default=str(DEFAULT_DATASET))
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    args = parser.parse_args()

    queries = json.loads(Path(args.dataset_path).read_text(encoding="utf-8"))
    summary = run_ablation(queries)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "ablation_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    md = format_markdown(summary)
    (out_dir / "ablation_summary.md").write_text(md, encoding="utf-8")
    print(md)


if __name__ == "__main__":
    main()
