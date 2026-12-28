# DocketAI

**Local contract review, drafting and evidence tracing for India and the UK.**

Reviewers need to see which terms create exposure, where the supporting language appears and what a proposed edit changes. DocketAI brings those steps into one document workspace. It screens NDA/service agreements and rental/tenancy contracts in both supported jurisdictions.

## Review workflow

1. Upload a selectable PDF, DOCX or TXT file, or assemble a starter contract through the guided interview.
2. Choose the governing jurisdiction, agreement type and party perspective. Compare inherent risk with party-specific exposure and inspect missing protections.
3. Follow a finding to the source clause, explore obligations and deadlines, or ask a follow-up in **Ask Docket**.
4. Review proposed wording alongside the original. Approve material changes explicitly, compare findings after reanalysis and export tracked Word revisions.

## Architecture

```mermaid
flowchart TD
    UI[React and Vite workspace] --> API[FastAPI on loopback]
    API --> Ingest[PyMuPDF / python-docx / text]
    API --> Draft[Guided clause bank]
    Ingest --> Core[Segmentation, classification and semantic rules]
    Draft --> Core
    MCP[Optional Python MCP server over stdio] --> Core
    Core --> Graph[NetworkX contract graph]
    Corpus[Regional JSON statutes and graph] --> Retrieval[BM25Plus and graph retrieval]
    Graph --> Retrieval
    Graph --> Conflicts[Conflict and exception checks]
    Retrieval --> Review[Evidence checks and party-aware scoring]
    Conflicts --> Review
    Review --> Report[Version-bound report]
    Report --> Ask[Ask Docket]
    Report --> Edit[Proposals and comparison]
    Edit -->|Approved edits for reanalysis| Core
    Edit --> Word[Tracked DOCX]
    MCP --> Retrieval
    MCP --> Ask
    MCP --> Edit
    API -. Authorized requests only .-> Gemini[Optional Gemini assistance]
```

React Flow and Dagre render bounded graph views. The Python backend uses Pydantic, NetworkX and rank-bm25. The local workflow needs no database or model download.

- **Contract graph** — Clauses connect to parties, obligations, conditions, exceptions and lifecycle stages. Bounded traversal follows references and records relationship provenance.
- **Hybrid retrieval** — Weighted reciprocal rank fusion combines scoped BM25Plus and graph candidates. FAISS requires a populated compatible index and embedding model. The supplied empty indexes are inactive.
- **Evidence** — The verifier checks supporting quotations against source records. Candidate relevance, evidence strength and contractual severity are separate signals. A matching passage alone cannot establish applicability.
- **Contradictions** — Rules compare duties, amounts, notice periods and exceptions in context. Paired excerpts help reviewers investigate possible conflicts.
- **Ask Docket** — Local routing uses the current analysis, verified passages and revision deltas. Browser sessions share a bounded server cache of 12 analyses and 16 MiB with a 30-minute idle expiry. Gemini can select from short excerpts with consent.
- **Redlining** — Deterministic proposals work offline. Optional Gemini rewrites undergo protected-term checks. Validation checks identity, version, offsets and original wording before application.

## Local setup

Use Python 3.12 and Node.js 22. From the repository root in Windows PowerShell, install dependencies once for a fresh checkout.

```powershell
py -3.12 -m venv backend\.venv
.\backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
npm --prefix frontend ci
```

