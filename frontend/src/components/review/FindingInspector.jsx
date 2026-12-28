import { useEffect, useState } from "react";
import { formatClauseRef, getClauseHeading } from "../../utils/clauseLabel";
import { RedlineDiffDrawer } from "../RedlineDiffDrawer";
import { ScaleIcon } from "../Icons";

const EVIDENCE_LABELS = {
  direct_support: "Direct Support",
  partial_support: "Partial Support",
  contextual_reference: "Contextual Reference",
  insufficient_evidence: "Insufficient Evidence",
  evidence_unavailable: "Evidence Unavailable",
};

const STATUS_OPTIONS = [
  { id: "unreviewed", label: "Unreviewed" },
  { id: "reviewed", label: "Reviewed" },
  { id: "needs_negotiation", label: "Needs negotiation" },
];

function humanize(val) {
  return String(val || "").replaceAll("_", " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

export default function FindingInspector({
  item,
  report,
  clauses = [],
  partyRole = "neutral",
  tab,
  onTabChange,
  reviewStatus,
  onReviewStatusChange,
  acceptedRevision,
  redlineEnabled,
  onAcceptRevision,
  onRevertRevision,
  onStep,
  onLocate,
  onTraceClause,
  onTraceConflict,
  onAskFinding,
}) {
  const [diagOpen, setDiagOpen] = useState(false);

  const flag = item?.flag || null;
  const conflict = item?.conflict || null;
  const hasEvidenceTab = Boolean(flag?.citationText || flag?.citations?.length || flag?.evidenceReason);
  const canRedline = Boolean(
    flag &&
      redlineEnabled &&
      ["high", "medium"].includes(flag.baseSeverity ?? flag.severity) &&
      Number.isInteger(flag.clauseIndex)
  );

  // If the user switches to a finding without the current tab, fall back cleanly to analysis
  useEffect(() => {
    if (tab === "redline" && !canRedline) onTabChange("analysis");
    if (tab === "evidence" && !hasEvidenceTab && !conflict) onTabChange("analysis");
  }, [item?.key, tab, canRedline, hasEvidenceTab, conflict, onTabChange]);

  if (!item) {
    return (
      <aside className="wb-inspector no-print" aria-label="Analysis inspector">
        <div className="wb-inspector-empty">
          <strong>Select a finding or clause</strong>
          <p>Choose an item from the left navigator or click any highlighted clause in the document to inspect analysis, statutory evidence, or redlines.</p>
        </div>
      </aside>
    );
  }

  const sev = item.severity || "low";
  const sevClass =
    item.group === "conflict"
      ? "is-conflict"
      : sev === "high"
      ? "is-high"
      : sev === "medium" || item.group === "missing"
      ? "is-med"
      : sev === "uncertain"
      ? "is-uncertain"
      : "is-low";

  const citations = Array.isArray(flag?.citations) ? flag.citations : [];
  const topCitation = flag ? citations.find((c) => c.nodeId === flag.citationId) ?? citations[0] : null;
  const amendments = Array.isArray(topCitation?.amendmentNotices) ? topCitation.amendmentNotices : [];
  const roleAware = partyRole && partyRole !== "neutral";
  const clauseText =
    flag?.clauseText ||
    (Number.isInteger(item.clauseIndex)
      ? clauses.find((c) => c.index === item.clauseIndex)?.text || ""
      : "");

  const statueCount = citations.length || (flag?.citationText ? 1 : 0);

  return (
    <aside className="wb-inspector no-print" aria-label="Analysis inspector">
      {/* Compact Header */}
      <div className="wb-insp-head">
        <div className="wb-insp-top">
          <span className="wb-insp-ref">{item.clauseRef}{item.stage ? ` · ${item.stage}` : ""}</span>
          <div className="wb-insp-arrows">
            <button type="button" className="wb-arrow-btn" onClick={() => onStep(-1)} title="Previous finding (K)" aria-label="Previous finding">↑</button>
            <button type="button" className="wb-arrow-btn" onClick={() => onStep(1)} title="Next finding (J)" aria-label="Next finding">↓</button>
          </div>
        </div>
        <h3 className="wb-insp-title">{item.title}</h3>
        <div className="wb-insp-pills">
          <span className={`wb-sev-pill ${sevClass}`}>
            {item.group === "conflict"
              ? "Conflict"
              : item.group === "missing"
              ? "Missing Protection"
              : humanize(sev)}
          </span>
          {roleAware && flag?.exposureSeverity && (
            <span className="wb-neutral-pill">
              Your exposure: {humanize(flag.exposureSeverity)}
            </span>
          )}
          <select
            className="wb-status-select"
            aria-label="Review status"
            value={reviewStatus || "unreviewed"}
            onChange={(e) => onReviewStatusChange(item.key, e.target.value)}
          >
            {STATUS_OPTIONS.map((o) => (
              <option key={o.id} value={o.id}>{o.label}</option>
            ))}
          </select>
        </div>
      </div>

      {/* Contextual Tabs */}
      <div className="wb-insp-tabs" role="tablist" aria-label="Inspector sections">
        <button
          type="button"
          role="tab"
          aria-selected={tab === "analysis"}
          className={`wb-tab-btn ${tab === "analysis" ? "active" : ""}`}
          onClick={() => onTabChange("analysis")}
        >
          Analysis
        </button>
        {(hasEvidenceTab || conflict) && (
          <button
            type="button"
            role="tab"
            aria-selected={tab === "evidence"}
            className={`wb-tab-btn ${tab === "evidence" ? "active" : ""}`}
            onClick={() => onTabChange("evidence")}
          >
            Evidence {statueCount > 0 && <span className="wb-tab-count">{statueCount}</span>}
          </button>
        )}
        {canRedline && (
          <button
            type="button"
            role="tab"
            aria-selected={tab === "redline"}
            className={`wb-tab-btn ${tab === "redline" ? "active" : ""}`}
            onClick={() => onTabChange("redline")}
          >
            {acceptedRevision ? "Redline ✓" : "Redline"}
          </button>
        )}
      </div>

      {/* Scrollable Body */}
      <div className="wb-insp-body">
        {tab === "analysis" && (
          <>
            {conflict ? (
              <>
                <div className="wb-card wb-card-accent">
                  <div className="wb-sec-k">Conflict Assessment</div>
                  <p>{conflict.description}</p>
                </div>
                {conflict.suggestedResolution && (
                  <div className="wb-action-box">
                    <div className="wb-sec-k">Suggested Resolution</div>
                    <p>{conflict.suggestedResolution}</p>
                  </div>
                )}
                <div className="wb-card">
                  <div className="wb-sec-k">Connected Clauses</div>
                  <div className="wb-conn-list">
                    {[
                      { idx: conflict.clauseAIndex, val: conflict.valueA },
                      { idx: conflict.clauseBIndex, val: conflict.valueB },
                    ].map((s, i) => (
                      <button
                        key={i}
                        type="button"
                        className="wb-conn-chip"
                        onClick={() => Number.isInteger(s.idx) && onLocate(s.idx)}
                      >
                        {formatClauseRef({ heading: getClauseHeading(clauses, s.idx), clauseIndex: s.idx, short: true })}
                        {s.val != null ? ` · ${s.val}` : ""} ↗
                      </button>
                    ))}
                  </div>
                </div>
                {Array.isArray(conflict.reasoningTrace) && conflict.reasoningTrace.length > 0 && (
                  <details className="wb-accordion">
                    <summary>Why flagged · {humanize(conflict.reasoningClassification || conflict.assessment || "reasoning trace")}</summary>
                    <div className="wb-accordion-body">
                      {conflict.reasoningTrace.map((st, idx) => (
                        <div className="wb-trace-step" key={idx}>
                          <span className="wb-trace-k">{humanize(st.step)}</span>
                          <code className="wb-trace-cmp">{st.compared}</code>
                          <p>{st.reason}</p>
                        </div>
                      ))}
                    </div>
                  </details>
                )}
              </>
            ) : item.group === "missing" ? (
              <>
                <div className="wb-card wb-card-accent">
                  <div className="wb-sec-k">Checklist Gap</div>
                  <p>
                    Expected domain provision <strong>{item.title}</strong> was not detected in the extracted contract headings or body text. No source excerpt is shown because this clause does not exist in the uploaded agreement.
                  </p>
                </div>
                {item.missingEntry?.requirementLevel && (
                  <table className="wb-meta-table">
                    <tbody>
                      <tr><td>Requirement Level</td><td>{humanize(item.missingEntry.requirementLevel)}</td></tr>
                      <tr><td>Jurisdiction</td><td>{String(report.jurisdiction || "").toUpperCase()}</td></tr>
                    </tbody>
                  </table>
                )}
              </>
            ) : flag ? (
              <>
                {(() => {
                  const cleanExplanation = String(flag.explanation || flag.body || "").split("Retrieved statutory reference:")[0].trim();
                  const recText = String(flag.recommendation || "").trim();
                  const showRec = Boolean(recText && recText.toLowerCase() !== cleanExplanation.toLowerCase());
                  return (
                    <>
                      <div className="wb-card">
                        <div className="wb-sec-k">
                          {flag.explanationSource === "gemini" ? "AI Interpretation · Verify" : "Assessment"}
                        </div>
                        <p>{cleanExplanation}</p>
                      </div>
                      {roleAware && flag.roleImpactSummary && flag.roleImpactSummary.trim() !== cleanExplanation && (
                        <div className="wb-card wb-card-accent">
                          <div className="wb-sec-k">Impact on Your Perspective</div>
                          <p>{flag.roleImpactSummary}</p>
                        </div>
                      )}
                      {showRec && (
                        <div className="wb-action-box">
                          <div className="wb-sec-k">Recommended Action</div>
                          <p>{recText}</p>
                        </div>
                      )}
                    </>
                  );
                })()}
                <details className="wb-accordion">
                  <summary>Why flagged &amp; clause metadata</summary>
                  <div className="wb-accordion-body">
                    <table className="wb-meta-table" style={{ marginBottom: 8 }}>
                      <tbody>
                        <tr><td>Category</td><td>{(Array.isArray(flag.clauseTypes) ? flag.clauseTypes : [flag.clauseType]).filter(Boolean).join(" · ") || "General"}</td></tr>
                        <tr><td>Inherent Risk</td><td>{humanize(flag.baseSeverity ?? flag.severity)}</td></tr>
                        {flag.disadvantages && <tr><td>Primary Exposure</td><td>{humanize(flag.disadvantages)}</td></tr>}
                        {flag.riskStandard && <tr><td>Allocation Basis</td><td>{humanize(flag.riskStandard)}</td></tr>}
                      </tbody>
                    </table>
                    <div className="wb-accordion-box" style={{ marginBottom: 0 }}>
                      <button
                        type="button"
                        className="wb-acc-trigger"
                        aria-expanded={diagOpen}
                        onClick={() => setDiagOpen((v) => !v)}
                      >
                        <span>Technical &amp; Retrieval Diagnostics</span>
                        <span>{diagOpen ? "▾" : "▸"}</span>
                      </button>
                      {diagOpen && (
                        <div className="wb-diag-grid">
                          <div><span>Rule Weight</span><strong>{flag.confidence?.toFixed(2) ?? "—"}</strong></div>
                          <div><span>Class Weight</span><strong>{flag.classificationWeight?.toFixed(2) ?? "—"}</strong></div>
                          <div><span>Graph Rank</span><strong>{topCitation?.retrievalSignals?.graphRank ? `#${topCitation.retrievalSignals.graphRank}` : "—"}</strong></div>
                          <div><span>BM25 / Vector</span><strong>{topCitation?.retrievalSignals?.bm25Rank ? `#${topCitation.retrievalSignals.bm25Rank}` : "—"} / {topCitation?.retrievalSignals?.vectorRank ? `#${topCitation.retrievalSignals.vectorRank}` : "—"}</strong></div>
                        </div>
                      )}
                    </div>
                  </div>
                </details>
              </>
            ) : null}
          </>
        )}

        {tab === "evidence" && (
          <>
            {conflict ? (
              <div className="wb-card">
                <div className="wb-sec-k">Cross-Clause Excerpts</div>
                <p><strong>A:</strong> “{conflict.clauseAExcerpt || "Unavailable"}”</p>
                <p style={{ marginTop: 8 }}><strong>B:</strong> “{conflict.clauseBExcerpt || "Unavailable"}”</p>
              </div>
            ) : flag?.citationText ? (
              <div className="wb-statute-card">
                <div className="wb-statute-head">
                  <span className="wb-statute-badge">
                    {EVIDENCE_LABELS[flag.evidenceStatus] || "Contextual Reference"}
                  </span>
                  <code className="wb-statute-code">{flag.citationId || report.jurisdiction.toUpperCase()}</code>
                </div>
                <div className="wb-statute-title">
                  <ScaleIcon size={13} /> {flag.citationLabel || "Matched Statute"}
                </div>
                {flag.evidenceReason && <p className="wb-statute-note">{flag.evidenceReason}</p>}
                {flag.supportingExcerpt && flag.citationText.includes(flag.supportingExcerpt) && (
                  <div className="wb-excerpt-box">
                    <span className="wb-sec-k">Exact Supporting Excerpt</span>
                    <mark>{flag.supportingExcerpt}</mark>
                  </div>
                )}
                <blockquote className="wb-statute-quote">{flag.citationText}</blockquote>
                {amendments.length > 0 && (
                  <div className="wb-amend-box">
                    {amendments.map((n, i) => (
                      <div key={i}>
                        <strong>Amended / superseded by {n.targetTitle || n.targetNodeId}</strong>
                        {n.reason ? ` — ${n.reason}` : ""}
                      </div>
                    ))}
                  </div>
                )}
                {/^https?:\/\//i.test(topCitation?.sourceUrl || "") && (
                  <a
                    className="text-btn wb-mini-link"
                    href={topCitation.sourceUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    Open recorded source ↗
                  </a>
                )}
                <div className="wb-statute-disc">
                  Retrieved from jurisdiction-isolated {(flag.citationJurisdiction || report.jurisdiction).toUpperCase()} corpus ({flag.citationSource || "hybrid"}). Verify against consolidated legislation.
                </div>
              </div>
            ) : (
              <div className="wb-card">
                <div className="wb-sec-k">Evidence Unavailable</div>
                <p>No verified statutory passage matched this provision in the {String(report.jurisdiction || "").toUpperCase()} corpus.</p>
              </div>
            )}
          </>
        )}

        {tab === "redline" && canRedline && (
          <RedlineDiffDrawer
            key={flag.id}
            flag={flag}
            clauseText={clauseText}
            scope={{
              jurisdiction: report.jurisdiction,
              documentId: report.documentId,
              documentVersion: report.documentVersion,
              domain: report.domain,
              partyRole: partyRole || "neutral",
            }}
            accepted={acceptedRevision}
            onAccept={onAcceptRevision}
            onRevert={onRevertRevision}
            onClose={() => onTabChange("analysis")}
            onAsk={(idx) => onAskFinding(idx, flag)}
          />
        )}
      </div>

      {/* Sticky Footer Actions */}
      <div className="wb-insp-foot">
        {conflict ? (
          <button type="button" className="secondary-btn sm" onClick={() => onTraceConflict(conflict)}>
            Trace in Graph
          </button>
        ) : Number.isInteger(item.clauseIndex) ? (
          <button type="button" className="secondary-btn sm" onClick={() => onTraceClause(item.clauseIndex)}>
            Trace in Graph
          </button>
        ) : null}

        {canRedline && tab !== "redline" && (
          <button type="button" className="secondary-btn sm" onClick={() => onTabChange("redline")}>
            {acceptedRevision ? "Revision ✓" : "Suggest Redline"}
          </button>
        )}

        <button
          type="button"
          className="primary-btn sm"
          onClick={() => onAskFinding(item.clauseIndex, flag, conflict)}
        >
          {conflict ? "Ask about conflict" : "Ask about this clause"}
        </button>
      </div>
    </aside>
  );
}
