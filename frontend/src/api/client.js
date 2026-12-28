const explicitApiBase = import.meta.env.VITE_API_BASE_URL;
let resolvedApiBase = "";
if (explicitApiBase) {
  const api = new URL(explicitApiBase);
  if (api.username || api.password || api.search || api.hash ||
      !(api.protocol === "https:" || (api.protocol === "http:" && ["localhost","127.0.0.1","[::1]"].includes(api.hostname)))) {
    throw new Error("Configure an HTTPS or loopback API URL.");
  }
  resolvedApiBase = api.href.replace(/\/$/, "");
} else if (!import.meta.env.DEV) {
  resolvedApiBase = "http://127.0.0.1:8000";
}
export const API_BASE_URL = resolvedApiBase;

// Session-only preference. Each request still needs its own confirmation.
let askForCloud = false;
let evaluatorToken = null;

export function setCloudPrompts(enabled) {
  askForCloud = enabled === true;
}

function evaluatorHeaders() {
  return evaluatorToken ? { "X-Docket-Evaluator": evaluatorToken } : {};
}

export function clearEvaluatorSession() {
  evaluatorToken = null;
}

const sessions = new WeakMap();
function newSession() {
  return Array.from(crypto.getRandomValues(new Uint8Array(32)), v => v.toString(16).padStart(2, "0")).join("");
}

export async function askDocket({ report, question, focus, history = [], activePerspective = null, signal }) {
  const session = sessions.get(report);
  if (!session) throw new Error("Analyze the document again to start a conversation.");
  const { documentId, documentVersion } = report;
  const trimmedHistory = Array.isArray(history)
    ? history.slice(-6).map((h) => ({
        intent: typeof h?.intent === "string" ? h.intent : null,
        focus: Array.isArray(h?.focus) ? h.focus.filter((n) => Number.isInteger(n)).slice(0, 6) : [],
        perspective: typeof h?.perspective === "string" ? h.perspective : null,
      }))
    : [];
  const data = await postJson(
    "/api/ask",
    { documentId, documentVersion, question, focus, history: trimmedHistory, activePerspective },
    { session, signal, label: "Ask Docket", timeoutMs: 18000 }
  );
  if (data.documentVersion !== documentVersion) throw new Error("This answer belongs to another version.");
  return data;
}

function processingHeaders(ask = false) {
  if (!askForCloud) return {};
  const consent = window.confirm(
    ask ? "Send your question and up to three short contract excerpts to Google Gemini for source selection? Cancel keeps this question local." : "Allow Google Gemini for this request? Contract clauses, party details, draft or revision text, findings and legal passages may leave this backend. Provider charges may apply. Cancel keeps processing local."
  );
  window.dispatchEvent(new CustomEvent("docket-processing", { detail: consent }));
  return consent ? { "X-Docket-Processing": "cloud" } : {};
}

const REQUEST_TIMEOUT_MS = 90000;
const HEALTH_TIMEOUT_MS = 20000;

