import { useEffect, useMemo, useRef, useState } from "react";
import { formatClauseRef } from "../utils/clauseLabel";

const SEVERITY_RANK = { high: 0, medium: 1, uncertain: 2, low: 3 };

function worstSeverity(flags, clauseIndex) {
  let best = null;
  flags.forEach((f) => {
    if (f.clauseIndex !== clauseIndex || !(f.severity in SEVERITY_RANK)) return;
    if (best === null || SEVERITY_RANK[f.severity] < SEVERITY_RANK[best]) best = f.severity;
  });
  return best;
}

/** Sort clause spans, clamp to the text, and drop invalid or overlapping ones. */
function buildSegments(text, clauses) {
  // Backend offsets count Unicode code points. JS slices use UTF-16 units.
  const units = [];
  if (/[\uD800-\uDBFF]/.test(text)) {
    let offset = 0;
    for (const char of text) {
      units.push(offset);
      offset += char.length;
    }
    units.push(offset);
  }
  const spans = [];
  (clauses || []).forEach((c) => {
    if (!Number.isInteger(c?.startChar) || !Number.isInteger(c?.endChar)) return;
    const start = Math.max(0, Math.min(text.length, units[c.startChar] ?? c.startChar));
    const end = Math.max(0, Math.min(text.length, units[c.endChar] ?? c.endChar));
    if (end > start) spans.push({ index: c.index, start, end });
  });
  spans.sort((a, b) => a.start - b.start || a.end - b.end);

  const clean = [];
  let cursor = 0;
  spans.forEach((s) => {
    if (s.start < cursor) return; // overlap: keep the earlier span
    clean.push(s);
    cursor = s.end;
  });
  return clean;
}

function ClauseCards({ clauses, spanClass, onSelect, registerRef }) {
  return (
    <div className="scv-cards">
      {clauses.map((c) => (
        <div
          key={c.index}
          ref={registerRef(c.index)}
          role="button"
          tabIndex={0}
          className={`scv-card ${spanClass(c.index)}`}
          onClick={() => onSelect?.(c.index)}
          onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && onSelect?.(c.index)}
        >
          <div className="scv-card-head">{formatClauseRef({ heading: c.heading, clauseIndex: c.index })}</div>
          <p>{c.text}</p>
        </div>
      ))}
    </div>
  );
}

/**
 * views = { original: {text, clauses, flags, conflicts}, revised: {text, clauses, flags, conflicts} | null }
 */
