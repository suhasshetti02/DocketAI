import { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { getDomainMeta, getJurisdictionMeta, getPartyRoleLabel } from "../data/jurisdictions";
import { downloadReportAsJson, formatTimestamp } from "../utils/exportDraft";
import {
  AlertTriangleIcon,
  ChevronDownIcon,
  DownloadIcon,
  FileTextIcon,
  InfoIcon,
  PrinterIcon,
} from "./Icons";
import ContradictionsPanel from "./ContradictionsPanel";
import FlagCard from "./FlagCard";
import { RedlineActionBar } from "./RedlineDiffDrawer";
import SplitContractViewer from "./SplitContractViewer";

// React Flow and dagre are heavy; load them only when the graph tab opens.
const KnowledgeGraphPanel = lazy(() => import("./KnowledgeGraphPanel"));

const STAGES = ["All", "Signing", "Performance", "Termination"];
const SEVERITY_RANK = { high: 0, medium: 1, uncertain: 2, low: 3, missing: 4 };

const WARNING_LABELS = {
  JURISDICTION_MISMATCH: "Jurisdiction mismatch",
  DOMAIN_MISMATCH: "Contract type mismatch",
  SUB_JURISDICTION_NOTICE: "Regional coverage notice",
};

function collectFlags(report) {
  const stages = report?.stages || {};
  return ["Signing", "Performance", "Termination"]
    .flatMap((stage) => (stages[stage] || []).map((flag) => ({ ...flag, stageName: stage })))
    .sort((a, b) => {
      const sDiff = (SEVERITY_RANK[a.severity] ?? 5) - (SEVERITY_RANK[b.severity] ?? 5);
      return sDiff !== 0 ? sDiff : (a.clauseIndex ?? 0) - (b.clauseIndex ?? 0);
    });
}

function formatClassificationMethod(method) {
  if (!method || method === "deterministic_rules") return "Rule-Based Classification";
  return String(method).replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

export default function ReportWorkspace({
  report: baseReport,
  sourceLabel = "Uploaded Contract",
  compactHeader = false,
}) {
  const [activeStage, setActiveStage] = useState("All");
  const [severityFilter, setSeverityFilter] = useState("all");
  const [showExtracted, setShowExtracted] = useState(false);
  const [view, setView] = useState("findings");
  const [showSplit, setShowSplit] = useState(true);
  const [selection, setSelection] = useState({ index: null, source: null });
  const [graphFocus, setGraphFocus] = useState({ clauseIndex: null, conflict: null });
  const [acceptedRevisions, setAcceptedRevisions] = useState([]);
  const [reanalysis, setReanalysis] = useState(null);
  const cardRefs = useRef(new Map());

  // A new analysis (new upload or draft) starts from a clean redline state.
  useEffect(() => {
    setAcceptedRevisions([]);
    setReanalysis(null);
    setSelection({ index: null, source: null });
    setGraphFocus({ clauseIndex: null, conflict: null });
    setView("findings");
  }, [baseReport]);

  const report = reanalysis?.report || baseReport;
  const partyRole = report.partyRole || "neutral";
  const conflicts = useMemo(
    () => (Array.isArray(report.conflicts) ? report.conflicts : []),
    [report]
  );
  const warnings = Array.isArray(report.warnings) ? report.warnings : [];
  const clauses = useMemo(
    () => (Array.isArray(report.clauses) ? report.clauses : []),
    [report]
  );
  const contractGraph = report.contractGraph || { nodes: [], edges: [] };

  const jurMeta = getJurisdictionMeta(report.jurisdiction);
  const domainMeta = getDomainMeta(report.domain);
  const missingChecklist = Array.isArray(report.missingClauses) ? report.missingClauses : [];
  const checklistPresent = report.checklistDetails?.present || [];
  const checklistMissingDetailed = report.checklistDetails?.missing || [];
  const presentRiskyItems = checklistPresent.filter((item) => item.status === "present_risky");

  const allFlags = useMemo(() => collectFlags(report), [report]);
  const baseFlags = useMemo(() => collectFlags(baseReport), [baseReport]);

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
      activeStage === "All" ? allFlags : allFlags.filter((f) => f.stageName === activeStage);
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
      if (severityFilter === "low") return flag.severity === "low" || flag.severity === "missing";
      return flag.severity === severityFilter;
    });
  }, [allFlags, activeStage, severityFilter]);

  const extractionInfo = report.extractionInfo;
  const originalText = baseReport.extractedText || "";
  const isReanalyzed = Boolean(reanalysis);
  const conflictCount = report.summary?.conflicts ?? conflicts.length ?? 0;

  const selectClause = useCallback((index, source) => {
    setSelection({ index, source });
  }, []);

  // Bring the matching finding card into view when a clause is picked elsewhere.
  useEffect(() => {
    if (view !== "findings" || selection.source === "card" || !Number.isInteger(selection.index)) {
      return;
    }
    const el = cardRefs.current.get(selection.index);
    if (el) el.scrollIntoView({ behavior: "smooth", block: "center" });
  }, [selection, view]);

  const handleLocate = (index) => {
    setView("findings");
    setShowSplit(true);
    selectClause(index, "card");
  };
  const handleTraceClause = (index) => {
    setGraphFocus({ clauseIndex: index, conflict: null });
    setView("graph");
  };
  const handleInspectConflict = (c) => {
    setView("findings");
    setShowSplit(true);
    selectClause(Number.isInteger(c.clauseAIndex) ? c.clauseAIndex : c.clauseBIndex, "conflict");
  };
  const handleTraceConflict = (c) => {
    setGraphFocus({ clauseIndex: null, conflict: c });
    setView("graph");
  };

  const acceptRevision = (revision) =>
    setAcceptedRevisions((prev) => [
      ...prev.filter((r) => r.clauseIndex !== revision.clauseIndex),
      revision,
    ]);
  const revertRevision = (clauseIndex) =>
    setAcceptedRevisions((prev) => prev.filter((r) => r.clauseIndex !== clauseIndex));

  const viewerViews = useMemo(
    () => ({
      original: {
        text: originalText,
        clauses: Array.isArray(baseReport.clauses) ? baseReport.clauses : [],
        flags: baseFlags,
        conflicts: Array.isArray(baseReport.conflicts) ? baseReport.conflicts : [],
      },
      revised: reanalysis
        ? { text: reanalysis.revisedText, clauses, flags: allFlags, conflicts }
        : null,
    }),
    [originalText, baseReport, baseFlags, reanalysis, clauses, allFlags, conflicts]
  );

  const redlineScope = {
    jurisdiction: baseReport.jurisdiction,
    domain: baseReport.domain,
    partyRole: baseReport.partyRole || "neutral",
  };
  const clauseTextFor = (flag) =>
    flag.clauseText || clauses.find((c) => c.index === flag.clauseIndex)?.text || "";
  const showRedlineBar = acceptedRevisions.length > 0 || Boolean(reanalysis?.delta);
  const splitAvailable = Boolean(originalText);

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
              <span className="meta-pill pill-role">
                Perspective: {getPartyRoleLabel(report.domain, partyRole)}
              </span>
              <span className="meta-pill">
                {formatClassificationMethod(report.classificationMethod)}
              </span>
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

      {/* Pre-flight warnings */}
      {warnings.length > 0 && (
        <div className="warnings-stack" role="region" aria-label="Pre-flight warnings">
          {warnings.map((w, i) => {
            const isInfo = w.severity === "info";
            return (
              <div className={`warning-callout ${isInfo ? "is-info" : "is-warning"}`} key={`${w.code}-${i}`}>
                {isInfo ? <InfoIcon size={16} /> : <AlertTriangleIcon size={16} />}
                <div>
                  <strong>{WARNING_LABELS[w.code] || String(w.code || "Notice").replace(/_/g, " ")}</strong>
                  <p>{w.message}</p>
                </div>
              </div>
            );
          })}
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
        <div className="kpi-card kpi-conflict">
          <div className="kpi-label">Cross-Clause Conflicts</div>
          <div className="kpi-value">{conflictCount}</div>
          <div className="kpi-sub">Internally contradictory terms</div>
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

      {/* Workspace view switcher */}
      <div className="view-switcher no-print" role="tablist" aria-label="Report view">
        <button
          type="button"
          role="tab"
          aria-selected={view === "findings"}
          className={`subview-tab ${view === "findings" ? "active" : ""}`}
          onClick={() => setView("findings")}
        >
          Findings &amp; Split View
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={view === "graph"}
          className={`subview-tab ${view === "graph" ? "active" : ""}`}
          onClick={() => setView("graph")}
        >
          Knowledge Graph
          <span className="count-pill">{contractGraph.nodes?.length ?? 0}</span>
        </button>
      </div>

      {showRedlineBar && (
        <RedlineActionBar
          scope={redlineScope}
          contractText={originalText}
          acceptedRevisions={acceptedRevisions}
          delta={reanalysis?.delta || null}
          isReanalyzed={isReanalyzed}
          onReanalyzed={(res) => {
            setReanalysis(res);
            setSelection({ index: null, source: null });
          }}
          onRevertOriginal={() => {
            setReanalysis(null);
            setSelection({ index: null, source: null });
          }}
        />
      )}

      {view === "graph" && (
        <div className="graph-view no-print">
          {(graphFocus.clauseIndex != null || graphFocus.conflict) && (
            <div className="graph-focus-note">
              Focused on{" "}
              {graphFocus.conflict
                ? `conflict: ${graphFocus.conflict.title || "contradiction"}`
                : `Clause ${graphFocus.clauseIndex + 1}`}
              .{" "}
              <button
                type="button"
                className="text-btn"
                onClick={() => setGraphFocus({ clauseIndex: null, conflict: null })}
              >
                Clear focus
              </button>
            </div>
          )}
          <Suspense fallback={<div className="redline-loading" role="status"><span className="spinner" aria-hidden="true" /> Loading graph…</div>}>
          <KnowledgeGraphPanel
            graph={contractGraph}
            clauses={clauses}
            flags={allFlags}
            focusedClauseIndex={graphFocus.clauseIndex}
            focusedConflict={graphFocus.conflict}
            onJumpToClause={(index) => {
              setView("findings");
              setShowSplit(true);
              selectClause(index, "graph");
            }}
          />
          </Suspense>
        </div>
      )}

      {/* Findings stay mounted (hidden) so state survives and print always includes them. */}
      <div className={`findings-view ${view === "findings" ? "" : "view-hidden"}`}>
        <ContradictionsPanel
          conflicts={conflicts}
          onInspect={handleInspectConflict}
          onTrace={handleTraceConflict}
        />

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

          {splitAvailable && (
            <label className="kg-toggle split-toggle">
              <input
                type="checkbox"
                checked={showSplit}
                onChange={(e) => setShowSplit(e.target.checked)}
              />
              <span>Side-by-side contract</span>
            </label>
          )}
        </div>

        {isReanalyzed && (
          <div className="reanalysis-note no-print">
            Showing re-analysis of the revised contract. Revert to the original report to suggest or change redlines.
          </div>
        )}

        <div className={`findings-grid ${showSplit && splitAvailable ? "with-split" : ""}`}>
          {showSplit && splitAvailable && (
            <div className="findings-viewer no-print">
              <SplitContractViewer
                key={isReanalyzed ? "revised" : "original"}
                views={viewerViews}
                defaultMode={isReanalyzed ? "revised" : "original"}
                acceptedRevisions={acceptedRevisions}
                selectedClauseIndex={selection.index}
                onSelectClause={(index) => selectClause(index, "viewer")}
              />
            </div>
          )}

          <div className="findings-column">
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
                {visibleFlags.map((flag, idx) => (
                  <FlagCard
                    key={`${flag.id}-${idx}`}
                    flag={flag}
                    report={report}
                    partyRole={partyRole}
                    selected={selection.index === flag.clauseIndex}
                    cardRef={(el) => {
                      if (!el) return;
                      const prev = cardRefs.current.get(flag.clauseIndex);
                      if (!prev || !prev.isConnected) cardRefs.current.set(flag.clauseIndex, el);
                    }}
                    clauseText={clauseTextFor(flag)}
                    acceptedRevision={acceptedRevisions.find((r) => r.clauseIndex === flag.clauseIndex)}
                    redlineEnabled={!isReanalyzed && Boolean(originalText)}
                    onLocate={handleLocate}
                    onTrace={handleTraceClause}
                    onAcceptRevision={acceptRevision}
                    onRevertRevision={revertRevision}
                  />
                ))}
              </div>
            )}
          </div>
        </div>
      </div>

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
