import { useEffect, useRef, useState } from "react";
import {
  downloadRedlineDocx,
  exportRedlineDocx,
  reanalyzeContract,
  requestRedline,
} from "../api/client";

/** Minimal word-level LCS diff, used only to preview user-edited wording. */
function wordDiff(before, after) {
  const a = before.split(/(\s+)/).filter(Boolean);
  const b = after.split(/(\s+)/).filter(Boolean);
  if (a.length * b.length > 1_000_000) return [{ op: "delete", text: before }, { op: "insert", text: after }];
  const dp = Array.from({ length: a.length + 1 }, () => new Uint16Array(b.length + 1));
  for (let i = a.length - 1; i >= 0; i -= 1) {
    for (let j = b.length - 1; j >= 0; j -= 1) {
      dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
    }
  }
  const out = [];
  let i = 0;
  let j = 0;
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) {
      out.push({ op: "equal", text: a[i] });
      i += 1;
      j += 1;
    } else if (dp[i + 1][j] >= dp[i][j + 1]) {
      out.push({ op: "delete", text: a[i] });
      i += 1;
    } else {
      out.push({ op: "insert", text: b[j] });
      j += 1;
    }
  }
  while (i < a.length) out.push({ op: "delete", text: a[i++] });
  while (j < b.length) out.push({ op: "insert", text: b[j++] });
  return out;
}

function DiffText({ tokens }) {
  return (
    <p className="redline-diff">
      {tokens.map((t, i) => {
        const op = t.op || t.type || "equal";
        const text = t.text ?? "";
        if (op === "delete") return <del key={i} className="rl-del">{text}</del>;
        if (op === "insert") return <ins key={i} className="rl-ins">{text}</ins>;
        return <span key={i}>{text}</span>;
      })}
    </p>
  );
}

