import { useState } from "react";
import { ChevronDownIcon, ScaleIcon } from "./Icons";
import { RedlineDiffDrawer } from "./RedlineDiffDrawer";

export const SEVERITY_CONFIG = {
  high: { label: "High Risk", badge: "HIGH RISK", className: "sev-high" },
  medium: { label: "Medium Risk", badge: "MEDIUM RISK", className: "sev-medium" },
  low: { label: "Low / Balanced", badge: "LOW / BALANCED", className: "sev-low" },
  uncertain: { label: "Uncertain", badge: "UNCERTAIN", className: "sev-uncertain" },
  missing: { label: "Low Signal", badge: "LOW SIGNAL", className: "sev-low" },
};

const EXPOSURE_CONFIG = {
  adverse: { label: "Adverse", className: "exp-adverse" },
  unenforceable_risk: { label: "Unenforceable Risk", className: "exp-unenforceable" },
  favorable_to_you: { label: "Favorable to You", className: "exp-favorable" },
  balanced: { label: "Balanced", className: "exp-balanced" },
};

const EVIDENCE_CONFIG = {
  direct_support: { label: "Direct Support", className: "ev-direct" },
  partial_support: { label: "Partial Support", className: "ev-partial" },
  contextual_reference: { label: "Contextual Reference", className: "ev-context" },
  insufficient_evidence: { label: "Insufficient Evidence", className: "ev-insufficient" },
  evidence_unavailable: { label: "Evidence Unavailable", className: "ev-unavailable" },
};

function getAssessmentLabel(flag) {
  const hasEvidence = flag.evidenceStatus === "grounded" || Boolean(flag.citationText);
  if (flag.explanationSource === "gemini") {
    return hasEvidence
      ? "Gemini Explanation — Grounded in Retrieved Evidence"
      : "Gemini Explanation — Legal Evidence Unavailable";
  }
  return hasEvidence
    ? "Rule-Based Assessment — Supported by Retrieved Evidence"
    : "Rule-Based Assessment — Legal Evidence Unavailable";
}

function HighlightedText({ text, needle }) {
  const target = typeof needle === "string" ? needle.trim() : "";
  const at = target ? text.toLowerCase().indexOf(target.toLowerCase()) : -1;
  if (at < 0) return <>{text}</>;
  return (
    <>
      {text.slice(0, at)}
      <mark className="matched-span">{text.slice(at, at + target.length)}</mark>
      {text.slice(at + target.length)}
    </>
  );
}

function RetrievalPills({ signals }) {
  if (!signals) return null;
  const pills = [
    ["Graph", signals.graphRank],
    ["BM25", signals.bm25Rank],
    ["Vector", signals.vectorRank],
  ].filter(([, rank]) => Number.isInteger(rank));
  if (!pills.length) return null;
  return (
    <div className="retrieval-pills" aria-label="Retrieval provenance">
      {pills.map(([name, rank]) => (
        <span className="retrieval-pill" key={name}>{name} #{rank}</span>
      ))}
    </div>
  );
}

