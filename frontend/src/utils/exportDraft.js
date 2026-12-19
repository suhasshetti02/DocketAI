export async function copyTextToClipboard(text) {
  if (!text) return false;
  if (navigator.clipboard && window.isSecureContext) {
    await navigator.clipboard.writeText(text);
    return true;
  }
  const textarea = document.createElement("textarea");
  textarea.value = text;
  textarea.setAttribute("readonly", "");
  textarea.style.position = "fixed";
  textarea.style.opacity = "0";
  document.body.appendChild(textarea);
  textarea.select();
  const ok = document.execCommand("copy");
  document.body.removeChild(textarea);
  return ok;
}

function triggerBlobDownload(blob, filename) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function downloadDraftAsText(draftText, { jurisdiction, domain }) {
  const stamp = new Date().toISOString().slice(0, 10);
  const filename = `docket-draft-${jurisdiction}-${domain}-${stamp}.txt`;
  const blob = new Blob([draftText], { type: "text/plain;charset=utf-8" });
  triggerBlobDownload(blob, filename);
}

export function downloadReportAsJson(report, sourceLabel = "contract") {
  const stamp = new Date().toISOString().slice(0, 10);
  const safeBase = sourceLabel.replace(/[^a-z0-9_-]+/gi, "-").toLowerCase();
  const filename = `docket-report-${safeBase}-${stamp}.json`;
  const blob = new Blob([JSON.stringify(report, null, 2)], {
    type: "application/json;charset=utf-8",
  });
  triggerBlobDownload(blob, filename);
}

export function formatFileSize(bytes) {
  if (!Number.isFinite(bytes) || bytes < 0) return "0 B";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function formatTimestamp(isoString) {
  if (!isoString) return "Timestamp unavailable";
  const dt = new Date(isoString);
  if (Number.isNaN(dt.getTime())) return "Timestamp unavailable";
  return dt.toLocaleString(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  });
}
