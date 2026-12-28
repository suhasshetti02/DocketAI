# 03 · Optimization changes

## Contradiction detection

In `backend/app/graph/contradiction_detector.py`, the original inner loop repeatedly extracted deadlines, currencies, venue, applicable law, caps, confidentiality scope and other values. It visited every pair of eligible clauses. On the repeated fixture at 400 clauses the instrumented stage took 6.50 seconds out of 8.89. cProfile counted 319,200 cap checks and 159,600 calls each to the uncapped indemnity and finite confidentiality helpers.

The new implementation creates one immutable facts record per active clause. For each of nine dimensions it indexes positions by non-null value. The comparison generator joins differing values within a dimension. It collects later positions for just one clause at a time, deduplicates across dimensions and visits them in source order. A position points back to the original classified clause. Repeated strings therefore retain different identities and offsets.

- Payment, termination notice, initial term, renewal, governing country, venue and normalized deposit use unequal values. False and zero are valid values.
- Capped liability is paired with uncapped indemnity across clause categories. Existing exclusions and subordination checks still run.
- Perpetual or public-domain-inclusive confidentiality pairs with finite or excluded scope. The original finite predicate excludes overbroad cases, so the two facts are mutually exclusive.
- The original country-before-venue, renewal-before-term and conflict deduplication precedence remains. The original clause indexes, valuation strings, descriptions, conflict numbering and optional verification remain observable.

Equal buckets generate no pair comparisons. Dense disagreements can still produce quadratic output and sorting work. No limit silently drops valid pairs. The algorithm does not solve the underlying interpretation of different actors or conditions. It retains the original detector's decisions.

## Other measured costs

|Area|Action|Boundary|
|---|---|---|
|BM25Plus|Use the token keys already present in the corresponding document frequency map. The same tokenizer prepares titles and bodies. The empty sentinel cannot match a query token.|Same overlap threshold, jurisdiction checks, level filters, scores and tie order. The lexical fallback is unchanged.|
|Statutory support|Cache passage windows, frozen term sets and concept counts. Compute the risk-side concept counts once per finding.|128 entries keyed by exact statutory title and body. No query, party, flag, decision or contract in this shared cache.|
|Report citations|Memoize formatted statutory excerpts by passage and length.|128 entries. Every report and flag remains separately constructed.|
|Semantics|Reuse a baseline template for the same text and ordered labels. Deep-copy nested fields and set the new index.|First 256 keys per analysis only. AI responses are never cached.|
|Grounding|Retain the existing document-local lookup and bound it to 256 entries with least-recently-used eviction.|Keys preserve query, type, extra labels and subregion. Jurisdiction is fixed per pipeline invocation. Eviction can require recomputation.|
|Reanalysis|Reuse the first report when the revised bytes of text are identical. For real edits, retain the first summary and release the original result before the second pass.|No previous request is reused. Changed text still receives a full second analysis.|

The immutable corpus access paths retain their existing file timestamp checks. Changed metadata identity triggers a BM25 rebuild. The new statutory caches are content-keyed. They cannot substitute an old excerpt when the text changes. No persistent index was built. The static graph remains copied for each document to isolate graph mutations. The observed cost did not justify a shared mutable graph or a graph storage migration.

## Operational scope

The API contracts are additive. The frontend retains the existing review, drafting, graph and revision workspaces. The only visible addition is processing policy and optional consent. Validation scripts and sprint documentation have targeted exceptions in `.gitignore` so they can be reviewed with the code. Historical outputs, screenshots, .env files and earlier report directories remain excluded by their existing rules where applicable.
