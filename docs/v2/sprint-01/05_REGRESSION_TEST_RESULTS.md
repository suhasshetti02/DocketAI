# 05 · Regression test results

|Verification|Outcome|Scope|
|---|---|---|
|Backend pytest|213/213|196 existing and 17 added cases|
|Frontend Vitest|10/10|8 existing and 2 new client tests|
|Live API|29/29 three consecutive times|87 scenario executions, 93 recorded HTTP requests|
|Chrome against production build|12/12|11 existing scenarios plus one local review and editing workflow|
|Vite production build|Pass|73 transformed modules|
|Differential|140/140|457 conflicts and eight full demo report comparisons|
|Evaluation|22 contracts|Risk and conflict precision, recall and F1 each 1.0 on this fixture set, jurisdiction leakage 0|

There were **264 distinct passing regression scenarios**, counting each API case once. With all three API passes the four regression suites account for 322 successful executions. Build, benchmarks, evaluation, differential checks and retries are separate. The old audit reported 243/244. The current unmodified reference API suite passed 29/29.

## Test corrections and reruns

An early differential run exposed an obsolete local variable during refactoring. After correction the original and optimized digests matched byte for byte. The first integrated pytest pass had 212 successes and one failure. Its fake Gemini module lacked the types attribute and exited before the mocked timeout. The mock now exposes its types and checks that one authorized fake attempt actually ran. The complete backend suite was rerun. [Run history and final retest](runs.json) retains the failed run separately.

The API audit counts distinct clause identities and allows multiple findings. It retains response and scope assertions, checkpoints each result and leaves the 60-second timeout unchanged. The new backend tests include repeated and unique inputs, exhaustive candidate comparisons, mutable state isolation, cache changes, invalid input, malformed responses, fake provider failure and concurrent processing. Retained Python allocation growth after six additional 20-clause analyses had to stay below 2 MiB after collection.

## Live verification

|Suite|Total seconds|1,500-clause HTTP seconds|Provider attempts|
|---|---|---|---|
|[Reference](reference_api.json)|70.690|45.704|Header unavailable|
|[Run 1](api1.json)|30.212|11.515|0|
|[Run 2](api2.json)|25.164|4.534|0|
|[Run 3](api3.json)|19.072|3.944|0|

All 93 optimized HTTP request records reported zero provider attempts. [Socket audit](outbound.json) observed zero blocked outbound connections across the optimized live server session, including Chrome workflows. The server had a synthetic key and explicit Gemini embedding selection. No real provider was used.

[Chrome results](chrome.json) show 674 ms for first navigation in a fresh context, followed by 150, 193 and 209 ms for navigations in that context. These measure page navigation, excluding analysis. The browser checked upload, four jurisdiction/domain combinations, scoped citations, risk counts, guided drafts, copy and download, responsive layout and invalid-response retry. The additional workflow checked local mode, role, cancellation of an intercepted request, real retry, filtering, highlighting, citation text, graph inspection, accepting and reverting an edit, tracked Word download and reanalysis. The DOCX browser assertion checks the ZIP signature. Browser tracing was active for each case and retained only on failure. No failure traces were needed. The static server logged a missing favicon, which the existing console test excludes as a resource error.

[Original digests](old_pairs.json) and [new digests](new_pairs.json) cover ordered conflict records and demo reports excluding generation time. [Evaluation](eval_summary.json) and [retrieval ablation](ablation_summary.json) are isolated outputs. On 28 retrieval queries BM25 achieved Hit@1 0.8929 and MRR 0.9286, graph 0.4643 and 0.5179, and hybrid 0.7500 and 0.8452. Dense-only evaluation was unavailable in the offline configuration.
