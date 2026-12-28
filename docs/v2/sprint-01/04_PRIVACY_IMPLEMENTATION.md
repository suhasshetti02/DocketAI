# 04 · Local processing and consent

## Default behavior

`backend/app/provider_policy.py` owns server permission and request context. A provider key alone grants no permission. A normal browser session never asks for cloud use unless the backend reports availability and the user selects the prompt option. The API still processes documents on the configured backend, so users should verify the backend address is trusted. This mode does not imply that a remote application server is on the user's own device.

|Server permission|Request header|Usable key|Text provider|
|---|---|---|---|
|Missing or disabled|Any|Any|Blocked|
|Enabled|Missing, invalid or repeated|Any|Blocked|
|Enabled|One explicit cloud header|No|Blocked|
|Enabled|One explicit cloud header|Yes|Eligible for the requested operation only|

Operator opt-in uses `DOCKET_ALLOW_CLOUD=1`. The per-request header is `X-Docket-Processing: cloud`. Both are needed. No flag was enabled for a real provider in this sprint. Non-HTTP callers default to local. A deliberate internal call would need an explicit consent scope as well. Leave server opt-in unset for local-only operation.

The app uses a ContextVar initialized and reset for every request. AnyIO worker calls propagate context. The semantic extractor's additional executor copies the context explicitly. The final SDK entry points check eligibility and account for attempts. Scope exit revokes the consent state. Already dispatched external requests cannot be recalled by closing a browser tab.

## What the confirmation covers

With permission, Google Gemini may receive eligible clause text, party details, structured extraction prompts, risk and statutory passages, conflicting excerpts, draft text, and text or citations for proposed revisions. Reanalysis may evaluate the original and revised versions. An eligible embedding call may send retrieval text or statutory passages. Charges and provider retention policies may apply. Word export itself does not request inference. Canceling the consent dialog continues locally.

`GET /api/health` advertises the local default and a cloud availability boolean. Availability checks configuration only. The browser never receives a credential. `frontend/src/App.jsx` and `frontend/src/api/client.js` do not persist consent. A new inference-capable request requires a new confirmation. Missing health metadata displays an unverified state.

## Enforcement and testing

- Review, draft and reanalysis share the pipeline. Extraction, explanations, evidence grading, contradictions, rewrites and dense retrieval all use the same provider eligibility boundary. Explicit Gemini embedding selection can no longer bypass it. Local SentenceTransformer loading uses cached files only.
- Diagnostic messages avoid provider error payloads. The opt-in timing response header contains durations and a separate attempt count. Model-generated explanations, evidence, conflicts and extraction all contribute to the report's AI indicator.
- The regression suite injects synthetic credentials, blocks non-loopback sockets, replaces SDK construction and exercises authorized failures. Concurrent scopes check that one request cannot inherit another's consent. The live runner uses a plausible fake key, selects the Gemini embedding backend and blocks non-loopback Python socket connections. Real credentials and provider services are excluded.
- Future providers must call the central guard at dispatch, increment the attempt counter and have a negative network test. These application controls do not replace OS-level egress restrictions or user authentication. A client with access to a cloud-enabled backend can set its own consent header. Keep the service on loopback unless separate access controls exist.

No external model quality, billing behavior or provider availability was evaluated.
