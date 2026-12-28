# 01 · Baseline and reproduction

Sprint 1 began on branch main at `0059f44878425596be257cb94fe6202de231933f`. Existing unstaged changes in backend/eval/results (ablation_summary.json, ablation_summary.md and test/eval_summary.json) and docs/progress_audit were left in place. Measurements used disposable copies, with .env, inherited provider settings and production credentials excluded. No index was rebuilt in the project. The legal-data snapshot covered 55 files.

## Historical versus measured

The prior audit recorded 196 backend passes, 8 Vitest passes, 28 of 29 API passes and 11 Chrome passes. The 1,500-clause API request exceeded the 60-second timeout twice then. Those counts describe the previous environment and workload.

This sprint's first unmodified live request returned HTTP 200 in **53.459 seconds**. An independent reference run against the original commit's app using the checkpointing harness passed 29/29 in 70.69 seconds, including **45.704 seconds** for the long request. The exact historical API failure did not recur under sequential execution. No artificial load was added to force it. This distinction matters when assessing reliability.

The original implementation did reproduce serious time-budget problems. All eight cold and warm distinct-text runs from 500 clauses upward exceeded 60 seconds. Of 70 timed matrix entries, 62 completed. No unobserved completion time is imputed. A Windows write error interrupted the original benchmark after 27 completed entries. The saved data was intact. Resumption used a temporary file and atomic replacement, and no cases were dropped.

## Fixture definitions

|Family|Synthetic content|Property exercised|
|---|---|---|
|Repeated|The exact supplier sentence used in the historical long.txt fixture, one per line|Single grounding query with separate clause identities|
|Distinct|One uniquely numbered project item per confidentiality clause|Mostly unique retrieval keys, limited vocabulary variety|
|Mixed|Rotating confidentiality, payment, governing law and indemnity phrases|Different labels and legal searches|
|Conflict|Two invoice deadlines of 30 and 45 days, followed by filler|A real incompatible pair at every size|
|Compatible|Two 30-day payment obligations, followed by filler|Matching obligations without a conflict|

Each family uses 50, 100, 250, 500, 750, 1,000 and 1,500 clauses in the India NDA/service scope. The benchmark checks the actual segmented count and the expected conflict behavior on completed cases. Broader Indian, UK, rental and counterexample coverage comes from the differential and regression suites.

## Evidence

- [First HTTP measurement](baseline_http.json) and [reference API run](reference_api.json).
- [Original matrix and profiles](baseline.json). The larger 400-clause profile was added during the run. Compare by size, family, mode and cache state, not row number.
- [Full before/after table](06_BEFORE_AFTER_COMPARISON.md) and [reproduction commands](08_SPRINT_COMPLETION_REPORT.md).

Cold indicates cleared corpus caches within an already imported interpreter. Warm immediately repeats the fixture with shared statutory caches and a fresh request-local contract state. Neither includes Python startup. Live HTTP results include server dispatch and response transport. The previous 243/244 is a historical reference only.
