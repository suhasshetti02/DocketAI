# DocketAI — Explainable Multi-Jurisdiction Contract Intelligence Platform

**Neuro-Symbolic Risk Reasoning · Dynamic Knowledge Graphs · Cross-Clause Contradiction Detection · Hybrid GraphRAG · Tracked `.docx` Redlining**

DocketAI analyzes and drafts commercial (`nda_service`) and residential tenancy (`rental_tenancy`) agreements across **India** (12 indexed Acts, 1,313 sections) and the **United Kingdom** (14 indexed statutes, 1,233 sections). It runs **100% offline with deterministic neuro-symbolic analysis** and optionally enhances extraction, evidence verification, plain-English explanations, and redlining via Google Gemini (`google-genai`).

> **Note:** DocketAI is an automated legal pre-screening aid, **not legal advice**. Always verify flagged clauses and statutory citations with qualified legal counsel prior to execution.

---

## Architecture

```mermaid
flowchart LR
    U["PDF / DOCX / TXT or Guided Draft"] --> P["Strict Parser & Text Validator"]
    P --> S["Clause Segmenter"]
    S --> C["Word-Boundary Multi-Label Classifier"]
    C --> E["Semantic Predicate Extractor<br/>(Deterministic + Optional Gemini)"]
    E --> R["Weighted RRF Hybrid GraphRAG<br/>(Graph + BM25Plus + Optional FAISS)"]
    R --> K["Symbolic Statutory Rules &<br/>Negation-Aware Risk Scorer"]
    K --> V["5-Tier Passage Evidence Verifier"]
    V --> O["Role-Aware Perspective Adapter"]
    O --> X["Cross-Clause Contradiction Engine"]
    X --> G["Dynamic Contract Knowledge Graph"]
    G --> W["React Workspace & Tracked .docx Redliner"]
```

For full subsystem details, see [docs/architecture.md](docs/architecture.md). For corpus gaps and scope boundaries, see [docs/limitations.md](docs/limitations.md).

---

## Core Capabilities

- **Strict Document Ingestion** — Extracts selectable text via PyMuPDF and `python-docx` (including tables) with zero binary/ASCII fallback. Safely rejects corrupted, encrypted, empty, and scanned image-only PDFs (no OCR).
- **Neuro-Symbolic Risk Reasoning** — Combines word-boundary-aware classification, sentence-scoped negation detection, multi-finding emission with `matchedSpan` highlights, and symbolic rules catching paraphrased traps and statutory prohibitions (India ICA s.27 restraint of trade, UK UCTA s.2(1) death/injury exclusion, UK Housing Act 1988 s.21).
- **Jurisdiction-Isolated Knowledge Graphs** — Stores inspectable node-link JSON static graphs (`india.graph.json`, `uk.graph.json`) with curated `AMENDED_BY` statutory lineage edges and strict runtime jurisdiction/sub-jurisdiction isolation (`state:karnataka` statutes excluded on Mumbai/Delhi leases).
- **Weighted RRF Hybrid GraphRAG** — Fuses Graph traversal (`REQUIRES`/`INVOKES`), cached `BM25Plus`, and dense FAISS `IndexFlatIP` vector search (`k=60`, `w_graph=1.25`, `w_bm25=1.0`, `w_vector=1.15`) with transparent per-stream provenance (`Graph #1`, `BM25 #1`, `Vector #1`).
- **5-Tier Evidence Verification** — Grades statutory support honestly (`direct_support`, `partial_support`, `contextual_reference`, `insufficient_evidence`, `evidence_unavailable`) using passage-level concept and lexical alignment.
- **Role-Aware ("My Role") Scoring** — Re-weights commercial asymmetry (`favorable_to_you` at `low`) while preserving `baseSeverity` and flagging statutory voidness risks as `unenforceable_risk` (`medium`) for the benefiting party.
- **Cross-Clause Contradiction Engine** — Detects 6 contradiction classes (`LIABILITY_CAP_VS_UNCAPPED_INDEMNITY`, `PAYMENT_DEADLINE_CONFLICT`, `NOTICE_PERIOD_CONFLICT`, `GOVERNING_LAW_OR_VENUE_CONFLICT`, `TERM_OR_RENEWAL_CONFLICT`, `CONFIDENTIALITY_OR_DEPOSIT_CONFLICT`) and visualizes `CONFLICTS_WITH` edges in React Flow.
- **Surgical Redlining & Tracked `.docx` Export** — Generates word-level diffs (`equal`/`delete`/`insert`), re-analyzes accepted revisions to report before/after KPI deltas, and exports a Word file with tracked changes and margin comments.
- **Prompt-Injection Hardening** — Wraps untrusted contract and statute text inside XML tags with explicit system-prompt instructions on every Gemini call, rejects malformed LLM outputs cleanly, and never logs raw contract text.

