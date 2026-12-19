import { useMemo, useState } from "react";
import { getDomainMeta, getJurisdictionMeta } from "../data/jurisdictions";
import { downloadReportAsJson, formatTimestamp } from "../utils/exportDraft";
import {
  AlertTriangleIcon,
  ChevronDownIcon,
  DownloadIcon,
  FileTextIcon,
  InfoIcon,
  PrinterIcon,
  ScaleIcon,
} from "./Icons";

const SEVERITY_CONFIG = {
  high: { label: "High Risk", badge: "HIGH RISK", className: "sev-high" },
  medium: { label: "Medium Risk", badge: "MEDIUM RISK", className: "sev-medium" },
  low: { label: "Low / Balanced", badge: "LOW / BALANCED", className: "sev-low" },
  uncertain: { label: "Uncertain", badge: "UNCERTAIN", className: "sev-uncertain" },
  missing: { label: "Low Signal", badge: "LOW SIGNAL", className: "sev-low" },
};

const STAGES = ["All", "Signing", "Performance", "Termination"];

function getAssessmentLabel(flag) {
  const hasEvidence =
    flag.evidenceStatus === "grounded" || Boolean(flag.citationText);
  if (flag.explanationSource === "gemini") {
    return hasEvidence
      ? "Gemini Explanation — Grounded in Retrieved Evidence"
      : "Gemini Explanation — Legal Evidence Unavailable";
  }
  return hasEvidence
    ? "Rule-Based Assessment — Supported by Retrieved Evidence"
    : "Rule-Based Assessment — Legal Evidence Unavailable";
}

