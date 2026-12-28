# 08 · Sprint 1 completion report

**PASS WITH LIMITATIONS** for the tested local configuration.

The original detector repeatedly read the same clauses for every pair. The new detector extracts facts once and checks potentially incompatible pairs. Statutory search reuses tokens, evidence windows and citation formatting. Contract-specific caches are bounded and stay within the document. Cloud inference requires both operator permission and explicit consent for the individual request. The existing local workflows remain available.

- The original 1,500-clause API timeout did not repeat under controlled conditions. The original reference request took 45.70 s. Three consecutive optimized suites passed all 29 cases each. Their long requests took 11.52, 4.53 and 3.94 s with the same 60 s timeout.
- The offline matrix improved from 62 to 70 completions out of 70. Warm repeated 1,500-clause processing fell from 50.36 to 1.12 s. Sampled peak process RSS across the timed runs fell from 149.46 to 143.86 MiB. This excludes the browser.
- The original and new implementations agreed on all 457 conflict records across 140 differential cases. No unauthorized provider attempts were observed. All 55 legal data files retained their SHA-256 digests.
- The production build and 264 distinct regression scenarios passed. The result is limited to the fixtures, installed environment and offline provider tests. Dense disagreement, memory pressure and unseen documents remain risks.

## Reproduce from PowerShell

Use the installed system Python with psutil and Playwright, backend virtual environment, Node, frontend node_modules and Chrome. Keep ports 18161 and 5173 free. The original Git object must remain available. The first command sequence includes the slow baseline. Allow several minutes for the original distinct-text timeouts alone.

```powershell
Set-Location 'D:\Docket-Contract_risk_checker-main'
python -B -X utf8 .\final_validation\run_sprint.py baseline reference-api tests after live
```

For optimized verification alone, run this from the same directory.

```powershell
python -B -X utf8 .\final_validation\run_sprint.py tests after live
git diff --check
git status --short -uall
```

The [runner](../../../final_validation/run_sprint.py) prints the new temporary directory. Inspect results/runs.json, results/integrity.json, each suite's JSON, backend/measured and the individual logs. Check reference_api separately since the wrapper permits a historical failure. Each invocation stages a fresh copy, omits .env files, removes inherited provider settings, points to loopback and uses one worker and one browser sequentially. It leaves the project's reports and data untouched. The original app is read from Git at 0059f44878425596be257cb94fe6202de231933f. The current working files provide the harness and optimized app.

The measurements here were collected in stages. The baseline began in an isolated reference copy and resumed from its checkpoint. The reference API ran separately. The runner then executed the differential, tests, evaluation, optimized benchmark and live checks. The backend tests were rerun after correcting a test double. For reference, the runner uses these suite commands in isolated working directories with sanitized environment settings.

|Directory|Command|
|---|---|
|Backend|python -m pytest tests -v --durations=8|
|Backend|python -m eval.run_eval --split test --out-dir measured|
|Backend|python -m eval.ablation_vector_vs_hybrid --out-dir measured|
|Frontend|node node_modules/vitest/vitest.mjs run|
|Frontend|node node_modules/vite/bin/vite.js build|
|Staged root with server|python final_validation/run_demo_api_audit.py|
|Staged root with server and built UI|node final_validation/run_demo_browser_audit.cjs|

## Review record

The working tree stays on main. Existing benchmark edits and prior audit files are preserved. No packages, services, models or MCP servers were installed. No commit, push, dataset rebuild or Sprint 2 work was performed. The requirements file now records the already installed requests dependency of the validation harness.

[Baseline](01_BASELINE_REPORT.md) · [Profiling](02_PERFORMANCE_PROFILING.md) · [Optimizations](03_OPTIMIZATION_CHANGES.md) · [Privacy](04_PRIVACY_IMPLEMENTATION.md) · [Regression evidence](05_REGRESSION_TEST_RESULTS.md) · [Comparison](06_BEFORE_AFTER_COMPARISON.md) · [Limitations](07_REMAINING_LIMITATIONS.md) · [Data integrity](integrity.json)