function formatApiError(status, detail) {
  if (Array.isArray(detail?.revisionOutcomes)) {
    return detail.revisionOutcomes.map((r) => "Edit " + (r.revision + 1) + " · " + r.reason).join(" / ");
  }
  const raw = typeof detail === "string" ? detail : "";
  const stripped = raw.includes(": ") ? raw.split(": ", 2)[1] : raw;
  if (raw.startsWith("DEMO_SAMPLE_ONLY")) {
    return stripped || "Public demo mode accepts only the three approved fictional sample contracts.";
  }
  if (raw.startsWith("DEMO_RESTRICTED")) {
    return stripped || "Custom contract drafting requires Evaluator Access in public demo mode.";
  }
  if (raw.startsWith("EVALUATOR_SESSION_EXPIRED")) {
    return stripped || "Evaluator session expired. Sign in again with Evaluator Access to continue.";
  }
  if (raw.startsWith("EVALUATOR_AUTH_FAILED")) {
    return stripped || "Invalid evaluator password.";
  }
  if (raw.startsWith("AUTH_RATE_LIMITED")) {
    return stripped || "Too many failed attempts. Wait a few minutes and try again.";
  }
  if (raw.startsWith("EVALUATOR_UNCONFIGURED")) {
    return stripped || "Evaluator access is not configured on this server.";
  }
  if (raw.startsWith("UNSUPPORTED_COMBINATION")) {
    return "This jurisdiction and contract type combination is not supported by the active backend.";
  }
  if (raw.startsWith("INVALID_PARTY_ROLE")) {
    return "The selected perspective is not available for this contract type.";
  }
  if (raw.startsWith("CORPUS_UNAVAILABLE")) {
    return "Statutory knowledge base is not configured for this jurisdiction in the active backend.";
  }
  if (raw.startsWith("SCANNED_DOCUMENT")) {
    return stripped || "No selectable text was found in this PDF (scanned image PDFs require OCR, which is not enabled). Upload a selectable-text PDF, DOCX, or TXT file.";
  }
  if (raw.startsWith("ENCRYPTED_DOCUMENT")) {
    return stripped || "The uploaded document is password-protected or encrypted. Remove protection before uploading.";
  }
  if (raw.startsWith("CORRUPTED_DOCUMENT")) {
    return stripped || "The uploaded document appears corrupted or invalid and could not be parsed.";
  }
  if (raw.startsWith("INVALID_EXTRACTED_TEXT")) {
    return stripped || "Document extraction produced unreadable or binary-like output and was halted before analysis.";
  }
  if (raw.startsWith("MISSING_PARSER_DEPENDENCY")) {
    return stripped || "Backend PDF/DOCX extraction libraries are unavailable in the active Python environment.";
  }
  if (raw.startsWith("EMPTY_DOCUMENT")) {
    return "No extractable text was found in the uploaded file. Ensure the document contains selectable text.";
  }
  if (raw.startsWith("FILE_TOO_LARGE")) {
    return stripped || "The uploaded document exceeds the 15 MB size limit.";
  }
  if (raw.startsWith("UNSUPPORTED_FILE_TYPE")) {
    return "Unsupported file format. Please upload a .pdf, .docx, or .txt contract file.";
  }
  return raw || `Request failed with HTTP ${status}.`;
}

function buildTimedSignal(externalSignal, timeoutMs) {
  const controller = new AbortController();
  const timerId = window.setTimeout(() => {
    controller.abort(new DOMException("Request timed out", "TimeoutError"));
  }, timeoutMs);

  let onExternalAbort = null;
  if (externalSignal) {
    if (externalSignal.aborted) {
      controller.abort(externalSignal.reason);
    } else {
      onExternalAbort = () => controller.abort(externalSignal.reason);
      externalSignal.addEventListener("abort", onExternalAbort, { once: true });
    }
  }

  const cleanup = () => {
    window.clearTimeout(timerId);
    if (externalSignal && onExternalAbort) {
      externalSignal.removeEventListener("abort", onExternalAbort);
    }
  };

  return { signal: controller.signal, cleanup };
}

async function parseErrorResponse(res) {
  const text = await res.text().catch(() => "");
  let detail = "";
  try {
    detail = JSON.parse(text)?.detail || "";
  } catch {
    // Non-JSON server responses use the HTTP status.
  }
  if (res.status === 401 && typeof detail === "string" && detail.startsWith("EVALUATOR_SESSION_EXPIRED")) {
    evaluatorToken = null;
    window.dispatchEvent(new CustomEvent("docket-evaluator-expired"));
  }
  return new Error(formatApiError(res.status, detail));
}

function validReport(report) {
  return Boolean(
    report?.summary && typeof report.jurisdiction === "string" &&
    ["Signing", "Performance", "Termination"].every((stage) => Array.isArray(report.stages?.[stage]))
  );
}