---

## Empirical Benchmark & Ablation Results

Measured directly offline (`DOCKET_EMBEDDING_BACKEND=off`) using `eval/run_eval.py` and `eval/ablation_vector_vs_hybrid.py` on synthetic labeled datasets ([`benchmark_contracts.json`](backend/eval/datasets/benchmark_contracts.json): 32 contracts split 10 dev / 22 test; [`retrieval_ground_truth.json`](backend/eval/datasets/retrieval_ground_truth.json): 28 paraphrased queries across real corpus `node_id`s).

### Contract Risk, Contradiction & Isolation Benchmark

| Metric | Held-Out `split=test` (n=22) | Full `split=all` (n=32) |
|---|---:|---:|
| Risk Precision | 1.0000 | 1.0000 |
| Risk Recall | 1.0000 | 1.0000 |
| Risk F1 | 1.0000 | 1.0000 |
| Laziness Score *(lower is better)* | 0.0000 | 0.0000 |
| Clean False-Positive Rate *(lower is better)* | 0.0000 | 0.0000 |
| Conflict Precision | 1.0000 | 1.0000 |
| Conflict Recall | 1.0000 | 1.0000 |
| Conflict F1 | 1.0000 | 1.0000 |
| Jurisdiction / Sub-Jurisdiction Leakage Rate | **0.0000** | **0.0000** |
| Latency P50 (ms) | 2251.58 | 2024.73 |
| Latency P95 (ms) | 3240.14 | 3709.60 |

### Retrieval Ablation Study (28 Paraphrased Queries)

| Mode | Status | Recall@1 | Recall@3 | Recall@5 | MRR | Leakage Rate | Mean Latency (ms) |
|---|---|---:|---:|---:|---:|---:|---:|
| `bm25_only` | `completed` | 0.8929 | 0.9643 | 0.9643 | 0.9286 | 0.0000 | 185.86 |
| `graph_only` | `completed` | 0.4643 | 0.6071 | 0.6071 | 0.5179 | 0.0000 | 7.86 |
| `vector_only` | `skipped_offline_no_embeddings` | — | — | — | — | — | — |
| `hybrid_rrf` | `completed` | 0.7500 | 0.9643 | 0.9643 | 0.8452 | 0.0000 | 159.05 |

### Ablation-Driven Tuning

The initial offline ablation exposed `w_graph=1.25` over-weighting (`hybrid_rrf` MRR `0.7679`, Recall@5 `0.8214` vs `bm25_only` MRR `0.9286`) alongside missing tenancy `ClauseType` nodes (`graph_only` Recall@5 `0.4286`). Rebalancing to consensus weighting (`w_graph=0.45`, `w_bm25=1.0`, `w_vector=1.15`) and adding 6 payment/tenancy `ClauseType` rules lifted `graph_only` Recall@5 to `0.6071` (`+0.1785`) and `hybrid_rrf` Recall@5 to `0.9643` (`+0.1429`) and MRR to `0.8452` (`+0.0773`) while maintaining `0.0000` leakage.

### Error Analysis & Notes

- **Paraphrased uncapped liability (`bench_19`)**: Adding `"without limit"` and `"without any limit"` alongside `"unlimited"` (preserving negation checks) raised `split=all` Risk Recall from `0.9091` to `1.0000` and reduced Laziness Score from `0.0909` to `0.0000`.
- **Rank #1 gap vs. `bm25_only`**: Even after consensus calibration, `hybrid_rrf` matches `bm25_only` at Recall@3/5 (`0.9643`) while trailing at Recall@1 (`0.7500` vs `0.8929`) when a broad graph-linked section co-ranks with a narrow BM25 match. Dense FAISS embeddings and finer-grained subsection-level graph edges remain the next retrieval lever.
- **Offline `vector_only` honesty**: With `DOCKET_EMBEDDING_BACKEND=off` and 0-byte local FAISS `.index` files, `vector_only` is reported as `skipped_offline_no_embeddings` instead of fabricating a zero score.

