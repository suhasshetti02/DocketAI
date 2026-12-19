export const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000";

const REQUEST_TIMEOUT_MS = 90000;
const HEALTH_TIMEOUT_MS = 2500;

function formatApiError(status, detail) {
  const raw = typeof detail === "string" ? detail : "";
  const stripped = raw.includes(": ") ? raw.split(": ", 2)[1] : raw;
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
      latencyMs: Math.round(performance.now() - startedAt),
    };
  } catch {
    return { ok: false };
  } finally {
    cleanup();
  }
}

export async function analyzeContract({ jurisdiction, domain, partyRole = "neutral", file, signal }) {
  const form = new FormData();
  form.append("jurisdiction", jurisdiction);
  form.append("domain", domain);
  form.append("party_role", partyRole);
  form.append("file", file);

  const timed = buildTimedSignal(signal, REQUEST_TIMEOUT_MS);
  try {
    const res = await fetch(`${API_BASE_URL}/api/check`, {
      method: "POST",
      body: form,
      signal: timed.signal,
    });
    if (!res.ok) {
      throw await parseErrorResponse(res);
    }
    const report = await res.json().catch(() => null);
    if (!validReport(report)) throw new Error("The backend returned an invalid analysis report.");
    return report;
  } catch (err) {
    if (err?.name === "AbortError") {
      throw new Error("Analysis cancelled.");
    }
    if (err?.name === "TimeoutError") {
      throw new Error("Analysis request timed out after 90 seconds. Check backend status and try again.");
    }
    if (err instanceof TypeError) {
      throw new Error(`Cannot reach Docket backend at ${API_BASE_URL}. Confirm the FastAPI server is running.`);
    }
    throw err;
  } finally {
    timed.cleanup();
  }
}

export async function generateDraft({ jurisdiction, domain, partyRole = "neutral", answers, signal }) {
  const timed = buildTimedSignal(signal, REQUEST_TIMEOUT_MS);
  try {
    const res = await fetch(`${API_BASE_URL}/api/draft`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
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
    return draft;
  } catch (err) {
    if (err?.name === "AbortError") {
      throw new Error("Draft generation cancelled.");
    }
    if (err?.name === "TimeoutError") {
      throw new Error("Draft request timed out after 90 seconds. Check backend status and try again.");
    }
    if (err instanceof TypeError) {
      throw new Error(`Cannot reach Docket backend at ${API_BASE_URL}. Confirm the FastAPI server is running.`);
    }
    throw err;
  } finally {
    timed.cleanup();
  }
}

/** Shared JSON POST helper for the redline endpoints. */
async function postJson(path, payload, { signal, timeoutMs = REQUEST_TIMEOUT_MS, label, asBlob = false }) {
  const timed = buildTimedSignal(signal, timeoutMs);
  try {
    const res = await fetch(`${API_BASE_URL}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal: timed.signal,
    });
    if (!res.ok) throw await parseErrorResponse(res);
    return asBlob ? await res.blob() : await res.json();
  } catch (err) {
    if (err?.name === "AbortError") throw new Error(`${label} cancelled.`);
    if (err?.name === "TimeoutError") throw new Error(`${label} timed out. Check backend status and try again.`);
    if (err instanceof TypeError) {
      throw new Error(`Cannot reach Docket backend at ${API_BASE_URL}. Confirm the FastAPI server is running.`);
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
  const data = await postJson(
    "/api/reanalyze",
    {
      jurisdiction,
      domain,
      party_role: partyRole,
      contract_text: contractText,
      accepted_revisions: acceptedRevisions,
    },
    { signal, label: "Re-analysis" }
  );
  if (!validReport(data?.report) || typeof data.revisedText !== "string") {
    throw new Error("The backend returned an invalid re-analysis response.");
  }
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
