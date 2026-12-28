/**
 * Display-only helpers for improving PDF line-wrap readability and metadata
 * classification without mutating source text, highlights, or character offsets.
 */

/**
 * Unwrap single mid-sentence PDF line breaks for smoother reading while
 * preserving paragraph breaks, bullet items, and numbered sub-clauses.
 */
export function unwrapPdfLines(text) {
  const raw = String(text || "");
  if (!raw.includes("\n")) return raw;
  const paragraphs = raw.split(/\n{2,}/);
  return paragraphs
    .map((para) => {
      const lines = para.split("\n").map((l) => l.trim()).filter(Boolean);
      if (lines.length <= 1) return lines.join("");
      let out = lines[0];
      for (let i = 1; i < lines.length; i += 1) {
        const prev = out;
        const curr = lines[i];
        const keepBreak =
          /[:;!?]$/.test(prev) ||
          /^(?:[-*•●]|\(?[a-z0-9]{1,3}[).])\s+/i.test(curr) ||
          /^[A-Z][A-Za-z\s]{1,28}:\s/.test(curr) ||
          (/^[A-Z][A-Z\s/&-]{3,}$/.test(curr) && curr.length < 70);
        out += keepBreak ? `\n${curr}` : ` ${curr}`;
      }
      return out;
    })
    .join("\n\n");
}

/**
 * Identify non-contractual document metadata entries (titles, disclaimers,
 * location headers) that should be excluded from actionable risk statistics
 * and balanced findings lists while remaining visible in the document viewer.
 */
export function isMetadataFlag(flag) {
  if (!flag) return false;
  const sev = flag.baseSeverity ?? flag.severity ?? "low";
  if (sev === "high" || sev === "medium") return false;
  const type = String(flag.clauseType || "").trim();
  const types = Array.isArray(flag.clauseTypes) ? flag.clauseTypes : [];
  const isPartiesType =
    type === "Parties & Recitals" ||
    (types.length > 0 && types.every((t) => t === "Parties & Recitals"));
  if (!isPartiesType) return false;
  const text = String(flag.clauseText || "").trim();
  const heading = String(flag.heading || "").trim();
  // Real numbered "Parties" clauses remain operative; unheaded banners/disclaimers are metadata.
  if (/^\d+[.)]\s*/.test(heading)) return false;
  if (
    /fictional sample|not for signature|non-disclosure agreement|residential tenancy agreement|services agreement/i.test(text) &&
    text.length < 180
  ) {
    return true;
  }
  if (!heading && text.length < 120) return true;
  return true;
}

/**
 * Parse raw generated draft text into title, preamble, and numbered sections
 * without modifying or inventing any agreement wording.
 */
export function parseDraftSections(draftText) {
  const blocks = String(draftText || "")
    .split(/\n{2,}/)
    .map((b) => b.trim())
    .filter(Boolean);
  if (!blocks.length) return { title: "", preamble: "", sections: [] };

  let title = "";
  let preamble = "";
  const sections = [];
  let startIdx = 0;

  const isSectionStart = (line) => /^(?:\d+[.)]\s+|Schedule\s+[A-Z]\b)/i.test(line);

  if (!isSectionStart(blocks[0]) && blocks[0].length < 120) {
    title = blocks[0];
    startIdx = 1;
  }
  if (startIdx < blocks.length && !isSectionStart(blocks[startIdx])) {
    preamble = blocks[startIdx];
    startIdx += 1;
  }

  for (let i = startIdx; i < blocks.length; i += 1) {
    const block = blocks[i];
    const nl = block.indexOf("\n");
    if (nl > 0 && isSectionStart(block.slice(0, nl))) {
      sections.push({
        heading: block.slice(0, nl).trim(),
        body: block.slice(nl + 1).trim(),
      });
    } else {
      sections.push({ heading: "", body: block });
    }
  }

  return { title, preamble, sections };
}