export function RedlineDiffDrawer({ flag, clauseText, scope, accepted, onAccept, onRevert, onClose, onAsk }) {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [suggestion, setSuggestion] = useState(null);
  const [editing, setEditing] = useState(false);
  const [compareMode, setCompareMode] = useState("inline"); // "inline" | "stacked" | "side"
  const [approved, setApproved] = useState(false);
  const [draft, setDraft] = useState("");
  const abortRef = useRef(null);

  const load = async () => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setLoading(true);
    setError(null);
    try {
      const res = await requestRedline({
        ...scope,
        clauseIndex: flag.clauseIndex, startChar: flag.startChar, endChar: flag.endChar,
        clauseText,
        clauseType: flag.clauseType || "Unclassified",
        riskTitle: flag.title,
        recommendation: flag.recommendation || "",
        citation: flag.citationLabel || null,
        signal: controller.signal,
      });
      if (abortRef.current !== controller) return; // superseded by a newer request
      setSuggestion(res);
      setDraft(accepted?.proposedText ?? res.proposedText);
      if (
        !accepted &&
        res.proposedText?.trim() === res.originalText?.trim()
      ) {
        setEditing(true);
      }
      setApproved(false);
    } catch (err) {
      if (abortRef.current !== controller) return;
      setError(err.message || "Could not generate a redline.");
    } finally {
      if (abortRef.current === controller) setLoading(false);
    }
  };

  useEffect(() => {
    load();
    return () => abortRef.current?.abort();
    // Load once per mount; the drawer is remounted per flag.
    // Note: in React 18 dev StrictMode, the intentional double-mount aborts the
    // first in-flight request (logged by browsers as net::ERR_ABORTED); production builds execute once.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const edited = suggestion && draft.trim() !== suggestion.proposedText.trim();
  const isIdentical = Boolean(suggestion && draft.trim() === suggestion.originalText.trim());
  const draftPlaceholders = (draft || "").match(/\[[^\]]*(?:reference|confirm|insert|tbd|amount|cap|clause|specify)[^\]]*\]/gi) || [];
  const hasPlaceholders = draftPlaceholders.length > 0;
  const changes = suggestion?.materialChanges;
  const needsApproval = !isIdentical && (edited || hasPlaceholders || changes?.removed?.length > 0 || changes?.added?.length > 0);
  const tokens =
    suggestion && edited ? wordDiff(suggestion.originalText, draft) : suggestion?.diffTokens || [];

  const accept = () => {
    onAccept({
      clauseIndex: flag.clauseIndex,
      originalText: suggestion.originalText,
      proposedText: draft.trim(),
      documentId: scope.documentId, documentVersion: scope.documentVersion,
      approvedMaterialText: approved ? draft.trim() : null,
      startChar: flag.startChar ?? null,
      endChar: flag.endChar ?? null,
      rationale: suggestion.rationale,
      citation: flag.citationLabel || null,
    });
  };

  return (
    <div className="redline-drawer no-print">
      <div className="redline-drawer-head">
        <strong>Suggested Redline</strong>
        {suggestion && (
          <span className={`rl-source ${suggestion.source === "gemini" ? "is-gemini" : ""}`}>
            {suggestion.source === "gemini" ? "Gemini Refined" : "Deterministic Rule"}
          </span>
        )}
        {accepted && <span className="rl-accepted-badge">Accepted</span>}
        <button type="button" className="text-btn" onClick={onClose}>Close</button>
      </div>

      {loading && (
        <div className="redline-loading" role="status">
          <span className="spinner" aria-hidden="true" /> Generating redline…
        </div>
      )}

      {error && (
        <div className="redline-error" role="alert">
          {error}{" "}
          <button type="button" className="text-btn" onClick={load}>Retry</button>
        </div>
      )}

      {suggestion && !loading && (
        <>
          {isIdentical && (
            <div className="rl-manual-banner" role="alert">
              <strong>Manual revision required</strong>
              <span>No safe automatic edit was generated. Edit the wording below before accepting.</span>
            </div>
          )}

          {!isIdentical && hasPlaceholders && (
            <div className="rl-manual-banner" role="alert">
              <strong>Incomplete proposal — confirmation required</strong>
              <span>
                Contains unresolved placeholder(s): {draftPlaceholders.join(" · ")}. Replace them or acknowledge before accepting.
              </span>
            </div>
          )}

          <div className="rl-mode-bar" role="group" aria-label="Diff view mode">
            <button
              type="button"
              className={`rl-mode-btn ${compareMode === "inline" ? "active" : ""}`}
              onClick={() => setCompareMode("inline")}
            >
              Inline Diff
            </button>
            <button
              type="button"
              className={`rl-mode-btn ${compareMode === "stacked" ? "active" : ""}`}
              onClick={() => setCompareMode("stacked")}
            >
              Original / Proposed
            </button>
          </div>

          {compareMode === "inline" ? (
            <DiffText tokens={isIdentical ? [{ op: "equal", text: suggestion.originalText }] : tokens} />
          ) : (
            <div className="revision-columns is-stacked">
              <div><strong>Original</strong><p>{suggestion.originalText}</p></div>
              <div className={isIdentical ? "is-unchanged-col" : "is-proposed-col"}>
                <strong>{isIdentical ? "Proposed (unchanged)" : "Proposed"}</strong>
                <p>{draft}</p>
              </div>
            </div>
          )}
          {onAsk && <button type="button" className="text-btn" onClick={() => onAsk(flag.clauseIndex)}>Ask Docket about negotiating this clause</button>}
          {edited && <div className="rl-note">Showing diff against your edited wording.</div>}
          {suggestion.rationale && (
            <p className="redline-rationale"><strong>Rationale:</strong> {suggestion.rationale}</p>
          )}

          {suggestion.protectedTerms?.length > 0 && (
            <details className="clause-facts"><summary>Protected terms</summary>
              <p>{suggestion.protectedTerms.join(" · ")}</p>
            </details>
          )}
          {suggestion.remainingRisks?.map((risk) => <p className="rl-note" key={risk}>{risk}</p>)}
          {!edited && changes?.removed?.length > 0 && <p role="alert">Removed · {changes.removed.join(" · ")}</p>}
          {!edited && changes?.added?.length > 0 && <p role="alert">Added · {changes.added.join(" · ")}</p>}
          {needsApproval && (
            <label className="rl-note"><input type="checkbox" checked={approved}
              onChange={(e) => setApproved(e.target.checked)} /> I reviewed the diff and approve all material changes in this exact wording.</label>
          )}
          {editing && (
            <div className="control-group">
              <label className="field-label" htmlFor={`rl-edit-${flag.id}`}>Edit Proposed Wording</label>
              <textarea
                id={`rl-edit-${flag.id}`}
                rows={6}
                value={draft}
                maxLength={100000} onChange={(e) => { setApproved(false); setDraft(e.target.value); }}
              />
            </div>
          )}

          <div className="redline-actions">
            <button type="button" className="primary-btn sm" onClick={accept} disabled={!draft.trim() || draft.trim() === suggestion.originalText || (needsApproval && !approved)}>
              {accepted ? "Update Accepted Revision" : "Accept Revision"}
            </button>
            <button type="button" className="secondary-btn sm" onClick={() => setEditing((v) => !v)}>
              {editing ? "Hide Editor" : "Edit Proposed Wording"}
            </button>
            <button
              type="button"
              className="secondary-btn sm"
              onClick={() => {
                onRevert(flag.clauseIndex);
                onClose();
                setDraft(suggestion.proposedText);
                setApproved(false);
              }}
            >
              Reject / Revert
            </button>
          </div>

          {suggestion.disclaimer && <div className="redline-disclaimer">{suggestion.disclaimer}</div>}
        </>
      )}
    </div>
  );
}

