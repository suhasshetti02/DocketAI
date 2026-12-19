"""
Evaluation harness (Phase 6): computes risk-detection precision/recall/F1,
laziness score, clean false-positive rate, cross-clause conflict P/R/F1,
jurisdiction/sub-jurisdiction leakage rate, and P50/P95 latency.
"""
from __future__ import annotations

import argparse
import json
import math
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from app.pipeline import run_pipeline

DEFAULT_DATASET = Path(__file__).resolve().parent / "datasets" / "benchmark_contracts.json"
DEFAULT_OUT_DIR = Path(__file__).resolve().parent / "results"


@dataclass
class EvalResult:
    total_contracts: int
    precision: float
    recall: float
    f1: float
    laziness_score: float
    clean_false_positive_rate: float
    conflict_precision: float
    conflict_recall: float
    conflict_f1: float
    jurisdiction_leakage_rate: float
    p50_latency_ms: float
    p95_latency_ms: float
    split: str = "all"
    per_contract: list[dict] = field(default_factory=list)


def _safe_div(num: float, den: float) -> float:
    return round(num / den, 4) if den > 0 else 0.0


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(0, min(len(ordered) - 1, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return round(ordered[rank], 2)


def load_test_set(path: str | Path = DEFAULT_DATASET, split: str | None = None) -> list[dict]:
    """Load labeled benchmark contracts, optionally filtered by split ('dev' or 'test')."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError("Benchmark dataset must be a JSON array of contract entries.")
    if split and split != "all":
        data = [item for item in data if item.get("split") == split]
    return data


def _extract_cited_node_ids(flags: list[dict]) -> list[str]:
    node_ids: list[str] = []
    for flag in flags:
        cit = flag.get("citation") or {}
        if cit.get("node_id"):
            node_ids.append(str(cit["node_id"]))
        for hit in flag.get("grounding_hits") or []:
            if hit.get("node_id"):
                node_ids.append(str(hit["node_id"]))
    return sorted(set(node_ids))


def run_evaluation(test_set: list[dict], *, split: str = "all") -> EvalResult:
    """Execute the full pipeline across test_set and return aggregate + per-contract metrics."""
    tp = fp = fn = 0
    known_risky_total = known_risky_missed = 0
    clean_total = clean_fp = 0
    c_tp = c_fp = c_fn = 0
    leaked_contracts = 0
    latencies_ms: list[float] = []
    per_contract: list[dict] = []

    for item in test_set:
        jur = item["jurisdiction"]
        dom = item["domain"]
        t0 = time.perf_counter()
        result = run_pipeline(item["text"], jur, dom)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        latencies_ms.append(elapsed_ms)

        high_flags = [f for f in result.flags if f.get("severity") == "high"]
        pred_positive = len(high_flags) > 0
        actual_positive = bool(item.get("has_known_risk", False))

        if pred_positive and actual_positive:
            tp += 1
        elif pred_positive and not actual_positive:
            fp += 1
        elif not pred_positive and actual_positive:
            fn += 1

        if actual_positive:
            known_risky_total += 1
            if not pred_positive:
                known_risky_missed += 1

        if item.get("expected_high_max") == 0:
            clean_total += 1
            if len(high_flags) > 0:
                clean_fp += 1

        expected_conflicts = set(item.get("expected_conflicts") or [])
        predicted_conflicts = {str(c.get("conflict_type")) for c in result.conflicts}
        c_tp += len(expected_conflicts & predicted_conflicts)
        c_fp += len(predicted_conflicts - expected_conflicts)
        c_fn += len(expected_conflicts - predicted_conflicts)

        forbidden_prefixes = tuple(item.get("forbidden_prefixes") or [])
        cited_ids = _extract_cited_node_ids(result.flags)
        leaked_ids = [
            nid for nid in cited_ids
            if any(nid.startswith(prefix) for prefix in forbidden_prefixes)
        ]
        if leaked_ids:
            leaked_contracts += 1

        expected_warnings = set(item.get("expected_warning_codes") or [])
        actual_warnings = {str(w.get("code")) for w in result.warnings}
        missing_warnings = sorted(expected_warnings - actual_warnings)

        issues: list[str] = []
        if actual_positive and not pred_positive:
            issues.append("MISSED_HIGH_RISK")
        if not actual_positive and pred_positive:
            issues.append("FALSE_POSITIVE_HIGH")
        if expected_conflicts - predicted_conflicts:
            issues.append(f"MISSED_CONFLICT:{','.join(sorted(expected_conflicts - predicted_conflicts))}")
        if predicted_conflicts - expected_conflicts:
            issues.append(f"EXTRA_CONFLICT:{','.join(sorted(predicted_conflicts - expected_conflicts))}")
        if leaked_ids:
            issues.append(f"LEAKED:{','.join(leaked_ids)}")
        if missing_warnings:
            issues.append(f"MISSING_WARNING:{','.join(missing_warnings)}")

        per_contract.append(
            {
                "id": item["id"],
                "split": item.get("split", "all"),
                "category": item.get("category", "general"),
                "jurisdiction": jur,
                "domain": dom,
                "has_known_risk": actual_positive,
                "high_flags": len(high_flags),
                "expected_conflicts": sorted(expected_conflicts),
                "predicted_conflicts": sorted(predicted_conflicts),
                "actual_warnings": sorted(actual_warnings),
                "leaked_ids": leaked_ids,
                "latency_ms": round(elapsed_ms, 2),
                "status": "PASS" if not issues else "WARN",
                "issues": issues,
            }
        )

    precision = _safe_div(tp, tp + fp)
    recall = _safe_div(tp, tp + fn)
    f1 = _safe_div(2 * precision * recall, precision + recall)
    conflict_p = _safe_div(c_tp, c_tp + c_fp)
    conflict_r = _safe_div(c_tp, c_tp + c_fn)
    conflict_f1 = _safe_div(2 * conflict_p * conflict_r, conflict_p + conflict_r)

    return EvalResult(
        total_contracts=len(test_set),
        precision=precision,
        recall=recall,
        f1=f1,
        laziness_score=_safe_div(known_risky_missed, known_risky_total),
        clean_false_positive_rate=_safe_div(clean_fp, clean_total),
        conflict_precision=conflict_p,
        conflict_recall=conflict_r,
        conflict_f1=conflict_f1,
        jurisdiction_leakage_rate=_safe_div(leaked_contracts, len(test_set)),
        p50_latency_ms=_percentile(latencies_ms, 50),
        p95_latency_ms=_percentile(latencies_ms, 95),
        split=split,
        per_contract=per_contract,
    )


def format_markdown(res: EvalResult) -> str:
    lines = [
        f"# DocketAI Benchmark Evaluation (`split={res.split}`)",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Total contracts | {res.total_contracts} |",
        f"| Risk Precision | {res.precision:.4f} |",
        f"| Risk Recall | {res.recall:.4f} |",
        f"| Risk F1 | {res.f1:.4f} |",
        f"| Laziness Score (lower is better) | {res.laziness_score:.4f} |",
        f"| Clean False-Positive Rate (lower is better) | {res.clean_false_positive_rate:.4f} |",
        f"| Conflict Precision | {res.conflict_precision:.4f} |",
        f"| Conflict Recall | {res.conflict_recall:.4f} |",
        f"| Conflict F1 | {res.conflict_f1:.4f} |",
        f"| Jurisdiction / Sub-Jurisdiction Leakage Rate | {res.jurisdiction_leakage_rate:.4f} |",
        f"| Latency P50 (ms) | {res.p50_latency_ms:.2f} |",
        f"| Latency P95 (ms) | {res.p95_latency_ms:.2f} |",
        "",
        "## Per-Contract Diagnostics",
        "",
        "| ID | Category | Scope | High Flags | Status | Issues | Latency (ms) |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in res.per_contract:
        issue_str = "; ".join(row["issues"]) if row["issues"] else "—"
        lines.append(
            f"| `{row['id']}` | {row['category']} | {row['jurisdiction']}/{row['domain']} "
            f"| {row['high_flags']} | {row['status']} | {issue_str} | {row['latency_ms']:.1f} |"
        )
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Run DocketAI contract risk benchmark evaluation.")
    parser.add_argument("--test-set-path", default=str(DEFAULT_DATASET))
    parser.add_argument("--split", choices=["all", "dev", "test"], default="all")
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    args = parser.parse_args()

    test_set = load_test_set(args.test_set_path, split=args.split)
    result = run_evaluation(test_set, split=args.split)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "eval_summary.json").write_text(
        json.dumps(asdict(result), indent=2), encoding="utf-8"
    )
    md = format_markdown(result)
    (out_dir / "eval_summary.md").write_text(md, encoding="utf-8")
    print(md)


if __name__ == "__main__":
    main()
