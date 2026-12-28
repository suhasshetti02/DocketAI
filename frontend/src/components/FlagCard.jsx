import { useState } from "react";
import { formatClauseRef } from "../utils/clauseLabel";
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
  return flag.explanationSource === "gemini"
    ? "AI interpretation · verify independently"
    : "Rule-based contractual assessment";
}

function ClauseFacts({ facts }) {
  if (!facts) return null;
  const fields = [
    ["Amounts", facts.amounts?.map((item) => item.text)],
    ["Deadlines", facts.deadlines], ["Durations", facts.durations],
    ["Notice", facts.notice_days != null ? [facts.notice_days + " days"] : []],
    ["Conditions", facts.conditions], ["Exceptions", facts.exceptions],
    ["Clause references", facts.cross_references], ["Defined terms", facts.defined_terms],
    ["Statutory mentions", facts.statutory_references],
  ].filter(([, values]) => values?.length);
  if (!fields.length && !facts.obligations?.length) return null;
  return (
    <details className="clause-facts">
      <summary>Clause details · {facts.extraction_method === "gemini_structured" ? "AI extraction" : "rule extraction"}</summary>
      {facts.obligations?.map((ob, i) => (
        <p key={i}>{ob.actor.replaceAll("_", " ")} · <strong>{ob.modality}</strong> · {ob.action.replaceAll("_", " ")}
          {ob.beneficiary && ob.beneficiary !== "unknown" && <> · beneficiary {ob.beneficiary.replaceAll("_", " ")}</>}
        </p>
      ))}
      {fields.map(([label, values]) => <p key={label}><strong>{label}</strong> · {values.join(" · ")}</p>)}
    </details>
  );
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
  onLocate, onAsk,
  onTrace,
  onAcceptRevision,
  onRevertRevision,
}) {
  const [citationOpen, setCitationOpen] = useState(false);
  const [redlineOpen, setRedlineOpen] = useState(false);

  const inherent = flag.baseSeverity ?? flag.severity;
  const sev = SEVERITY_CONFIG[inherent] || SEVERITY_CONFIG.low;
  const extraTypes = Array.isArray(flag.clauseTypes) ? flag.clauseTypes : [flag.clauseType];
  const hasDistinctRec =
    flag.recommendation && flag.recommendation.trim() !== (flag.explanation || "").trim();

  const citations = Array.isArray(flag.citations) ? flag.citations : [];
  const topCitation = citations.find((c) => c.nodeId === flag.citationId) ?? citations[0];
  const amendments = Array.isArray(topCitation?.amendmentNotices) ? topCitation.amendmentNotices : [];

  const roleAware = partyRole && partyRole !== "neutral";
  const exposure = roleAware ? EXPOSURE_CONFIG[flag.exposureStatus] : null;
  const exposureLevel = flag.exposureSeverity ?? flag.severity;
  const evidence =
    EVIDENCE_CONFIG[flag.evidenceStatus] ||
    (flag.citationText ? EVIDENCE_CONFIG.contextual_reference : EVIDENCE_CONFIG.evidence_unavailable);

  const canRedline =
    redlineEnabled && (inherent === "high" || inherent === "medium") && Boolean(clauseText);
  const hasClauseIndex = typeof flag.clauseIndex === "number";

  return (
    <article
      ref={cardRef}
      className={`flag-card ${sev.className} ${selected ? "is-selected" : ""}`}
    >
      <div className="flag-card-top">
        <div className="flag-heading-group">
          {hasClauseIndex && (
            <button type="button" className="clause-num-tag" onClick={() => onLocate(flag.clauseIndex)}>
              {formatClauseRef({ heading: flag.heading, clauseIndex: flag.clauseIndex, pages: flag.pages })}
            </button>
          )}
          <h4 className="flag-card-title">{flag.title}</h4>
        </div>

        <div className="flag-badges-group">
          <span className="stage-badge">{flag.stageName}</span>
          {exposure && <span className={`exposure-badge ${exposure.className}`}>{exposure.label}</span>}
          <span className={`severity-badge ${sev.className}`}>Inherent · {sev.badge}</span>
          {roleAware && (
            <span className="base-severity-note">
              Your exposure · {exposureLevel}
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

      <ClauseFacts facts={report.extractedSemantics?.[flag.clauseIndex]} />
      <div className="assessment-box">
        {flag.explanationSource === "gemini" && <p>Rule finding · {flag.body}</p>}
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
          <span className="meta-k">Rule weight · heuristic</span>
          <span className="meta-v mono">{flag.confidence?.toFixed(2) ?? "Unknown"}</span>
        </div>
      </div>

      {flag.classificationWeight != null && (
        <p className="evidence-reason">Classification weight · {flag.classificationWeight.toFixed(2)} · Heuristic weights are not probabilities.</p>
      )}
      <div className="evidence-row">
        <span className={`evidence-badge ${evidence.className}`}>{evidence.label}</span>
        {flag.evidenceVerificationSource === "gemini" && <span>AI reviewed</span>}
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
                Retrieved statute · <strong>{flag.citationLabel || "Matched Statute"}</strong>
              </span>
              {flag.citationId && <code className="citation-id-code">{flag.citationId}</code>}
            </span>
            <span className={`chevron no-print ${citationOpen ? "rotated" : ""}`}>
              <ChevronDownIcon size={15} />
            </span>
          </button>

          {flag.supportingExcerpt && flag.citationText.includes(flag.supportingExcerpt) && (
            <div className="supporting-excerpt">
              <span className="supporting-excerpt-label">Exact supporting excerpt</span>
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
            <div className="citation-quote"><HighlightedText text={flag.citationText} needle={flag.supportingExcerpt} /></div>
            {topCitation && (
              <div className="citation-source">
                {topCitation.retrievalSignals?.rankingReasons?.length > 0 &&
                  <p>Retrieval signals · {topCitation.retrievalSignals.rankingReasons.join(" · ")}</p>}
                <strong>{topCitation.actName}</strong>
                {topCitation.sectionNumber && <span> · Section {topCitation.sectionNumber}</span>}
                {topCitation.sourceStart != null && <p>Source characters [{topCitation.sourceStart}, {topCitation.sourceEnd})</p>}
                {topCitation.excerptStart != null && <p>Excerpt characters [{topCitation.excerptStart}, {topCitation.excerptEnd})</p>}
                {Object.entries(topCitation.version ?? {}).map(([key, value]) => (
                  <p key={key}>{key.replaceAll("_", " ")} · {String(value)}</p>
                ))}
                {/^https?:\/\//i.test(topCitation.sourceUrl) && (
                  <a href={topCitation.sourceUrl} target="_blank" rel="noopener noreferrer">Open recorded source</a>
                )}
              </div>
            )}
            <div className="citation-disclaimer">
              Retrieved from jurisdiction-isolated{" "}
              {(flag.citationJurisdiction || report.jurisdiction).toUpperCase()} corpus (
              {flag.citationSource || "retrieval"}).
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
        <RedlineDiffDrawer onAsk={onAsk}
          flag={flag}
          clauseText={clauseText}
          scope={{
            jurisdiction: report.jurisdiction,
            documentId: report.documentId, documentVersion: report.documentVersion,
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
