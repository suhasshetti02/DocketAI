# DocketAI Retrieval Ablation Study (28 Queries)

| Mode | Status | Recall@1 | Recall@3 | Recall@5 | MRR | Leakage Rate | Mean Latency (ms) |
|---|---|---|---|---|---|---|---|
| `bm25_only` | `completed` | 0.8929 | 0.9643 | 0.9643 | 0.9286 | 0.0000 | 185.86 |
| `graph_only` | `completed` | 0.4643 | 0.6071 | 0.6071 | 0.5179 | 0.0000 | 7.86 |
| `vector_only` | `skipped_offline_no_embeddings` | — | — | — | — | — | — |
| `hybrid_rrf` | `completed` | 0.7500 | 0.9643 | 0.9643 | 0.8452 | 0.0000 | 159.05 |