export default function SplitContractViewer({
  views,
  acceptedRevisions = [],
  defaultMode = "original",
  selectedClauseIndex = null,
  onSelectClause,
}) {
  const [mode, setMode] = useState(defaultMode);
  const [pulseIndex, setPulseIndex] = useState(null);
  const refs = useRef(new Map());

  const hasRevised = Boolean(views?.revised?.text);
  const active = mode === "revised" && hasRevised ? views.revised : views.original;
  const text = active?.text || "";
  const clauses = useMemo(() => active?.clauses || [], [active]);
  const flags = useMemo(() => active?.flags || [], [active]);
  const conflicts = useMemo(() => active?.conflicts || [], [active]);

  useEffect(() => {
    if (!hasRevised && mode === "revised") setMode("original");
  }, [hasRevised, mode]);

  const acceptedSet = useMemo(
    () =>
      mode === "original"
        ? new Set(acceptedRevisions.map((r) => r.clauseIndex).filter((i) => Number.isInteger(i)))
        : new Set(),
    [acceptedRevisions, mode]
  );
  const conflictSet = useMemo(() => {
    const set = new Set();
    conflicts.forEach((c) => {
      if (Number.isInteger(c.clauseAIndex)) set.add(c.clauseAIndex);
      if (Number.isInteger(c.clauseBIndex)) set.add(c.clauseBIndex);
    });
    return set;
  }, [conflicts]);

  const segments = useMemo(() => buildSegments(text, clauses), [text, clauses]);
  // Offsets are only trusted when most clauses carry a usable, non-overlapping span.
  const offsetsUsable = clauses.length > 0 && segments.length >= Math.ceil(clauses.length * 0.6);

  const spanClass = (index) => {
    const severity = worstSeverity(flags, index);
    return [
      "scv-span",
      acceptedSet.has(index) ? "scv-accepted" : severity ? `scv-${severity}` : "scv-plain",
      conflictSet.has(index) ? "scv-conflict" : "",
      selectedClauseIndex === index ? "is-selected" : "",
      pulseIndex === index ? "is-pulsing" : "",
    ]
      .filter(Boolean)
      .join(" ");
  };

  const registerRef = (index) => (el) => {
    if (el) refs.current.set(index, el);
    else refs.current.delete(index);
  };

  useEffect(() => {
    if (!Number.isInteger(selectedClauseIndex)) return undefined;
    const el = refs.current.get(selectedClauseIndex);
    if (!el) return undefined;
    el.scrollIntoView({ behavior: "smooth", block: "center" });
    setPulseIndex(selectedClauseIndex);
    const timer = window.setTimeout(() => setPulseIndex(null), 1600);
    return () => window.clearTimeout(timer);
  }, [selectedClauseIndex, mode, offsetsUsable]);

  const body = useMemo(() => {
    if (!offsetsUsable) return null;
    const parts = [];
    let cursor = 0;
    segments.forEach((s) => {
      if (s.start > cursor) parts.push({ key: `t${cursor}`, text: text.slice(cursor, s.start) });
      parts.push({ key: `c${s.index}`, text: text.slice(s.start, s.end), index: s.index });
      cursor = s.end;
    });
    if (cursor < text.length) parts.push({ key: `t${cursor}`, text: text.slice(cursor) });
    return parts;
  }, [offsetsUsable, segments, text]);

  if (!text) {
    return (
      <div className="scv-panel">
        <div className="scv-empty">Contract text is not available in this report.</div>
      </div>
    );
  }

  return (
    <div className="scv-panel">
      <div className="scv-head no-print">
        <strong>Contract Text</strong>
        {hasRevised && (
          <div className="scv-mode" role="group" aria-label="Contract text version">
            {["original", "revised"].map((m) => (
              <button
                key={m}
                type="button"
                aria-pressed={mode === m}
                className={`filter-chip ${mode === m ? "active" : ""}`}
                onClick={() => setMode(m)}
              >
                {m === "original" ? "Original Text" : "Revised Text"}
              </button>
            ))}
          </div>
        )}
      </div>

      <div className="scv-key no-print">
        <span className="scv-key-item scv-high">High</span>
        <span className="scv-key-item scv-medium">Medium</span>
        <span className="scv-key-item scv-accepted">Revised</span>
        <span className="scv-key-item scv-conflict-key">Conflict</span>
      </div>

      <div className="scv-scroll">
        {offsetsUsable ? (
          <div className="scv-text">
            {body.map((part) =>
              part.index == null ? (
                <span key={part.key}>{part.text}</span>
              ) : (
                <span
                  key={part.key}
                  ref={registerRef(part.index)}
                  role="button"
                  tabIndex={0}
                  className={spanClass(part.index)}
                  onClick={() => onSelectClause?.(part.index)}
                  onKeyDown={(e) =>
                    (e.key === "Enter" || e.key === " ") && onSelectClause?.(part.index)
                  }
                >
                  {part.text}
                  {acceptedSet.has(part.index) && <span className="scv-tag">Revised</span>}
                  {conflictSet.has(part.index) && (
                    <span className="scv-tag scv-tag-conflict">Conflict</span>
                  )}
                </span>
              )
            )}
          </div>
        ) : clauses.length > 0 ? (
          <ClauseCards
            clauses={clauses}
            spanClass={spanClass}
            onSelect={onSelectClause}
            registerRef={registerRef}
          />
        ) : (
          <pre className="scv-text scv-raw">{text}</pre>
        )}
      </div>
    </div>
  );
}
