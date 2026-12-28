# 02 · Performance profiling

## What took time

For the original warm 1,500 repeated clauses, the detector used 44.059 s of 50.356 s (87.5%). Evidence verification took another 4.095 s. The profiler at 400 clauses confirmed repeated condition checks in the pair loop. The measured detector stage at that size fell from 6.50 s to 0.023 s with profiling enabled.

Distinct clauses exposed a different cost. At 50 distinct clauses, cProfile recorded 65,650 calls to _content_tokens in the original run. Retrieval took 14.336 s with profiling enabled and 1.244 s after the change. Reusing pre-tokenized corpus entries helped even when no clause queries were reused. Warm 1,500 repeated clauses still had 1,499 grounding hits, one miss, 3,005 nodes and 9,000 edges in both versions. The faster result retained all of that graph output.

After optimization, classification (373 ms), report serialization (169 ms), evidence (110 ms) and scoring (99 ms) together dominated the warm repeated case. The graph load and build took 49 ms. Keeping an isolated graph copy remains a reasonable tradeoff here. [Stage timings and all sizes](06_BEFORE_AFTER_COMPARISON.md).

## Measuring locally

- [Benchmark driver](../../../backend/eval/sprint_benchmark.py) wraps real pipeline functions only in the standalone process. It measures document parsing through compact report JSON, excluding fixture creation, collection before each run, HTTP and setup. Stage totals may differ from elapsed time because of wrapper costs and work outside those functions. The checklist includes missing clauses and coverage.
- With DOCKET_PROFILE=1 the API adds Server-Timing durations in milliseconds for request dispatch through response readiness, parsing excluding extraction and extraction itself. The X-Docket-Provider-Attempts header counts guarded SDK dispatches. The client's requests array records end-to-end HTTP time, including reading the response. Scenario time additionally covers local checks. The comparable offline parse field includes extraction in both versions.
- Timed rows use wall time, stage counters and psutil without cProfile or tracemalloc. CPU is process CPU time divided by wall time, with 100% representing one logical processor. Scheduling, timer resolution and additional threads can produce values above 100%. RSS is sampled every 50 ms plus endpoints. Across the optimized matrix, the lowest available RAM recorded at row boundaries was about 594 MiB.
- Allocation runs isolate tracemalloc on 50 repeated clauses. Peak Python allocation was 16.06 MiB before and 16.07 MiB after. This offers no evidence of a meaningful allocation reduction. The process working set is a different metric.
- Profile rows use cProfile and pstats. Each functions entry holds filename, line, function, calls, self seconds and cumulative seconds, sorted by cumulative time for the first 40. Nested calls overlap. Profile timings include measurement overhead.
- Retrieval misses count grounding invocations. Hits are eligible clauses minus invocations. The original detector loop size is derived from eligible clause count. The new generator counts yielded candidates. Timeouts have partial data only. A socket audit hook counts and blocks connection attempts in the offline benchmark.

[Baseline measurements](baseline.json) · [Optimized measurements](after.json) · [Live request timings](api1.json)
