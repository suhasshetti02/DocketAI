import { useEffect, useMemo, useRef, useState } from "react";
import { formatClauseRef, getClauseHeading } from "../../utils/clauseLabel";
import { unwrapPdfLines } from "../../utils/clauseText";

const SEVERITY_RANK = { high: 0, medium: 1, uncertain: 2, low: 3 };

function worstSeverity(flags, clauseIndex) {
  let best = null;
  flags.forEach((f) => {
    if (f.clauseIndex !== clauseIndex) return;
    const sev = f.baseSeverity ?? f.severity;
    if (!(sev in SEVERITY_RANK)) return;
    if (best === null || SEVERITY_RANK[sev] < SEVERITY_RANK[best]) best = sev;
  });
  return best;
}

function renderMatchedText(text, needles) {
  const display = unwrapPdfLines(text);
  const clean = (needles || []).filter((n) => typeof n === "string" && n.trim().length >= 3);
  if (!clean.length) return display;
  for (const n of clean) {
    const trimmed = n.trim();
    // Flexible whitespace match so highlights stay accurate even after PDF line-unwrap.
    const pattern = trimmed
      .replace(/[.*+?^${}()|[\]\\]/g, "\\$&")
      .replace(/\s+/g, "\\s+");
    try {
      const m = new RegExp(pattern, "i").exec(display);
      if (m && m.index >= 0) {
        return (
          <>
            {display.slice(0, m.index)}
            <mark className="wb-hl-span">{display.slice(m.index, m.index + m[0].length)}</mark>
            {display.slice(m.index + m[0].length)}
          </>
        );
      }
    } catch {
      // ignore invalid regex fallback
    }
  }
  return display;
}