export async function checkHealth() {
  const { signal, cleanup } = buildTimedSignal(null, HEALTH_TIMEOUT_MS);
  const startedAt = performance.now();
  try {
    const res = await fetch(`${API_BASE_URL}/api/health`, { signal });
    if (!res.ok) {
      return { ok: false };
    }
    const data = await res.json();
    return {
      ok: data?.status === "ok",
      processingMode: data?.processingMode,
      publicDemo: data?.publicDemo === true,
      evaluatorConfigured: data?.evaluatorConfigured === true,
      ready: data?.ready,
      regions: data?.regions,
      providerStatus: data?.providerStatus,
      cloudAvailable: data?.cloudAvailable === true,
      latencyMs: Math.round(performance.now() - startedAt),
    };
  } catch {
    return { ok: false };
  } finally {
    cleanup();
  }
}

export async function analyzeContract({ jurisdiction, domain, partyRole = "neutral", file, signal }) {
  const session = newSession();
  const form = new FormData();
  form.append("jurisdiction", jurisdiction);
  form.append("domain", domain);
  form.append("party_role", partyRole);
  form.append("file", file);

  const timed = buildTimedSignal(signal, REQUEST_TIMEOUT_MS);
  try {
    const res = await fetch(`${API_BASE_URL}/api/check`, {
      method: "POST",
      headers: { ...processingHeaders(), ...evaluatorHeaders(), "X-Docket-Session": session },
      body: form,
      signal: timed.signal,
    });
    if (!res.ok) {
      throw await parseErrorResponse(res);
    }
    const report = await res.json().catch(() => null);
    if (!validReport(report)) throw new Error("The backend returned an invalid analysis report.");
    sessions.set(report, session);
    return report;
  } catch (err) {
    if (err?.name === "AbortError") {
      throw new Error("Analysis cancelled.");
    }
    if (err?.name === "TimeoutError") {
      throw new Error("Analysis request timed out after 90 seconds. Check backend status and try again.");
    }
    if (err instanceof TypeError) {
      throw new Error(`Cannot reach Docket backend at ${API_BASE_URL || "local proxy"}. On free cloud hosting, the backend may be waking from sleep (cold start takes ~30–60 s) — retry shortly.`);
    }
    throw err;
  } finally {
    timed.cleanup();
  }
}

export async function generateDraft({ jurisdiction, domain, partyRole = "neutral", answers, signal }) {
  const session = newSession();
  const timed = buildTimedSignal(signal, REQUEST_TIMEOUT_MS);
  try {
    const res = await fetch(`${API_BASE_URL}/api/draft`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...processingHeaders(), ...evaluatorHeaders(), "X-Docket-Session": session },
      body: JSON.stringify({ jurisdiction, domain, party_role: partyRole, answers }),
      signal: timed.signal,
    });
    if (!res.ok) {
      throw await parseErrorResponse(res);
    }
    const draft = await res.json().catch(() => null);
    if (typeof draft?.draftText !== "string" || !validReport(draft.report)) {
      throw new Error("The backend returned an invalid draft response.");
    }
    sessions.set(draft.report, session);
    return draft;
  } catch (err) {
    if (err?.name === "AbortError") {
      throw new Error("Draft generation cancelled.");
    }
    if (err?.name === "TimeoutError") {
      throw new Error("Draft request timed out after 90 seconds. Check backend status and try again.");
    }
    if (err instanceof TypeError) {
      throw new Error(`Cannot reach Docket backend at ${API_BASE_URL || "local proxy"}. On free cloud hosting, the backend may be waking from sleep (cold start takes ~30–60 s) — retry shortly.`);
    }
    throw err;
  } finally {
    timed.cleanup();
  }
}