function DeltaCell({ label, before, after }) {
  const diff = after - before;
  const tone = diff < 0 ? "is-better" : diff > 0 ? "is-worse" : "";
  return (
    <div className={`delta-cell ${tone}`}>
      <span className="delta-label">{label}</span>
      <span className="delta-values">
        {before} <span aria-hidden="true">→</span> {after}
        <span className="delta-diff">({diff > 0 ? `+${diff}` : diff})</span>
      </span>
    </div>
  );
}

export function RedlineActionBar({
  scope,
  contractText,
  acceptedRevisions,
  delta,
  isReanalyzed,
  onReanalyzed,
  onRevertOriginal,
  onDiscard,
  applied,
  onApply,
}) {
  const [busy, setBusy] = useState(null); // "reanalyze" | "export" | null
  const [error, setError] = useState(null);
  const current = useRef(acceptedRevisions);
  current.current = acceptedRevisions;
  const canRun = acceptedRevisions.length > 0 && Boolean(contractText);

  const run = async (kind, task) => {
    setBusy(kind);
    setError(null);
    try {
      await task();
    } catch (err) {
      setError(err.message || "Request failed.");
    } finally {
      setBusy(null);
    }
  };

  const reanalyze = () =>
    run("reanalyze", async () => {
      const res = await reanalyzeContract({ ...scope, contractText, acceptedRevisions });
      if (current.current === acceptedRevisions) onReanalyzed(res);
    });

  const exportDocx = () =>
    run("export", async () => {
      const blob = await exportRedlineDocx({
        ...scope,
        contractText,
        acceptedRevisions,
        delta: delta || null,
      });
      downloadRedlineDocx(blob);
    });

  return (
    <section className="redline-bar no-print" aria-label="Accepted redlines">
      <div className="redline-bar-row">
        <div className="redline-bar-count">
          <strong>{acceptedRevisions.length}</strong>{" "}
          {applied ? "applied" : "staged"} revision{acceptedRevisions.length === 1 ? "" : "s"}
        </div>
        <div className="redline-bar-actions">
          <button
            type="button"
            className="primary-btn sm"
            disabled={!canRun || busy !== null}
            onClick={reanalyze}
          >
            {busy === "reanalyze" ? "Re-analyzing…" : "Re-Analyze Accepted Edits"}
          </button>
          <button
            type="button"
            className="secondary-btn sm"
            disabled={!canRun || busy !== null}
            onClick={exportDocx}
          >
            {busy === "export" ? "Exporting…" : "Export Tracked .docx"}
          </button>
          {isReanalyzed && !applied && <button type="button" className="primary-btn sm" onClick={onApply}>Apply preview</button>}
          {onDiscard && <button type="button" className="secondary-btn sm" onClick={onDiscard}>Discard edits</button>}
          {isReanalyzed && (
            <button type="button" className="secondary-btn sm" onClick={onRevertOriginal}>
              Revert to Original Report
            </button>
          )}
        </div>
      </div>

      {delta && (
        <div className="delta-strip" role="status" aria-label="Before and after risk delta">
          <DeltaCell label="High Risk" before={delta.highBefore ?? 0} after={delta.highAfter ?? 0} />
          <DeltaCell label="Medium" before={delta.mediumBefore ?? 0} after={delta.mediumAfter ?? 0} />
          <DeltaCell label="Conflicts" before={delta.conflictsBefore ?? 0} after={delta.conflictsAfter ?? 0} />
        </div>
      )}

      {delta?.introduced && (
        <div className="revision-comparison">
          <strong>{applied ? "Applied to this session" : "What-if preview"} · original → revised</strong>
          {delta.introduced.length > 0 && <p role="alert">New or changed risks · {delta.introduced.join(" / ")}</p>}
          <p>Resolved or reclassified · {delta.resolved.join(" / ") || "None"}</p>
          <p>Missing protections · {delta.missingBefore.join(", ") || "None"} → {delta.missingAfter.join(", ") || "None"}</p>
          <p>Party exposure · high {delta.exposureBefore.high ?? 0} → {delta.exposureAfter.high ?? 0},
            medium {delta.exposureBefore.medium ?? 0} → {delta.exposureAfter.medium ?? 0}</p>
          {["money", "deadlines"].map((key) => (
            <p key={key}>{key === "money" ? "Financial amounts" : "Deadlines"} ·
              {" "}{delta[key + "Removed"].join(", ") || "—"} → {delta[key + "Added"].join(", ") || "—"}</p>
          ))}
          {(delta.conflictsAfter > 0 || delta.highAfter > 0 || delta.mediumAfter > 0) &&
            <p role="alert">Unresolved findings remain. Review the revised report.</p>}
          {delta.impactAnalysis && (
            <details className="clause-facts">
              <summary>Detailed impact analysis</summary>
              <p><strong>Resolved conflicts:</strong> {delta.impactAnalysis.resolvedConflicts?.join(" · ") || "None"}</p>
              <p><strong>Remaining conflicts:</strong> {delta.impactAnalysis.remainingConflicts?.join(" · ") || "None"}</p>
              {delta.impactAnalysis.newConflicts?.length > 0 && (
                <p role="alert"><strong>New conflicts introduced:</strong> {delta.impactAnalysis.newConflicts.join(" · ")}</p>
              )}
              {delta.impactAnalysis.removedExceptions?.length > 0 && (
                <p role="alert"><strong>Removed exceptions:</strong> {delta.impactAnalysis.removedExceptions.join(" · ")}</p>
              )}
              {delta.impactAnalysis.residualRisks?.length > 0 && (
                <p><strong>Residual risks:</strong> {delta.impactAnalysis.residualRisks.slice(0, 6).join(" · ")}</p>
              )}
            </details>
          )}
          <p>Export tracked changes before applying. Applying starts a new working version in this session.</p>
          <p>Screening changes do not establish safety or enforceability. Renumbering may affect matching.</p>
        </div>
      )}
      {error && <div className="redline-error" role="alert">{error}</div>}
    </section>
  );
}

export default RedlineDiffDrawer;