Start locally with `.\start-dev.ps1`. Alternatively, from `backend` run `.\.venv\Scripts\python.exe -m scripts.dev`. The PowerShell launcher prefers a local `backend/.venv-mcp` environment when present. Open [the review workspace](http://127.0.0.1:5174) after API startup. Ctrl+C stops the foreground API and closes its Vite child.

[Health](http://127.0.0.1:8000/api/health) reports application status. [Readiness](http://127.0.0.1:8000/api/ready) returns HTTP 503 when required regional data, graphs, lexical retrieval or domain resources are unavailable. Local checks are cached for up to a minute. Neither endpoint calls an AI provider.

### Configuration and privacy

Defaults work without environment files. See [backend settings](backend/.env.example) and [frontend settings](frontend/.env.example). Keep secrets in the backend. Vite exposes `VITE_*` values to the browser.

- Both services bind to loopback. `DOCKET_ORIGINS` lists exact browser origins. `VITE_API_BASE_URL` selects the API at build time.
- Cloud requests require `DOCKET_ALLOW_CLOUD=1`, a backend `GEMINI_API_KEY` and per-request confirmation. Set `GEMINI_MODEL` to a model available to your account. Configuration does not establish successful inference. Decline the prompt to remain local.
- Defaults limit uploads to 15 MiB, PDF pages to 500, extracted characters to 2 million, clauses to 3,000, edits to 100 and questions to 600 characters. Keep exports and copied answers private.
- Graph loading accepts JSON only. Restore reviewed JSON from a trusted checkout or rebuild offline with `python -m scripts.build_static_graphs --all` in `backend` after completing the script's human sign-off procedure. Never load untrusted pickle files.

## Optional MCP adapter

The [official Python SDK](https://github.com/modelcontextprotocol/python-sdk) runs over local stdio. The web app runs independently. From `backend` in PowerShell, install the optional group, verify it and start the server.

```powershell
$python = ".\.venv\Scripts\python.exe"
if (Test-Path .\.venv-mcp\Scripts\python.exe) { $python = ".\.venv-mcp\Scripts\python.exe" }
& $python -m pip install -r requirements-mcp.txt
& $python -m pytest -qs tests/test_mcp_stdio.py
& $python -m app.mcp_server
```

The last command waits for messages on stdin. The test launches its own server. Each tool takes a `request` object with `jurisdiction` (`india` or `uk`) and `domain` (`nda_service` or `rental_tenancy`).

| Tool | Additional input and result |
| --- | --- |
| `analyze_contract` | `text` and optional `party_role` return counts and linked findings |
| `search_statutes` | `query` returns candidate excerpts with evidence limitations |
| `extract_obligations` | `text` returns duties, actors, deadlines and conditions |
| `detect_contradictions` | `text` returns potential conflicts with paired references |
| `ask_contract` | `text` and `question` return an extractive answer for that call |
| `compare_contract_versions` | `text` and `revised_text` return before/after counts and changes |
| `suggest_redline` | `text` and one-based `clause` return a proposal and rationale |

Each document is limited to 50,000 characters. Results are bounded and excerpts may be shortened. The adapter has no HTTP listener, file-path input, shell tool, external inference or automatic edits. **An MCP client may send inputs and results to its own model provider.** Check client privacy settings before sharing confidential material.

## Evaluation and limitations

Previously recorded offline results on synthetic fixtures measure specific screening and retrieval tasks.

| Evaluation | Sample | Recorded results |
| --- | --- | --- |
| [Contract screening](backend/eval/results/test/eval_summary.json) | 22 test contracts from a 32-contract dataset | Using any high-risk finding as a positive prediction yielded precision, recall and F1 of 1.00. Conflict-type F1 was 1.00. |
| [Statutory retrieval](backend/eval/results/ablation_summary.json) | 28 labeled queries | Hybrid Recall@3 was 96.43% and MRR was 0.8452. BM25 alone reached 96.43% and 0.9286 respectively. |

Both evaluated paths recorded zero jurisdiction leakage under the benchmark checks. These small datasets cannot establish legal accuracy or generalization. No trained Legal-BERT classifier or OCR pipeline is active. Coverage and statutory currency require qualified review.

Run `python -m pytest tests` in the backend environment and `npm test` plus `npm run build` in the frontend. CI separately checks the stdio protocol with cloud inference disabled.

**Deployment boundary** — Designed for a trusted single-user workstation. Public use requires authentication, authorization, tenant isolation, secure transport, resource isolation, retention controls and independent security and legal review. Local screening is not legal advice.
