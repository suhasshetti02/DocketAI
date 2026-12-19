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

export function RedlineDiffDrawer({ flag, clauseText, scope, accepted, onAccept, onRevert, onClose }) {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [suggestion, setSuggestion] = useState(null);
  const [editing, setEditing] = useState(false);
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
        clauseIndex: flag.clauseIndex,
        clauseText,
        clauseType: flag.clauseType || "Unclassified",
        riskTitle: flag.title,
        recommendation: flag.recommendation || "",
        citation: flag.citationLabel || null,
        signal: controller.signal,
      });
      if (abortRef.current !== controller) return; // superseded by a newer request
      setSuggestion(res);
      setDraft(res.proposedText);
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
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const edited = suggestion && draft.trim() !== suggestion.proposedText.trim();
  const tokens =
    suggestion && edited ? wordDiff(suggestion.originalText, draft) : suggestion?.diffTokens || [];

  const accept = () => {
    onAccept({
      clauseIndex: flag.clauseIndex,
      originalText: suggestion.originalText,
      proposedText: draft.trim() || suggestion.proposedText,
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
          <DiffText tokens={tokens} />
          {edited && <div className="rl-note">Showing diff against your edited wording.</div>}
          {suggestion.rationale && (
            <p className="redline-rationale"><strong>Rationale:</strong> {suggestion.rationale}</p>
          )}

          {editing && (
            <div className="control-group">
              <label className="field-label" htmlFor={`rl-edit-${flag.id}`}>Edit Proposed Wording</label>
              <textarea
                id={`rl-edit-${flag.id}`}
                rows={6}
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
              />
            </div>
          )}

          <div className="redline-actions">
            <button type="button" className="primary-btn sm" onClick={accept} disabled={!draft.trim()}>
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
                setDraft(suggestion.proposedText);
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
}) {
  const [busy, setBusy] = useState(null); // "reanalyze" | "export" | null
  const [error, setError] = useState(null);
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
      onReanalyzed(res);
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
          accepted revision{acceptedRevisions.length === 1 ? "" : "s"}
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

      {error && <div className="redline-error" role="alert">{error}</div>}
    </section>
  );
}

export default RedlineDiffDrawer;