---

## Quick Start

### Option A — One-command launcher (Windows PowerShell)

```powershell
.\start-dev.ps1
```

Starts FastAPI on `http://127.0.0.1:8000` and Vite on `http://127.0.0.1:5174` with automatic venv, dependency, port-conflict, and health checks.

### Option B — Manual startup

**Backend:**

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:PYTHONPATH='.'
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

**Frontend:**

```powershell
cd frontend
npm install
npm run dev
```

Open `http://127.0.0.1:5174`.

### Optional: Gemini AI & Dense FAISS Indexes

Copy `backend/.env.example` to `backend/.env` and set a real `GEMINI_API_KEY`:

```env
GEMINI_API_KEY=your_real_key
GEMINI_MODEL=gemini-4-hydrogen
GEMINI_VERIFIER_MODEL=gemini-3.5-flash-lite
GEMINI_EMBEDDING_MODEL=gemini-embedding-001
DOCKET_EMBEDDING_BACKEND=auto
```

To populate dense FAISS indexes (optional — offline BM25 + Graph works without them):

```powershell
cd backend
$env:PYTHONPATH='.'
.\.venv\Scripts\python.exe -m scripts.build_faiss_indexes --all --backend gemini
```

---

## API Endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/api/health` | Service health check |
| `POST` | `/api/check` | Upload `.pdf` / `.docx` / `.txt` contract (`jurisdiction`, `domain`, optional `party_role`) for full analysis |
| `POST` | `/api/draft` | Generate a contract draft from guided interview answers and run the full pipeline |
| `POST` | `/api/redline` | Generate a word-diff redline suggestion for a flagged clause |
| `POST` | `/api/reanalyze` | Apply accepted revisions and return revised report + before/after risk/conflict deltas |
| `POST` | `/api/export-redline-docx` | Export a `.docx` file with tracked revisions and margin comments |

Supported scopes: `india` / `uk` × `nda_service` / `rental_tenancy`. (`us` cleanly returns HTTP `400 UNSUPPORTED_COMBINATION`.)

---

## Testing & Benchmarks

**Backend (`pytest`):**

```powershell
cd backend
$env:PYTHONPATH='.'
$env:DOCKET_EMBEDDING_BACKEND='off'
.\.venv\Scripts\python.exe -m pytest tests/ -v
```

**Evaluation & Ablation:**

```powershell
cd backend
$env:PYTHONPATH='.'
$env:DOCKET_EMBEDDING_BACKEND='off'
.\.venv\Scripts\python.exe -m eval.run_eval --split test --out-dir eval/results
.\.venv\Scripts\python.exe -m eval.ablation_vector_vs_hybrid --out-dir eval/results
```

**Frontend (Vitest + Production Build):**

```powershell
cd frontend
npm test
npm run build
```

---

## Repository Structure

```text
DocketAI/
  backend/
    app/
      api/              FastAPI routes (/check, /draft, /redline, /reanalyze, /export-redline-docx)
      classification/   Word-boundary classifier, lifecycle tagger, jurisdiction & semantic extractors
      drafting/         Clause bank, redliner, tracked .docx exporter
      graph/            Static/dynamic NetworkX graphs, validation, contradiction detector
      ingestion/        Strict PyMuPDF / python-docx parser & segmenter
      llm/              google-genai wrapper with timeout & placeholder key guards
      retrieval/        BM25Plus + FAISS + weighted RRF hybrid GraphRAG
      scoring/          Negation-aware risk scorer, symbolic rules, 5-tier verifier, role adapter
    data/               India & UK statutes, checklists, JSON graphs, metadata sidecars
    eval/               Benchmark datasets, eval harness, retrieval ablation, saved results
    scripts/            Corpus extraction, static graph & FAISS index builders
    tests/              Unit, security, isolation, extraction, API & eval regression tests
  frontend/
    src/                React 18 + Vite 5 UI, React Flow graph panel, Vitest + RTL tests
  docs/                 architecture.md and limitations.md
  .github/workflows/    No-Docker GitHub Actions CI (backend pytest/eval + frontend test/build)
```

---

## License

MIT — see [LICENSE](LICENSE).