export default function DocumentCanvas({
  sourceLabel,
  jurisdictionLabel,
  domainLabel,
  views,
  defaultMode = "original",
  selectedItem,
  acceptedRevisions = [],
  showInlineRedlines = false,
  showAnnotations = true,
  onToggleAnnotations,
  onSelectClause,
  scrollRef,
}) {
  const [mode, setMode] = useState(defaultMode);
  const [stripDismissed, setStripDismissed] = useState(false);
  const clauseRefs = useRef(new Map());

  const hasRevised = Boolean(views?.revised?.text);
  const active = mode === "revised" && hasRevised ? views.revised : views.original;
  const clauses = useMemo(() => active?.clauses || [], [active]);
  const flags = useMemo(() => active?.flags || [], [active]);
  const conflicts = useMemo(() => active?.conflicts || [], [active]);
  const text = active?.text || "";

  useEffect(() => {
    if (!hasRevised && mode === "revised") setMode("original");
  }, [hasRevised, mode]);

  useEffect(() => {
    setStripDismissed(false);
  }, [selectedItem?.key]);

  const acceptedByClause = useMemo(() => {
    const map = new Map();
    if (mode === "original") {
      acceptedRevisions.forEach((r) => {
        if (Number.isInteger(r.clauseIndex)) map.set(r.clauseIndex, r);
      });
    }
    return map;
  }, [acceptedRevisions, mode]);

  const conflictClauseSet = useMemo(() => {
    const s = new Set();
    conflicts.forEach((c) => {
      if (Number.isInteger(c.clauseAIndex)) s.add(c.clauseAIndex);
      if (Number.isInteger(c.clauseBIndex)) s.add(c.clauseBIndex);
    });
    return s;
  }, [conflicts]);

  const activeClauseSet = useMemo(() => {
    const s = new Set();
    if (!selectedItem) return s;
    if (selectedItem.group === "conflict" && selectedItem.conflict) {
      if (Number.isInteger(selectedItem.conflict.clauseAIndex)) s.add(selectedItem.conflict.clauseAIndex);
      if (Number.isInteger(selectedItem.conflict.clauseBIndex)) s.add(selectedItem.conflict.clauseBIndex);
    } else if (Number.isInteger(selectedItem.clauseIndex)) {
      s.add(selectedItem.clauseIndex);
    }
    return s;
  }, [selectedItem]);

  const spansByClause = useMemo(() => {
    const map = new Map();
    flags.forEach((f) => {
      if (!Number.isInteger(f.clauseIndex) || !f.matchedSpan) return;
      const arr = map.get(f.clauseIndex) || [];
      arr.push(f.matchedSpan);
      map.set(f.clauseIndex, arr);
    });
    return map;
  }, [flags]);

  const jumpToClause = (idx) => {
    const el = clauseRefs.current.get(idx);
    if (el && typeof el.scrollIntoView === "function") {
      el.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  };

  useEffect(() => {
    if (!selectedItem || selectedItem.group === "missing") return;
    const target =
      selectedItem.group === "conflict"
        ? selectedItem.conflict?.clauseAIndex
        : selectedItem.clauseIndex;
    if (Number.isInteger(target)) jumpToClause(target);
  }, [selectedItem?.key]); // eslint-disable-line react-hooks/exhaustive-deps

  const activeConflict = selectedItem?.group === "conflict" ? selectedItem.conflict : null;
  const intervalStep = activeConflict?.reasoningTrace?.find((st) => st.step === "interval_intersection");

  return (
    <section className="wb-center no-print" aria-label="Contract document viewer">
      {/* Compact Document Sub-bar */}
      <div className="wb-doc-bar">
        <div className="wb-doc-bar-left">
          <span className="wb-doc-bar-meta">{jurisdictionLabel} · {domainLabel}</span>
          {clauses.length > 0 && (
            <span className="wb-doc-bar-count">{clauses.length} clauses</span>
          )}
        </div>
        <div className="wb-doc-bar-right">
          {hasRevised && (
            <div className="wb-version-seg" role="group" aria-label="Document version">
              {["original", "revised"].map((m) => (
                <button
                  key={m}
                  type="button"
                  aria-pressed={mode === m}
                  className={`wb-ver-btn ${mode === m ? "active" : ""}`}
                  onClick={() => setMode(m)}
                >
                  {m === "original" ? "Original" : "Revised"}
                </button>
              ))}
            </div>
          )}
          <label className="wb-check-inline">
            <input
              type="checkbox"
              checked={showAnnotations}
              onChange={(e) => onToggleAnnotations(e.target.checked)}
            />
            <span>Annotations</span>
          </label>
        </div>
      </div>

      {/* Pinned Conflict Comparator Strip */}
      {activeConflict && !stripDismissed && (
        <div className="wb-conflict-strip" role="region" aria-label="Conflict comparison">
          <div className="wb-conflict-head">
            <strong>{activeConflict.title || "Cross-clause contradiction"}</strong>
            <button type="button" className="text-btn wb-mini-link" onClick={() => setStripDismissed(true)}>
              Hide
            </button>
          </div>
          <div className="wb-conflict-grid">
            {[
              { idx: activeConflict.clauseAIndex, excerpt: activeConflict.clauseAExcerpt, val: activeConflict.valueA },
              { idx: activeConflict.clauseBIndex, excerpt: activeConflict.clauseBExcerpt, val: activeConflict.valueB },
            ].map((side, i) => (
              <div className="wb-conflict-card" key={i}>
                <div className="wb-conflict-card-head">
                  <span className="wb-mono">
                    {formatClauseRef({ heading: getClauseHeading(clauses, side.idx), clauseIndex: side.idx, short: true })}
                    {side.val != null ? ` · ${side.val}` : ""}
                  </span>
                  {Number.isInteger(side.idx) && (
                    <button type="button" className="text-btn wb-mini-link" onClick={() => jumpToClause(side.idx)}>
                      Jump ↓
                    </button>
                  )}
                </div>
                <p>{side.excerpt || "Excerpt unavailable."}</p>
              </div>
            ))}
          </div>
          {intervalStep && (
            <div className="wb-interval-bar">
              <span className="wb-interval-k">Interval Reasoning</span>
              <code className="wb-interval-expr">{intervalStep.compared}</code>
              <span className="wb-interval-note">{intervalStep.reason}</span>
            </div>
          )}
        </div>
      )}

      {/* Scrollable Paper Document */}
      <div className="wb-doc-scroll" ref={scrollRef}>
        <article className="wb-paper">
          <header className="wb-paper-head">
            <div className="wb-paper-kicker">{jurisdictionLabel} · {domainLabel}</div>
            <h1 className="wb-paper-title">{sourceLabel}</h1>
            <div className="wb-paper-sub">
              {mode === "revised"
                ? "Viewing re-analyzed revised contract wording."
                : "Extracted contract text with synchronized clause annotations."}
            </div>
          </header>

          {clauses.length > 0 ? (
            clauses.map((c) => {
              const sev = worstSeverity(flags, c.index);
              const isConflict = conflictClauseSet.has(c.index);
              const isActive = activeClauseSet.has(c.index);
              const rev = acceptedByClause.get(c.index);
              const showRev = Boolean(rev && showInlineRedlines);
              const headingLabel = formatClauseRef({ heading: c.heading, clauseIndex: c.index, pages: c.pages });
              const cls = [
                "wb-clause",
                showAnnotations && sev === "high" ? "is-high" : "",
                showAnnotations && sev === "medium" ? "is-med" : "",
                showAnnotations && isConflict ? "is-conflict" : "",
                isActive ? "is-active" : "",
              ].filter(Boolean).join(" ");

              return (
                <div
                  key={c.index}
                  ref={(el) => {
                    if (el) clauseRefs.current.set(c.index, el);
                    else clauseRefs.current.delete(c.index);
                  }}
                  role="button"
                  tabIndex={0}
                  className={cls}
                  onClick={() => onSelectClause?.(c.index)}
                  onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && onSelectClause?.(c.index)}
                >
                  <div className="wb-clause-head">
                    <span className="wb-clause-title">{headingLabel}</span>
                    {showAnnotations && (
                      <span className="wb-clause-tags">
                        {sev === "high" && <span className="wb-mini-badge is-high">High Risk</span>}
                        {sev === "medium" && <span className="wb-mini-badge is-med">Medium</span>}
                        {isConflict && <span className="wb-mini-badge is-conflict">Conflict</span>}
                        {rev && <span className="wb-mini-badge is-edited">{showRev ? "Inline Redline" : "Revision Staged"}</span>}
                      </span>
                    )}
                  </div>
                  <div className="wb-clause-body">
                    {showRev ? (
                      <>
                        <del className="wb-inline-del">{c.text}</del>
                        <ins className="wb-inline-ins">{rev.proposedText}</ins>
                      </>
                    ) : showAnnotations ? (
                      renderMatchedText(c.text, spansByClause.get(c.index))
                    ) : (
                      unwrapPdfLines(c.text)
                    )}
                  </div>
                </div>
              );
            })
          ) : text ? (
            <pre className="wb-raw-text">{text}</pre>
          ) : (
            <div className="wb-empty-doc">Contract text is not available in this report.</div>
          )}
        </article>
      </div>
    </section>
  );
}