/** Shared JSON POST helper for the redline endpoints. */
async function postJson(path, payload, { signal, timeoutMs = REQUEST_TIMEOUT_MS, label, session, asBlob = false }) {
  const timed = buildTimedSignal(signal, timeoutMs);
  try {
    const res = await fetch(`${API_BASE_URL}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...(asBlob ? {} : processingHeaders(path === "/api/ask")), ...evaluatorHeaders(), ...(session ? { "X-Docket-Session": session } : {}) },
      body: JSON.stringify(payload),
      signal: timed.signal,
    });
    if (!res.ok) throw await parseErrorResponse(res);
    return asBlob ? await res.blob() : await res.json();
  } catch (err) {
    if (err?.name === "AbortError") throw new Error(`${label} cancelled.`);
    if (err?.name === "TimeoutError") throw new Error(`${label} timed out. Check backend status and try again.`);
    if (err instanceof TypeError) {
      throw new Error(`Cannot reach Docket backend at ${API_BASE_URL || "local proxy"}. On free cloud hosting, the backend may be waking from sleep (cold start takes ~30–60 s) — retry shortly.`);
    }
    throw err;
  } finally {
    timed.cleanup();
  }
}

export async function requestRedline({
  jurisdiction,
  domain,
  partyRole = "neutral",
  clauseIndex,
  clauseText,
  clauseType,
  riskTitle,
  documentId, documentVersion, startChar, endChar,
  recommendation = "",
  citation = null,
  signal,
}) {
  const data = await postJson(
    "/api/redline",
    {
      jurisdiction,
      domain,
      party_role: partyRole,
      clause_index: clauseIndex,
      clause_text: clauseText,
      clause_type: clauseType,
      risk_title: riskTitle,
      document_id: documentId, document_version: documentVersion, start_char: startChar, end_char: endChar,
      recommendation,
      citation,
    },
    { signal, label: "Redline request" }
  );
  if (typeof data?.proposedText !== "string") {
    throw new Error("The backend returned an invalid redline suggestion.");
  }
  return { ...data, diffTokens: Array.isArray(data.diffTokens) ? data.diffTokens : [] };
}

export async function reanalyzeContract({
  jurisdiction,
  domain,
  partyRole = "neutral",
  contractText,
  acceptedRevisions,
  signal,
}) {
  const session = newSession();
  const data = await postJson(
    "/api/reanalyze",
    {
      jurisdiction,
      domain,
      party_role: partyRole,
      contract_text: contractText,
      accepted_revisions: acceptedRevisions,
    },
    { session, signal, label: "Re-analysis" }
  );
  if (!validReport(data?.report) || typeof data.revisedText !== "string") {
    throw new Error("The backend returned an invalid re-analysis response.");
  }
  sessions.set(data.report, session);
  return data;
}

export const REDLINE_DOCX_FILENAME = "docket_redlined_contract.docx";

export function exportRedlineDocx({
  jurisdiction,
  domain,
  partyRole = "neutral",
  contractText,
  acceptedRevisions,
  delta = null,
  signal,
}) {
  return postJson(
    "/api/export-redline-docx",
    {
      jurisdiction,
      domain,
      party_role: partyRole,
      contract_text: contractText,
      accepted_revisions: acceptedRevisions,
      delta,
    },
    { signal, label: "DOCX export", asBlob: true }
  );
}

export async function evaluatorLogin(password) {
  const timed = buildTimedSignal(null, HEALTH_TIMEOUT_MS);
  try {
    const res = await fetch(`${API_BASE_URL}/api/evaluator/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password }),
      signal: timed.signal,
    });
    if (!res.ok) {
      throw await parseErrorResponse(res);
    }
    const data = await res.json();
    if (!data?.authenticated || typeof data?.token !== "string") {
      throw new Error("Evaluator authentication failed.");
    }
    evaluatorToken = data.token;
    return {
      authenticated: true,
      expiresInSeconds: data.expiresInSeconds,
      limits: data.limits || { maxUploadMb: 3, maxPages: 40, maxChars: 250000, sessionTtlMinutes: 30 },
    };
  } finally {
    timed.cleanup();
  }
}

export async function evaluatorLogout() {
  const token = evaluatorToken;
  evaluatorToken = null;
  if (!token) return { authenticated: false };
  try {
    await fetch(`${API_BASE_URL}/api/evaluator/logout`, {
      method: "POST",
      headers: { "X-Docket-Evaluator": token },
    });
  } catch {
    // Token is already cleared client-side.
  }
  return { authenticated: false };
}

export function downloadRedlineDocx(blob, filename = REDLINE_DOCX_FILENAME) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