export default function ReportWorkspace({
  report,
  sourceLabel = "Uploaded Contract",
  compactHeader = false,
}) {
  const [activeStage, setActiveStage] = useState("All");
  const [severityFilter, setSeverityFilter] = useState("all");
  const [openCitations, setOpenCitations] = useState({});
  const [showExtracted, setShowExtracted] = useState(false);

  const jurMeta = getJurisdictionMeta(report.jurisdiction);
  const domainMeta = getDomainMeta(report.domain);
  const missingChecklist = Array.isArray(report.missingClauses)
    ? report.missingClauses
    : [];
  const checklistPresent = report.checklistDetails?.present || [];
  const checklistMissingDetailed = report.checklistDetails?.missing || [];
  const presentRiskyItems = checklistPresent.filter(
    (item) => item.status === "present_risky"
  );

  const allFlags = useMemo(() => {
    const severityRank = { high: 0, medium: 1, uncertain: 2, low: 3, missing: 4 };
    const stages = report.stages || {};
    return ["Signing", "Performance", "Termination"]
      .flatMap((stage) =>
        (stages[stage] || []).map((flag) => ({ ...flag, stageName: stage }))
      )
      .sort((a, b) => {
        const sDiff =
          (severityRank[a.severity] ?? 5) - (severityRank[b.severity] ?? 5);
        if (sDiff !== 0) return sDiff;
        return (a.clauseIndex ?? 0) - (b.clauseIndex ?? 0);
      });
  }, [report]);

  const stageCounts = useMemo(() => {
    const stages = report.stages || {};
    return {
      All: allFlags.length,
      Signing: (stages.Signing || []).length,
      Performance: (stages.Performance || []).length,
      Termination: (stages.Termination || []).length,
    };
  }, [report, allFlags]);

  const severityCounts = useMemo(() => {
    const stagePool =
      activeStage === "All"
        ? allFlags
        : allFlags.filter((f) => f.stageName === activeStage);
    return {
      all: stagePool.length,
      high: stagePool.filter((f) => f.severity === "high").length,
      medium: stagePool.filter((f) => f.severity === "medium").length,
      low: stagePool.filter((f) => f.severity === "low" || f.severity === "missing").length,
      uncertain: stagePool.filter((f) => f.severity === "uncertain").length,
    };
  }, [allFlags, activeStage]);

  const visibleFlags = useMemo(() => {
    return allFlags.filter((flag) => {
      if (activeStage !== "All" && flag.stageName !== activeStage) return false;
      if (severityFilter === "all") return true;
      if (severityFilter === "low") {
        return flag.severity === "low" || flag.severity === "missing";
      }
      return flag.severity === severityFilter;
    });
  }, [allFlags, activeStage, severityFilter]);

  const toggleCitation = (flagKey) => {
    setOpenCitations((prev) => ({ ...prev, [flagKey]: !prev[flagKey] }));
  };

  const extractionInfo = report.extractionInfo;

  return (
    <section className="report-workspace" aria-label="Contract risk report">
      {/* Dedicated Print-Only Header (Excluded from interactive screen shell) */}
      <div className="print-only-header">
        <div className="print-brand-row">
          <div>
            <div className="print-brand-name">Docket</div>
            <div className="print-brand-sub">
              Multi-Jurisdiction Contract Risk Analysis Report
            </div>
          </div>
          <div className="print-meta-right">
            <div>Generated: {formatTimestamp(report.generatedAt)}</div>
            <div>
              Scope: {jurMeta.label} · {domainMeta.label}
            </div>
          </div>
        </div>
        <div className="print-doc-meta">
          <span>
            <strong>Document:</strong> {sourceLabel}
          </span>
          {extractionInfo?.parserUsed && (
            <span>
              <strong>Extractor:</strong> {extractionInfo.parserUsed} ({extractionInfo.pageCount ?? 1} page(s), {extractionInfo.characterCount ?? report.extractedText?.length ?? 0} chars)
            </span>
          )}
          <span>
            <strong>Mode:</strong>{" "}
            {report.llmEnabled ? "Rule Scoring + Gemini Summary" : "Deterministic Rule Engine"}
          </span>
        </div>
      </div>

      {!compactHeader && (
        <div className="report-header">
          <div>
            <div className="report-kicker">Risk Assessment Report</div>
            <h2 className="report-title">{sourceLabel}</h2>
            <div className="report-badges">
              <span className="meta-pill">{jurMeta.label}</span>
              <span className="meta-pill">{domainMeta.label}</span>
              <span className="meta-pill">
                {report.llmEnabled
                  ? "Gemini-Assisted Explanation"
                  : "Deterministic Rule Engine"}
              </span>
              {extractionInfo?.parserUsed && (
                <span className="meta-pill">
                  Extracted via {extractionInfo.parserUsed}
                </span>
              )}
              <span className="report-time">
                Generated {formatTimestamp(report.generatedAt)}
              </span>
            </div>
          </div>

          <div className="report-actions-group">
            <button
              type="button"
              className="secondary-btn sm"
              onClick={() => downloadReportAsJson(report, sourceLabel)}
            >
              <DownloadIcon size={15} />
              <span>Export JSON</span>
            </button>
            <button
              type="button"
              className="secondary-btn sm"
              onClick={() => window.print()}
            >
              <PrinterIcon size={15} />
              <span>Print / Save PDF</span>
            </button>
          </div>
        </div>
      )}

      {/* Collapsible Extracted Document Text Preview */}
      {report.extractedText && (
        <div className="extracted-preview-card no-print">
          <button
            type="button"
            className="extracted-toggle"
            aria-expanded={showExtracted}
            onClick={() => setShowExtracted((prev) => !prev)}
          >
            <span className="extracted-toggle-left">
              <FileTextIcon size={15} />
              <span>
                <strong>Verified Extracted Contract Text</strong>
                <span className="extracted-stats">
                  {" "}
                  · {report.clausesReviewed ?? allFlags.length} segments ·{" "}
                  {report.extractedText.length.toLocaleString()} characters
                  {extractionInfo?.pageCount
                    ? ` · ${extractionInfo.pageCount} page(s)`
                    : ""}
                </span>
              </span>
            </span>
            <span className={`chevron ${showExtracted ? "rotated" : ""}`}>
              <ChevronDownIcon size={15} />
            </span>
          </button>

          {showExtracted && (
            <div className="extracted-drawer">
              <pre className="extracted-text-pre">{report.extractedText}</pre>
            </div>
          )}
        </div>
      )}

      {/* Executive Summary KPIs */}
      <div className="kpi-grid">
        <div className="kpi-card kpi-high">
          <div className="kpi-label">High Risk</div>
          <div className="kpi-value">{report.summary?.high ?? 0}</div>
          <div className="kpi-sub">Severe contractual or statutory flags</div>
        </div>
        <div className="kpi-card kpi-medium">
          <div className="kpi-label">Medium Risk</div>
          <div className="kpi-value">{report.summary?.medium ?? 0}</div>
          <div className="kpi-sub">Terms to review / negotiate</div>
        </div>
        <div className="kpi-card kpi-low">
          <div className="kpi-label">Low / Balanced</div>
          <div className="kpi-value">
            {report.summary?.low ?? report.summary?.ok ?? 0}
          </div>
          <div className="kpi-sub">
            {report.summary?.uncertain
              ? `${report.summary.uncertain} uncertain requiring review`
              : "Standard or balanced clauses"}
          </div>
        </div>
        <div className="kpi-card kpi-checklist">
          <div className="kpi-label">Checklist Gaps</div>
          <div className="kpi-value">{missingChecklist.length}</div>
          <div className="kpi-sub">Absent expected clause categories</div>
        </div>
      </div>

      {/* Checklist Coverage: Absent Clauses & Present-with-Risk Notes */}
      {(missingChecklist.length > 0 || presentRiskyItems.length > 0) && (
        <div className="checklist-panel">
          {missingChecklist.length > 0 && (
            <>
              <div className="checklist-header">
                <div className="checklist-title-wrap">
                  <AlertTriangleIcon size={16} />
                  <h3>Absent Checklist Protections ({missingChecklist.length})</h3>
                </div>
                <span className="checklist-caption">
                  Expected domain provisions not found in segmented headings or body text
                </span>
              </div>
              <div className="checklist-tags">
                {(checklistMissingDetailed.length > 0
                  ? checklistMissingDetailed
                  : missingChecklist.map((item) => ({
                      item,
                      requirementLevel: "recommended_protection",
                    }))
                ).map((entry) => (
                  <span
                    className={`checklist-tag ${
                      entry.requirementLevel === "statutory_recommended"
                        ? "tag-statutory"
                        : ""
                    }`}
                    key={entry.item}
                  >
                    {entry.item}
                  </span>
                ))}
              </div>
            </>
          )}

          {presentRiskyItems.length > 0 && (
            <div className="checklist-present-notes">
              <div className="checklist-present-heading">
                Present Clauses with Protective Gaps ({presentRiskyItems.length})
              </div>
              <ul>
                {presentRiskyItems.map((entry) => (
                  <li key={entry.item}>
                    <strong>{entry.item}:</strong> {entry.note}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}

      {/* Stage & Severity Filter Bar */}
      <div className="filter-toolbar no-print">
        <div className="stage-tabs" role="tablist" aria-label="Contract lifecycle stage">
          {STAGES.map((stage) => (
            <button
              key={stage}
              type="button"
              role="tab"
              aria-selected={activeStage === stage}
              className={`stage-tab ${activeStage === stage ? "active" : ""}`}
              onClick={() => setActiveStage(stage)}
            >
              <span>{stage === "All" ? "All Stages" : stage}</span>
              <span className="count-pill">{stageCounts[stage] ?? 0}</span>
            </button>
          ))}
        </div>

        <div className="severity-filters" role="group" aria-label="Filter by severity">
          {[
            { id: "all", label: "All", count: severityCounts.all },
            { id: "high", label: "High", count: severityCounts.high },
            { id: "medium", label: "Medium", count: severityCounts.medium },
            { id: "low", label: "Low", count: severityCounts.low },
            ...(severityCounts.uncertain > 0
              ? [{ id: "uncertain", label: "Uncertain", count: severityCounts.uncertain }]
              : []),
          ].map((opt) => (
            <button
              key={opt.id}
              type="button"
              aria-pressed={severityFilter === opt.id}
              className={`filter-chip ${severityFilter === opt.id ? "active" : ""}`}
              onClick={() => setSeverityFilter(opt.id)}
            >
              <span>{opt.label}</span>
              <span className="chip-count">{opt.count}</span>
            </button>
          ))}
        </div>
      </div>

      {/* Risk Flag Cards */}
      {visibleFlags.length === 0 ? (
        <div className="empty-filter-box no-print">
          <InfoIcon size={18} />
          <div>
            <strong>No clauses match the active filters</strong>
            <p>
              Try switching back to <em>All Stages</em> or <em>All</em> severities to view all{" "}
              {allFlags.length} evaluated clause finding(s).
            </p>
          </div>
          {(activeStage !== "All" || severityFilter !== "all") && (
            <button
              type="button"
              className="secondary-btn sm"
              onClick={() => {
                setActiveStage("All");
                setSeverityFilter("all");
              }}
            >
              Reset Filters
            </button>
          )}
        </div>
      ) : (
        <div className="flags-list">
          {visibleFlags.map((flag, idx) => {
            const sev = SEVERITY_CONFIG[flag.severity] || SEVERITY_CONFIG.low;
            const flagKey = `${flag.id}-${idx}`;
            const isCitationOpen = Boolean(openCitations[flagKey]);
            const extraTypes = Array.isArray(flag.clauseTypes)
              ? flag.clauseTypes
              : [flag.clauseType];
            const hasDistinctRec =
              flag.recommendation &&
              flag.recommendation.trim() !== (flag.explanation || "").trim();

            return (
              <article className={`flag-card ${sev.className}`} key={flagKey}>
                <div className="flag-card-top">
                  <div className="flag-heading-group">
                    {typeof flag.clauseIndex === "number" && (
                      <span className="clause-num-tag">
                        Clause {flag.clauseIndex + 1}
                        {flag.heading ? ` · ${flag.heading}` : ""}
                      </span>
                    )}
                    <h4 className="flag-card-title">{flag.title}</h4>
                  </div>

                  <div className="flag-badges-group">
                    <span className="stage-badge">{flag.stageName}</span>
                    <span className={`severity-badge ${sev.className}`}>
                      {sev.badge}
                    </span>
                  </div>
                </div>

                {flag.clauseText && (
                  <blockquote className="clause-excerpt">
                    <span className="clause-excerpt-label">Extracted Clause Text</span>
                    <p>{flag.clauseText}</p>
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
                    <span className="meta-v mono">
                      {Math.round((flag.confidence ?? 0.5) * 100)}%
                    </span>
                  </div>
                </div>

                {flag.citationText ? (
                  <div className="citation-block">
                    <button
                      type="button"
                      className="citation-toggle"
                      aria-expanded={isCitationOpen}
                      onClick={() => toggleCitation(flagKey)}
                    >
                      <span className="citation-toggle-left">
                        <ScaleIcon size={14} />
                        <span>
                          Statutory Reference:{" "}
                          <strong>{flag.citationLabel || "Matched Statute"}</strong>
                        </span>
                        {flag.citationId && (
                          <code className="citation-id-code">{flag.citationId}</code>
                        )}
                      </span>
                      <span className={`chevron no-print ${isCitationOpen ? "rotated" : ""}`}>
                        <ChevronDownIcon size={15} />
                      </span>
                    </button>

                    {/* Visible interactively when expanded, AND always expanded in Print PDF */}
                    <div
                      className={`citation-drawer ${
                        isCitationOpen ? "" : "print-only-drawer"
                      }`}
                    >
                      <div className="citation-quote">{flag.citationText}</div>
                      <div className="citation-disclaimer">
                        Retrieved from jurisdiction-isolated{" "}
                        {(flag.citationJurisdiction || report.jurisdiction).toUpperCase()}{" "}
                        corpus ({flag.citationSource === "graph" ? "Knowledge Graph REQUIRES link" : "Scoped lexical index"}). Verify against official consolidated legislation before signing.
                      </div>
                    </div>
                  </div>
                ) : (
                  <div className="citation-empty">
                    Legal evidence unavailable in current{" "}
                    {report.jurisdiction.toUpperCase()} corpus for this provision.
                  </div>
                )}
              </article>
            );
          })}
        </div>
      )}

      {/* Advisory Footer */}
      <footer className="advisory-footer">
        <strong>Automated pre-screening aid — not legal advice.</strong>
        <span>
          Classification and risk weights use deterministic rules without Legal-BERT weights or OCR. Have qualified counsel review flagged provisions and checklist gaps before executing any agreement.
        </span>
      </footer>
    </section>
  );
}
