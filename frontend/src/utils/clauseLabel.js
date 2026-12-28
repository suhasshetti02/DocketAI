/**
 * Consistent clause reference helpers preferring original document numbering
 * while keeping internal segment indexes strictly for application logic.
 */

export function extractSectionNumber(heading) {
  const s = String(heading || "").trim();
  if (!s) return null;
  const m = s.match(/^(?:(?:clause|section|article)\s+)?(\d+(?:\.\d+)*)(?:[.):-]\s*|\s+)/i);
  return m ? m[1] : null;
}

export function stripSectionNumber(heading) {
  const s = String(heading || "").trim();
  if (!s) return "";
  return s.replace(/^(?:(?:clause|section|article)\s+)?\d+(?:\.\d+)*[.):\s-]+/i, "").trim() || s;
}

/**
 * Format a clause label cleanly using original section numbering when present.
 * Never produces contradictory strings like "Clause 3 · 2. Scope of services".
 */
export function formatClauseRef({ heading, clauseIndex, pages, short = false } = {}) {
  const sec = extractSectionNumber(heading);
  const title = stripSectionNumber(heading);
  const numPart = sec
    ? `Section ${sec}`
    : Number.isInteger(clauseIndex)
    ? `Segment ${clauseIndex + 1}`
    : "Clause";
  if (short) return numPart;
  const parts = [numPart];
  if (title) parts.push(title);
  if (Array.isArray(pages) && pages.length > 0) parts.push(`p. ${pages.join(", ")}`);
  return parts.join(" · ");
}

/**
 * Lookup original heading for a given internal clauseIndex from a clauses list.
 */
export function getClauseHeading(clauses, clauseIndex) {
  if (!Array.isArray(clauses) || !Number.isInteger(clauseIndex)) return "";
  return clauses.find((c) => c?.index === clauseIndex)?.heading || "";
}
