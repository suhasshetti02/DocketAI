"""Phase 6 Task 2: Smoke and integrity tests for eval & ablation harnesses."""
import json
from pathlib import Path

from eval.ablation_vector_vs_hybrid import DEFAULT_DATASET as RETRIEVAL_DS, run_ablation
from eval.run_eval import DEFAULT_DATASET as BENCH_DS, load_test_set, run_evaluation


def test_eval_harness_runs_with_zero_leakage():
    dev_set = load_test_set(BENCH_DS, split="dev")
    assert len(dev_set) == 10
    result = run_evaluation(dev_set, split="dev")
    assert result.total_contracts == 10
    assert result.jurisdiction_leakage_rate == 0.0
    for val in (
        result.precision,
        result.recall,
        result.f1,
        result.laziness_score,
        result.clean_false_positive_rate,
        result.conflict_precision,
        result.conflict_recall,
        result.conflict_f1,
    ):
        assert 0.0 <= val <= 1.0


def test_ablation_harness_runs_with_zero_leakage():
    queries = json.loads(Path(RETRIEVAL_DS).read_text(encoding="utf-8"))
    assert len(queries) == 28
    summary = run_ablation(queries)
    by_mode = {m["mode"]: m for m in summary["modes"]}
    assert set(by_mode) == {"bm25_only", "graph_only", "vector_only", "hybrid_rrf"}
    for mode in ("bm25_only", "graph_only", "hybrid_rrf"):
        entry = by_mode[mode]
        assert entry["status"] == "completed"
        assert entry["jurisdiction_leakage_rate"] == 0.0
        assert 0.0 <= entry["recall_at_1"] <= entry["recall_at_3"] <= entry["recall_at_5"] <= 1.0
        assert 0.0 <= entry["mrr"] <= 1.0
    # vector_only either runs legitimately or reports skipped_offline_no_embeddings
    assert by_mode["vector_only"]["status"] in {"completed", "skipped_offline_no_embeddings"}
