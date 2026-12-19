# DocketAI Limitations & Boundaries

DocketAI is an engineering and legal-research pre-screening aid. It is **not** a substitute for qualified legal advice.

## Current Limitations

1. **Deterministic Rules Without Fine-Tuned Legal-BERT**:
   - Runtime clause classification uses word-boundary-aware deterministic keyword/heading rules and typed semantic extraction rather than fine-tuned transformer weights (`nlpaueb/legal-bert-base-uncased` is retained as configuration metadata only).
   - Unusual phrasing, heavily nested legal definitions, or bespoke multi-schedule commercial structures may classify as `Unclassified` and require manual review.

2. **Jurisdiction & Sub-Jurisdiction Coverage**:
   - Active statutory corpora cover **India** (12 Acts, 1,313 indexed sections) and the **United Kingdom** (14 statutes, 1,233 indexed sections).
   - **United States** contracts are intentionally unsupported (`UNSUPPORTED_COMBINATION`, HTTP 400).
   - **India state-level statutes**: only Karnataka rent/stamp Acts (`KRA`, `KSA`) are indexed. Leases referencing Maharashtra, Delhi, Tamil Nadu, or other states trigger `SUB_JURISDICTION_NOTICE` and apply central Indian statutes only.
   - **UK devolved nations**: Scottish and Northern Ireland statutory differences are not fully indexed; contracts referencing them trigger `SUB_JURISDICTION_NOTICE`.
   - UK Trade Secrets (Enforcement, etc.) Regulations 2018 remain an unextracted corpus gap (tracked by the UK statute data test suite).

3. **No OCR for Scanned Documents**:
   - PDF extraction relies on selectable text via PyMuPDF. Image-only scanned PDFs fail safely with `SCANNED_DOCUMENT` rather than guessing or running unverified OCR.

4. **Dense Vector Embeddings Require API Key or Local Model**:
   - In offline mode (`DOCKET_EMBEDDING_BACKEND=off`) or when `GEMINI_API_KEY` is unset, local FAISS `.index` files may be empty (0 vectors). Hybrid retrieval seamlessly operates over `Graph + BM25Plus`, and the ablation harness honestly reports `vector_only` as `skipped_offline_no_embeddings` rather than reporting a misleading `0.0`.

5. **Statutory Verification vs. Legal Opinion**:
   - Automated retrieval scores and `direct_support` / `partial_support` labels indicate textual/conceptual alignment with stored statutory passages, not binding legal validity or judicial outcome prediction.
   - Always verify citations against official consolidated legislation prior to contract execution.

6. **Synthetic Benchmark Scale**:
   - The included benchmark (`benchmark_contracts.json`: 32 synthetic contracts) and retrieval set (`retrieval_ground_truth.json`: 28 paraphrased queries) validate engineering accuracy, negation handling, contradiction detection, and zero jurisdiction leakage. They are not a substitute for large-scale counsel-annotated production evaluation.

7. **Redlining Suggestions Are Illustrative**:
   - Generated redlines and tracked `.docx` outputs provide balanced starting points for human negotiation and must be reviewed and tailored by qualified counsel.
