# DocketAI Architecture

DocketAI is a multi-jurisdiction contract intelligence platform combining deterministic neuro-symbolic legal reasoning, isolated per-jurisdiction knowledge graphs, weighted hybrid GraphRAG retrieval, cross-clause contradiction analysis, role-aware risk perspective scoring, and tracked `.docx` redlining.

## End-to-End Pipeline

```mermaid
flowchart LR
    A["Contract Upload (PDF / DOCX / TXT) or Guided Draft"] --> B["Strict Parser & Quality Validator"]
    B --> C["Clause Segmenter"]
    C --> D["Multi-Label Clause Classifier"]
    D --> E["Semantic Predicate Extractor (Deterministic + Optional Gemini)"]
    E --> F["Weighted RRF Hybrid GraphRAG (Graph + BM25 + FAISS)"]
    F --> G["Symbolic Statutory Rules & Risk Scorer"]
    G --> H["5-Tier Evidence Verifier"]
    H --> I["Role-Aware Perspective Adapter"]
    I --> J["Cross-Clause Contradiction Engine"]
    J --> K["Dynamic Contract Knowledge Graph (JSON)"]
    K --> L["Report Serializer / Redline & Tracked DOCX Exporter"]
```

## Key Subsystems

1. **Strict Ingestion (`backend/app/ingestion/`)**:
   - Uses PyMuPDF (`fitz`) for selectable-text PDFs and `python-docx` for `.docx` files including tables.
   - Refuses raw binary fallbacks and fails explicitly on corrupted, encrypted, empty, or scanned image-only PDFs (no OCR).
   - Validates extracted text before segmentation to prevent PDF syntax/binary leaks from entering risk analysis.

2. **Neuro-Symbolic Classification & Extraction (`backend/app/classification/`)**:
   - Word-boundary-aware deterministic multi-label clause classifier prioritizing headings over body tokens (avoids substring traps such as `"late"` in `"related"` or `"rent"` in `"current"`).
   - Typed Pydantic v2 `ClauseSemantics` extraction covering obligations, actors, beneficiaries, negation, mutuality, liability caps, notice/payment windows, deposit amounts, perpetuity, and post-termination restraints.
   - Optional concurrent Gemini structured JSON enrichment via `google-genai` bounded by `asyncio.Semaphore(5)` with per-clause deterministic fallback.

3. **Jurisdiction-Isolated Knowledge Graphs (`backend/app/graph/`)**:
   - Static graphs stored as inspectable node-link JSON (`india.graph.json`, `uk.graph.json`) with strict edge/node jurisdiction validation.
   - Curated `AMENDED_BY` edges connect superseded/amended provisions (for example, UK Housing Act 1988 s.21 → Renters' Rights Act 2025 s.1; India IT Act s.43A/s.72A → DPDP Act 2023 s.4).
   - Dynamic per-contract knowledge graphs materialize `Clause`, `Party`, `Obligation`, `ContractParameter`, `LifecycleStage`, `INVOKES`, `DISADVANTAGES`, and `CONFLICTS_WITH` edges.

4. **Weighted RRF Hybrid GraphRAG (`backend/app/retrieval/`)**:
   - Combines Graph traversal (`REQUIRES`/`INVOKES`), cached `BM25Plus`, and dense FAISS `IndexFlatIP` vector search (when embeddings are enabled and built) using weighted Reciprocal Rank Fusion (`k=60`, `w_graph=1.25`, `w_bm25=1.0`, `w_vector=1.15`).
   - Enforces jurisdiction isolation, sub-jurisdiction state scoping (`state:karnataka` statutes excluded for Mumbai/Delhi contracts), Act applicability, and boilerplate filtering.

5. **Verification, Role Adaptation & Contradictions (`backend/app/scoring/`, `backend/app/graph/contradiction_detector.py`)**:
   - Sentence-scoped negation-aware risk scoring evaluates all matched clause labels and records `matched_span`.
   - Symbolic rules catch paraphrased traps and statutory prohibitions (India ICA s.27 restraint of trade, UK UCTA s.2(1) death/injury exclusion, UK Housing Act 1988 s.21).
   - 5-tier passage-level evidence verifier (`direct_support`, `partial_support`, `contextual_reference`, `insufficient_evidence`, `evidence_unavailable`).
   - Role-aware perspective shifts commercial asymmetry to `favorable_to_you` (`low`) while preserving `base_severity` and keeping statutory voidness risks at `medium` (`unenforceable_risk`).
   - Pairwise cross-clause contradiction engine detects 6 conflict classes (`LIABILITY_CAP_VS_UNCAPPED_INDEMNITY`, `PAYMENT_DEADLINE_CONFLICT`, `NOTICE_PERIOD_CONFLICT`, `GOVERNING_LAW_OR_VENUE_CONFLICT`, `TERM_OR_RENEWAL_CONFLICT`, `CONFIDENTIALITY_OR_DEPOSIT_CONFLICT`).

6. **Redlining & Tracked `.docx` Export (`backend/app/drafting/`)**:
   - Produces word-level diffs (`equal`/`delete`/`insert`) using deterministic jurisdiction-aware rewrites or optional Gemini-refined rewrites.
   - Re-analyzes accepted revisions against the full pipeline to compute before/after risk & conflict deltas, and exports a Word document containing tracked changes and margin comments.

7. **Security & Prompt-Injection Controls**:
   - All LLM prompts enclose untrusted contract and statute text inside XML tags (`<contract_clause>`, `<clause_finding>`, `<finding>`, `<statute_passage>`, `<original_clause>`, `<risk_finding>`, `<statutory_reference>`) with explicit system-prompt instructions to treat tagged content as untrusted data.
   - Malformed LLM outputs, invalid statuses, and schema errors are rejected and fall back cleanly to deterministic logic.
   - Raw contract text is never written to application logs.