export default function FlagCard({
  flag,
  report,
  partyRole,
  selected,
  cardRef,
  clauseText,
  acceptedRevision,
  redlineEnabled,
  onLocate,
  onTrace,
  onAcceptRevision,
  onRevertRevision,
}) {
  const [citationOpen, setCitationOpen] = useState(false);
  const [redlineOpen, setRedlineOpen] = useState(false);

  const sev = SEVERITY_CONFIG[flag.severity] || SEVERITY_CONFIG.low;
  const extraTypes = Array.isArray(flag.clauseTypes) ? flag.clauseTypes : [flag.clauseType];
  const hasDistinctRec =
    flag.recommendation && flag.recommendation.trim() !== (flag.explanation || "").trim();

  const citations = Array.isArray(flag.citations) ? flag.citations : [];
  const topCitation = citations[0] || null;
  const amendments = Array.isArray(topCitation?.amendmentNotices) ? topCitation.amendmentNotices : [];

  const roleAware = partyRole && partyRole !== "neutral";
  const exposure = roleAware ? EXPOSURE_CONFIG[flag.exposureStatus] : null;
  const baseShifted = roleAware && flag.baseSeverity && flag.baseSeverity !== flag.severity;
  const evidence =
    EVIDENCE_CONFIG[flag.evidenceStatus] ||
    (flag.evidenceStatus === "grounded" ? EVIDENCE_CONFIG.direct_support : EVIDENCE_CONFIG.evidence_unavailable);

  const canRedline =
    redlineEnabled && (flag.severity === "high" || flag.severity === "medium") && Boolean(clauseText);
  const hasClauseIndex = typeof flag.clauseIndex === "number";

  return (
    <article
      ref={cardRef}
      className={`flag-card ${sev.className} ${selected ? "is-selected" : ""}`}
    >
      <div className="flag-card-top">
        <div className="flag-heading-group">
          {hasClauseIndex && (
            <span className="clause-num-tag">
              Clause {flag.clauseIndex + 1}
              {flag.heading ? ` · ${flag.heading}` : ""}
            </span>
          )}
          <h4 className="flag-card-title">{flag.title}</h4>
        </div>

        <div className="flag-badges-group">
          <span className="stage-badge">{flag.stageName}</span>
          {exposure && <span className={`exposure-badge ${exposure.className}`}>{exposure.label}</span>}
          <span className={`severity-badge ${sev.className}`}>{sev.badge}</span>
          {baseShifted && (
            <span className="base-severity-note">
              Base: {(SEVERITY_CONFIG[flag.baseSeverity]?.label || flag.baseSeverity).replace(" Risk", "")}
            </span>
          )}
        </div>
      </div>

      {roleAware && flag.roleImpactSummary && (
        <div className="role-impact">
          <strong>Your perspective:</strong> {flag.roleImpactSummary}
        </div>
      )}

      {flag.clauseText && (
        <blockquote className="clause-excerpt">
          <span className="clause-excerpt-label">Extracted Clause Text</span>
          <p>
            <HighlightedText text={flag.clauseText} needle={flag.matchedSpan} />
          </p>
        </blockquote>
      )}

      <div className="assessment-box">
        <div className="assessment-label">{getAssessmentLabel(flag)}</div>
        <p className="assessment-text">{flag.explanation}</p>
        {hasDistinctRec && (
          <p className="assessment-rec">
            <strong>Suggested Review Action:</strong> {flag.recommendation}
          </p>
        )}
      </div>

      <div className="flag-metadata-row">
        <div className="meta-kv">
          <span className="meta-k">Classified Category</span>
          <span className="meta-v">{extraTypes.join(" · ")}</span>
        </div>
        {flag.disadvantages && (
          <div className="meta-kv">
            <span className="meta-k">Primary Exposure</span>
            <span className="meta-v capitalize">{flag.disadvantages}</span>
          </div>
        )}
        {flag.riskStandard && (
          <div className="meta-kv">
            <span className="meta-k">Allocation Basis</span>
            <span className="meta-v capitalize">{flag.riskStandard}</span>
          </div>
        )}
        <div className="meta-kv">
          <span className="meta-k">Heuristic Rule Weight</span>
          <span className="meta-v mono">{Math.round((flag.confidence ?? 0.5) * 100)}%</span>
        </div>
      </div>

      <div className="evidence-row">
        <span className={`evidence-badge ${evidence.className}`}>{evidence.label}</span>
        <RetrievalPills signals={topCitation?.retrievalSignals} />
      </div>
      {flag.evidenceReason && <p className="evidence-reason">{flag.evidenceReason}</p>}

      {flag.citationText ? (
        <div className="citation-block">
          <button
            type="button"
            className="citation-toggle"
            aria-expanded={citationOpen}
            onClick={() => setCitationOpen((v) => !v)}
          >
            <span className="citation-toggle-left">
              <ScaleIcon size={14} />
              <span>
                Statutory Reference: <strong>{flag.citationLabel || "Matched Statute"}</strong>
              </span>
              {flag.citationId && <code className="citation-id-code">{flag.citationId}</code>}
            </span>
            <span className={`chevron no-print ${citationOpen ? "rotated" : ""}`}>
              <ChevronDownIcon size={15} />
            </span>
          </button>

          {flag.supportingExcerpt && (
            <div className="supporting-excerpt">
              <span className="supporting-excerpt-label">Supporting Excerpt</span>
              <mark>{flag.supportingExcerpt}</mark>
            </div>
          )}

          {amendments.length > 0 && (
            <div className="amendment-notice" role="note">
              {amendments.map((n, i) => (
                <div key={`${n.targetNodeId || i}`}>
                  <strong>Amended / superseded by {n.targetTitle || n.targetNodeId}</strong>
                  {n.reason ? <span> — {n.reason}</span> : null}
                </div>
              ))}
            </div>
          )}

          {/* Visible when expanded, and always expanded in print output. */}
          <div className={`citation-drawer ${citationOpen ? "" : "print-only-drawer"}`}>
            <div className="citation-quote">{flag.citationText}</div>
            <div className="citation-disclaimer">
              Retrieved from jurisdiction-isolated{" "}
              {(flag.citationJurisdiction || report.jurisdiction).toUpperCase()} corpus (
              {flag.citationSource === "graph" ? "Knowledge Graph REQUIRES link" : "Scoped lexical index"}).
              Verify against official consolidated legislation before signing.
            </div>
          </div>
        </div>
      ) : (
        <div className="citation-empty">
          Legal evidence unavailable in current {report.jurisdiction.toUpperCase()} corpus for this provision.
        </div>
      )}

      {(hasClauseIndex || canRedline) && (
        <div className="flag-actions no-print">
          {hasClauseIndex && (
            <button type="button" className="secondary-btn sm" onClick={() => onLocate(flag.clauseIndex)}>
              Locate in Contract
            </button>
          )}
          {hasClauseIndex && (
            <button type="button" className="secondary-btn sm" onClick={() => onTrace(flag.clauseIndex)}>
              Trace in Graph
            </button>
          )}
          {canRedline && (
            <button
              type="button"
              className="secondary-btn sm"
              aria-expanded={redlineOpen}
              onClick={() => setRedlineOpen((v) => !v)}
            >
              {acceptedRevision ? "Revision Accepted ✓" : "Suggest Redline"}
            </button>
          )}
        </div>
      )}

      {canRedline && redlineOpen && (
        <RedlineDiffDrawer
          flag={flag}
          clauseText={clauseText}
          scope={{
            jurisdiction: report.jurisdiction,
            domain: report.domain,
            partyRole: partyRole || "neutral",
          }}
          accepted={acceptedRevision}
          onAccept={onAcceptRevision}
          onRevert={onRevertRevision}
          onClose={() => setRedlineOpen(false)}
        />
      )}
    </article>
  );
}
