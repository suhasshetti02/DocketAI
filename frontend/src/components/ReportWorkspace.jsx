import { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { PARTY_ROLES, getDomainMeta, getJurisdictionMeta, getPartyRoleLabel } from "../data/jurisdictions";
import { reanalyzeContract } from "../api/client";
import { formatClauseRef, getClauseHeading } from "../utils/clauseLabel";
import { isMetadataFlag } from "../utils/clauseText";
import { downloadReportAsJson } from "../utils/exportDraft";
import AskDocket, { EvidenceExplorer } from "./AskDocket";
import { AlertTriangleIcon, DownloadIcon, InfoIcon, PrinterIcon } from "./Icons";
import { AnalysisPrintReport } from "./print/PrintDocuments";
import { RedlineActionBar } from "./RedlineDiffDrawer";
import DocumentCanvas from "./review/DocumentCanvas";
import FindingInspector from "./review/FindingInspector";
import FindingsNavigator from "./review/FindingsNavigator";

const KnowledgeGraphPanel = lazy(() => import("./KnowledgeGraphPanel"));

const SEVERITY_RANK = { high: 0, medium: 1, uncertain: 2, low: 3, missing: 4 };

const WARNING_LABELS = {
  PARTIAL_EXTRACTION: "Partial extraction",
  JURISDICTION_MISMATCH: "Jurisdiction mismatch",
  DOMAIN_MISMATCH: "Contract type mismatch",
  SUB_JURISDICTION_NOTICE: "Regional coverage notice",
};

function collectFlags(report) {
  const stages = report?.stages || {};
  return ["Signing", "Performance", "Termination"]
    .flatMap((stage) =>
      (stages[stage] || []).map((flag) => ({
        ...flag,
        severity: flag.baseSeverity ?? flag.severity,
        stageName: stage,
      }))
    )
    .filter((f) => !isMetadataFlag(f))
    .sort((a, b) => {
      const sDiff = (SEVERITY_RANK[a.severity] ?? 5) - (SEVERITY_RANK[b.severity] ?? 5);
      return sDiff !== 0 ? sDiff : (a.clauseIndex ?? 0) - (b.clauseIndex ?? 0);
    });
}

function buildNavItems(allFlags, conflicts, missingChecklist, checklistMissingDetailed, clauses) {
  const items = [];
  conflicts.forEach((c, i) => {
    const aRef = formatClauseRef({ heading: getClauseHeading(clauses, c.clauseAIndex), clauseIndex: c.clauseAIndex, short: true });
    const bRef = formatClauseRef({ heading: getClauseHeading(clauses, c.clauseBIndex), clauseIndex: c.clauseBIndex, short: true });
    items.push({
      key: `conflict:${c.id || i}`,
      group: "conflict",
      severity: c.severity || "high",
      clauseIndex: Number.isInteger(c.clauseAIndex) ? c.clauseAIndex : null,
      clauseRef: `${aRef} ↔ ${bRef}`,
      stage: "Performance",
      title: c.title || "Cross-clause contradiction",
      conflict: c,
      flag: null,
    });
  });

  allFlags.forEach((f, idx) => {
    const sev = f.baseSeverity ?? f.severity ?? "low";
    const group = sev === "high" ? "high" : sev === "medium" ? "medium" : sev === "uncertain" ? "uncertain" : "low";
    items.push({
      key: `flag:${f.id || idx}:${idx}`,
      group,
      severity: sev,
      clauseIndex: Number.isInteger(f.clauseIndex) ? f.clauseIndex : null,
      clauseRef: Number.isInteger(f.clauseIndex)
        ? formatClauseRef({ heading: f.heading || getClauseHeading(clauses, f.clauseIndex), clauseIndex: f.clauseIndex, short: true })
        : "Clause",
      stage: f.stageName || "Performance",
      title: f.title || "Reviewed clause",
      flag: f,
      conflict: null,
    });
  });

  missingChecklist.forEach((label) => {
    const detailed = checklistMissingDetailed.find((e) => e.item === label) || { item: label };
    items.push({
      key: `missing:${label}`,
      group: "missing",
      severity: "medium",
      clauseIndex: null,
      clauseRef: "Missing Clause",
      stage: "Signing",
      title: label,
      missingEntry: detailed,
      flag: null,
      conflict: null,
    });
  });

  return items;
}

export default function ReportWorkspace({
  report: uploadedReport,
  sourceLabel = "Uploaded Contract",
  compactHeader = false,
  suppressPrint = false,
  onNewReview = null,
  onSwitchDomain = null,
  onSwitchRole = null,
}) {
  const [view, setView] = useState("review"); // "review" | "graph" | "evidence"
  const [filter, setFilter] = useState("active");
  const [stage, setStage] = useState("All");
  const [search, setSearch] = useState("");
  const [hideReviewed, setHideReviewed] = useState(false);
  const [railOpen, setRailOpen] = useState(true);
  const [focusMode, setFocusMode] = useState(false);
  const [summaryOpen, setSummaryOpen] = useState(false);
  const [askDrawerOpen, setAskDrawerOpen] = useState(false);
  const [askExpanded, setAskExpanded] = useState(false);
  const [askContext, setAskContext] = useState(null);
  const [mobilePane, setMobilePane] = useState("document"); // "findings" | "document" | "inspector" | "ask"
  const [inspectorTab, setInspectorTab] = useState("analysis");
  const [showInlineRedlines, setShowInlineRedlines] = useState(false);
  const [showAnnotations, setShowAnnotations] = useState(true);
  const [printMode, setPrintMode] = useState("executive");
  const [selectedId, setSelectedId] = useState(null);
  const [graphFocus, setGraphFocus] = useState({ clauseIndex: null, conflict: null });
  const [acceptedRevisions, setAcceptedRevisions] = useState([]);
  const [applied, setApplied] = useState(null);
  const [reanalysis, setReanalysis] = useState(null);
  const [reviewStatuses, setReviewStatuses] = useState({});
  const [activePerspective, setActivePerspective] = useState(null);
  const [switchingRole, setSwitchingRole] = useState(false);
  const [prompt, setPrompt] = useState(null);

  const docScrollRef = useRef(null);
  const savedScrollTop = useRef(0);
  const savedTab = useRef("analysis");

  const baseReport = applied ?? uploadedReport;
  const report = reanalysis?.report || baseReport;
  const partyRole = report.partyRole || "neutral";
  const jurMeta = getJurisdictionMeta(report.jurisdiction);
  const domainMeta = getDomainMeta(report.domain);
  const warnings = Array.isArray(report.warnings) ? report.warnings : [];
  const clauses = useMemo(() => (Array.isArray(report.clauses) ? report.clauses : []), [report]);
  const conflicts = useMemo(() => (Array.isArray(report.conflicts) ? report.conflicts : []), [report]);
  const contractGraph = report.contractGraph || { nodes: [], edges: [] };
  const missingChecklist = useMemo(
    () => (Array.isArray(report.missingClauses) ? report.missingClauses : []),
    [report]
  );
  const checklistMissingDetailed = useMemo(
    () => report.checklistDetails?.missing || [],
    [report]
  );
  const inherent = report.inherentSummary ?? report.summary;
  const allFlags = useMemo(() => collectFlags(report), [report]);
  const baseFlags = useMemo(() => collectFlags(baseReport), [baseReport]);

  const navItems = useMemo(
    () => buildNavItems(allFlags, conflicts, missingChecklist, checklistMissingDetailed, clauses),
    [allFlags, conflicts, missingChecklist, checklistMissingDetailed, clauses]
  );

  // Reset state on new document/version upload
  useEffect(() => {
    setApplied(null);
    setAcceptedRevisions([]);
    setReanalysis(null);
    setReviewStatuses({});
    setActivePerspective(null);
    setGraphFocus({ clauseIndex: null, conflict: null });
    setView("review");
    setAskDrawerOpen(false);
    setAskContext(null);
    setPrompt(null);
    setFilter("active");
    setStage("All");
    setSearch("");
    setSelectedId(null);
    setInspectorTab("analysis");
  }, [uploadedReport]);

  // Auto-select the first actionable finding when analysis loads
  useEffect(() => {
    if (selectedId && navItems.some((i) => i.key === selectedId)) return;
    const firstActionable =
      navItems.find((i) => i.group === "high") ||
      navItems.find((i) => i.group === "conflict") ||
      navItems.find((i) => i.group === "medium") ||
      navItems.find((i) => i.group === "missing") ||
      navItems[0] ||
      null;
    setSelectedId(firstActionable?.key || null);
  }, [navItems, selectedId]);

  const selectedItem = useMemo(
    () => navItems.find((i) => i.key === selectedId) || null,
    [navItems, selectedId]
  );

  const visibleNavItems = useMemo(() => {
    const q = search.trim().toLowerCase();
    return navItems.filter((it) => {
      if (filter !== "active" && filter !== "all" && it.group !== filter) return false;
      if (filter === "active" && it.group === "low") return false;
      if (stage !== "All" && it.stage && it.stage !== stage) return false;
      if (hideReviewed && reviewStatuses[it.key] === "reviewed") return false;
      if (q && !`${it.clauseRef} ${it.title} ${it.group}`.toLowerCase().includes(q)) return false;
      return true;
    });
  }, [navItems, filter, stage, hideReviewed, reviewStatuses, search]);

  const stepFinding = useCallback(
    (delta) => {
      const pool = visibleNavItems.length ? visibleNavItems : navItems;
      if (!pool.length) return;
      const idx = pool.findIndex((i) => i.key === selectedId);
      const next = idx === -1 ? 0 : (idx + delta + pool.length) % pool.length;
      setSelectedId(pool[next].key);
      if (window.innerWidth < 900) setMobilePane("inspector");
    },
    [visibleNavItems, navItems, selectedId]
  );

  // J / K keyboard navigation (disabled while typing)
  useEffect(() => {
    const onKey = (e) => {
      if (view !== "review") return;
      const tag = document.activeElement?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || document.activeElement?.isContentEditable) return;
      if (e.key === "j" || e.key === "J") {
        e.preventDefault();
        stepFinding(1);
      } else if (e.key === "k" || e.key === "K") {
        e.preventDefault();
        stepFinding(-1);
      } else if (e.key === "Escape") {
        if (askDrawerOpen) setAskDrawerOpen(false);
        else if (summaryOpen) setSummaryOpen(false);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [view, stepFinding, askDrawerOpen, summaryOpen]);

  const counts = useMemo(
    () => ({
      active: navItems.filter((i) => i.group !== "low").length,
      high: inherent?.high ?? navItems.filter((i) => i.group === "high").length,
      medium: inherent?.medium ?? navItems.filter((i) => i.group === "medium").length,
      conflict: conflicts.length,
      missing: missingChecklist.length,
      uncertain: navItems.filter((i) => i.group === "uncertain").length,
      low: navItems.filter((i) => i.group === "low").length,
    }),
    [navItems, inherent, conflicts.length, missingChecklist.length]
  );

  const actionableItems = useMemo(() => navItems.filter((i) => i.group !== "low"), [navItems]);
  const reviewedCount = useMemo(
    () => actionableItems.filter((i) => reviewStatuses[i.key] === "reviewed").length,
    [actionableItems, reviewStatuses]
  );

  const acceptedClauseSet = useMemo(
    () => new Set(acceptedRevisions.map((r) => r.clauseIndex).filter(Number.isInteger)),
    [acceptedRevisions]
  );

  const selectClause = useCallback(
    (clauseIndex) => {
      const match =
        navItems.find((i) => i.clauseIndex === clauseIndex && i.group === "high") ||
        navItems.find((i) => i.clauseIndex === clauseIndex && i.group === "conflict") ||
        navItems.find((i) => i.clauseIndex === clauseIndex && i.group === "medium") ||
        navItems.find((i) => i.clauseIndex === clauseIndex);
      if (match) {
        setSelectedId(match.key);
        if (window.innerWidth < 900) setMobilePane("inspector");
      }
    },
    [navItems]
  );

  const openGraph = (focusPayload) => {
    savedScrollTop.current = docScrollRef.current?.scrollTop || 0;
    savedTab.current = inspectorTab;
    setGraphFocus(focusPayload);
    setView("graph");
  };

  const backToDocument = () => {
    setView("review");
    setInspectorTab(savedTab.current);
    window.requestAnimationFrame(() => {
      if (docScrollRef.current) docScrollRef.current.scrollTop = savedScrollTop.current;
    });
  };

  const openAskFor = (clauseIndex = null, flag = null, conflict = null) => {
    const label = conflict
      ? conflict.title || "Cross-clause conflict"
      : Number.isInteger(clauseIndex)
      ? formatClauseRef({ heading: flag?.heading || getClauseHeading(clauses, clauseIndex), clauseIndex, short: true })
      : "Entire agreement";
    setAskContext({ clauseIndex, label, title: flag?.title || conflict?.title || null });
    if (Number.isInteger(clauseIndex)) {
      setPrompt({ report, text: `Explain ${label} and how it affects me.` });
    } else if (conflict) {
      setPrompt({ report, text: `How do these conflicting clauses interact?` });
    } else {
      setPrompt(null);
    }
    setAskDrawerOpen(true);
    setView("review");
    if (window.innerWidth < 900) setMobilePane("ask");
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
        text: baseReport.extractedText || "",
        clauses: Array.isArray(baseReport.clauses) ? baseReport.clauses : [],
        flags: baseFlags,
        conflicts: Array.isArray(baseReport.conflicts) ? baseReport.conflicts : [],
      },
      revised: reanalysis
        ? { text: reanalysis.revisedText, clauses, flags: allFlags, conflicts }
        : null,
    }),
    [baseReport, baseFlags, reanalysis, clauses, allFlags, conflicts]
  );

  const redlineScope = {
    jurisdiction: baseReport.jurisdiction,
    domain: baseReport.domain,
    partyRole: baseReport.partyRole || "neutral",
  };

  const triggerPrint = (mode) => {
    flushSync(() => setPrintMode(mode));
    window.requestAnimationFrame(() => window.setTimeout(() => window.print(), 50));
  };

  const isReanalyzed = Boolean(reanalysis);
  const showRedlineBar = acceptedRevisions.length > 0 || Boolean(reanalysis?.delta);
  const parseSuggestedDomain = (msg) => {
    const m = String(msg || "").match(/closer to '([^']+)'/);
    return m ? m[1] : null;
  };

  const execTrace = report.executionTrace;

  const requestPerspectiveSwitch = useCallback(
    async (nextRole) => {
      if (!nextRole || nextRole === partyRole || switchingRole) return;
      // Case 1: Staged accepted revisions exist (not yet applied) → reanalyze WITH those revisions
      if (acceptedRevisions.length > 0 && baseReport.extractedText) {
        setSwitchingRole(true);
        try {
          const res = await reanalyzeContract({
            jurisdiction: baseReport.jurisdiction,
            domain: baseReport.domain,
            partyRole: nextRole,
            contractText: baseReport.extractedText,
            acceptedRevisions,
          });
          setReanalysis(res);
          setActivePerspective(null);
          window.dispatchEvent(
            new CustomEvent("docket-toast", {
              detail: `Switched to ${getPartyRoleLabel(baseReport.domain, nextRole)} (accepted edits preserved).`,
            })
          );
        } catch (err) {
          window.dispatchEvent(
            new CustomEvent("docket-toast", { detail: err.message || "Perspective switch failed." })
          );
        } finally {
          setSwitchingRole(false);
        }
        return;
      }
      // Case 2: Revised working version already applied or re-analyzed → analyze revisedText, NOT original file
      if ((applied || reanalysis) && report.extractedText) {
        setSwitchingRole(true);
        try {
          await onSwitchRole?.(nextRole, { revisedText: report.extractedText });
        } finally {
          setSwitchingRole(false);
        }
        return;
      }
      // Case 3: Original unmodified document
      if (onSwitchRole) {
        await onSwitchRole(nextRole);
      }
    },
    [partyRole, switchingRole, acceptedRevisions, baseReport, applied, reanalysis, report.extractedText, onSwitchRole]
  );

  const rolesForDomain = PARTY_ROLES[report.domain] || PARTY_ROLES.nda_service;

  return (
    <section
      className={`wb-shell ${printMode === "executive" ? "print-executive" : "print-detailed"}`}
      aria-label="Contract risk report"
    >
      {/* Dedicated A4 Print-Only Report (always white paper, independent of UI filters & theme) */}
      {!suppressPrint && (
        <AnalysisPrintReport
          report={report}
          mode={printMode}
          sourceLabel={sourceLabel}
          isRevised={Boolean(reanalysis || applied)}
          delta={reanalysis?.delta || null}
        />
      )}

      {/* =================================================================== */}
      {/* 1. COMPACT WORKSPACE BAR (44px)                                     */}
      {/* =================================================================== */}
      {!compactHeader && (
        <div className="wb-topbar no-print">
          <div className="wb-topbar-left">
            <span className="wb-doc-name" title={sourceLabel}>{sourceLabel}</span>
            <span className="wb-meta-chip">{jurMeta.label}</span>
            <span className="wb-meta-chip">{domainMeta.label}</span>
            {onSwitchRole ? (
              <select
                className="wb-role-select"
                aria-label="Workspace perspective"
                disabled={switchingRole}
                value={partyRole}
                onChange={(e) => requestPerspectiveSwitch(e.target.value)}
                title="Switch dashboard perspective (preserves accepted revisions)"
              >
                {rolesForDomain.map((r) => (
                  <option key={r.id} value={r.id}>{r.label}</option>
                ))}
              </select>
            ) : (
              <span className="wb-meta-chip is-role">{getPartyRoleLabel(report.domain, partyRole)}</span>
            )}
          </div>

          <nav className="wb-view-seg" role="tablist" aria-label="Report view">
            <button
              type="button"
              role="tab"
              aria-selected={view === "review"}
              className={`wb-view-btn ${view === "review" ? "active" : ""}`}
              onClick={() => setView("review")}
            >
              Review
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={view === "graph"}
              className={`wb-view-btn ${view === "graph" ? "active" : ""}`}
              onClick={() => openGraph({ clauseIndex: null, conflict: null })}
            >
              Knowledge Graph <span className="wb-ver-count">{contractGraph.nodes?.length ?? 0}</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={view === "evidence"}
              className={`wb-view-btn ${view === "evidence" ? "active" : ""}`}
              onClick={() => setView("evidence")}
            >
              Evidence
            </button>
          </nav>

          <div className="wb-topbar-right">
            <button
              type="button"
              className={`secondary-btn sm ${summaryOpen ? "is-active-btn" : ""}`}
              onClick={() => setSummaryOpen((v) => !v)}
              aria-expanded={summaryOpen}
            >
              Review Summary
            </button>
            <button
              type="button"
              className={`secondary-btn sm ${askDrawerOpen && view === "review" ? "is-active-btn" : ""}`}
              onClick={() => {
                if (askDrawerOpen && view === "review") setAskDrawerOpen(false);
                else openAskFor(selectedItem?.clauseIndex ?? null, selectedItem?.flag ?? null, selectedItem?.conflict ?? null);
              }}
            >
              Ask Docket
            </button>
            <details className="dk-export-menu">
              <summary className="primary-btn sm">
                <DownloadIcon size={13} />
                <span>Export</span>
              </summary>
              <div className="dk-export-popover">
                <button type="button" onClick={() => triggerPrint("executive")}>
                  <PrinterIcon size={13} /> Print Executive PDF
                </button>
                <button type="button" onClick={() => triggerPrint("detailed")}>
                  <PrinterIcon size={13} /> Print Detailed PDF
                </button>
                <button type="button" onClick={() => downloadReportAsJson(report, sourceLabel)}>
                  Download JSON Report
                </button>
              </div>
            </details>
            {onNewReview && (
              <button type="button" className="secondary-btn sm" onClick={onNewReview}>
                New Review
              </button>
            )}
          </div>
        </div>
      )}

      {/* =================================================================== */}
      {/* 2. COMPACT FILTER & RISK RIBBON (40px)                              */}
      {/* Hide zero-count categories by default; all remain in More Filters   */}
      {/* =================================================================== */}
      {view === "review" && (
        <div className="wb-ribbon no-print">
          <div className="wb-ribbon-left">
            <button
              type="button"
              className="wb-icon-toggle"
              title={railOpen ? "Collapse navigator" : "Expand navigator"}
              aria-label="Toggle findings navigator"
              onClick={() => setRailOpen((v) => !v)}
            >
              ◧
            </button>
            <button
              type="button"
              className={`wb-chip ${filter === "active" ? "active" : ""}`}
              onClick={() => setFilter("active")}
            >
              All Active <span>{counts.active}</span>
            </button>
            {[
              { id: "high", label: "High Risk", dot: "wb-dot-high", count: counts.high },
              { id: "medium", label: "Medium", dot: "wb-dot-med", count: counts.medium },
              { id: "conflict", label: "Conflicts", dot: "wb-dot-conflict", count: counts.conflict },
              { id: "missing", label: "Missing", dot: "wb-dot-missing", count: counts.missing },
              { id: "uncertain", label: "Uncertain", dot: "wb-dot-uncertain", count: counts.uncertain },
              { id: "low", label: "Low", dot: "wb-dot-low", count: counts.low },
            ]
              .filter((c) => c.count > 0 || filter === c.id)
              .map((c) => (
                <button
                  key={c.id}
                  type="button"
                  className={`wb-chip ${filter === c.id ? "active" : ""}`}
                  onClick={() => setFilter(c.id)}
                >
                  <span className={`wb-dot ${c.dot}`} /> {c.label} <span>{c.count}</span>
                </button>
              ))}

            <details className="wb-pop-menu">
              <summary className="wb-chip">More Filters ▾</summary>
              <div className="wb-pop-panel">
                <div className="wb-pop-label">Category</div>
                {[
                  { id: "all", label: "All Findings", count: navItems.length },
                  { id: "high", label: "High Risk", count: counts.high },
                  { id: "medium", label: "Medium Risk", count: counts.medium },
                  { id: "conflict", label: "Cross-Clause Conflicts", count: counts.conflict },
                  { id: "missing", label: "Missing Protections", count: counts.missing },
                  { id: "uncertain", label: "Uncertain", count: counts.uncertain },
                  { id: "low", label: "Balanced / Low", count: counts.low },
                ].map((c) => (
                  <button
                    key={c.id}
                    type="button"
                    className={`wb-pop-item ${filter === c.id ? "is-active" : ""}`}
                    onClick={(e) => {
                      setFilter(c.id);
                      e.currentTarget.closest("details")?.removeAttribute("open");
                    }}
                  >
                    <span>{c.label}</span>
                    <span className="wb-mono">{c.count}</span>
                  </button>
                ))}
                <div className="wb-pop-sep" />
                <label className="wb-pop-field">
                  <span>Lifecycle Stage</span>
                  <select
                    aria-label="Filter by lifecycle stage"
                    value={stage}
                    onChange={(e) => setStage(e.target.value)}
                  >
                    <option value="All">All Stages</option>
                    <option value="Signing">Signing</option>
                    <option value="Performance">Performance</option>
                    <option value="Termination">Termination</option>
                  </select>
                </label>
              </div>
            </details>
          </div>

          <div className="wb-ribbon-right">
            <details className="wb-pop-menu is-right">
              <summary className="wb-chip">View Options ▾</summary>
              <div className="wb-pop-panel">
                <label className="wb-pop-check">
                  <input
                    type="checkbox"
                    checked={showAnnotations}
                    onChange={(e) => setShowAnnotations(e.target.checked)}
                  />
                  <span>Show annotations</span>
                </label>
                <label className="wb-pop-check">
                  <input
                    type="checkbox"
                    checked={showInlineRedlines}
                    onChange={(e) => setShowInlineRedlines(e.target.checked)}
                  />
                  <span>Inline redlines</span>
                </label>
                <label className="wb-pop-check">
                  <input
                    type="checkbox"
                    checked={focusMode}
                    onChange={(e) => setFocusMode(e.target.checked)}
                  />
                  <span>Focus reading mode</span>
                </label>
                <div className="wb-pop-sep" />
                <button
                  type="button"
                  className="wb-pop-item"
                  onClick={(e) => {
                    setSummaryOpen((v) => !v);
                    e.currentTarget.closest("details")?.removeAttribute("open");
                  }}
                >
                  <span>{summaryOpen ? "Hide Review Summary" : "Show Review Summary & Diagnostics"}</span>
                </button>
              </div>
            </details>

            <span className="wb-progress-pill" title="Session review progress (independent of risk severity)">
              {reviewedCount}/{actionableItems.length} reviewed
            </span>
          </div>
        </div>
      )}

      {/* Pre-flight Warnings Strip (compact, never pushes panes endlessly) */}
      {warnings.length > 0 && (
        <div className="wb-warnings no-print" role="region" aria-label="Pre-flight warnings">
          {warnings.map((w, i) => {
            const suggestedDomain = w.code === "DOMAIN_MISMATCH" ? parseSuggestedDomain(w.message) : null;
            return (
              <div className={`wb-warn-item ${w.severity === "info" ? "is-info" : "is-warn"}`} key={`${w.code}-${i}`}>
                {w.severity === "info" ? <InfoIcon size={14} /> : <AlertTriangleIcon size={14} />}
                <span>
                  <strong>{WARNING_LABELS[w.code] || String(w.code || "Notice").replaceAll("_", " ")}:</strong>{" "}
                  {w.message}
                </span>
                {suggestedDomain && onSwitchDomain && (
                  <button type="button" className="text-btn wb-mini-link" onClick={() => onSwitchDomain(suggestedDomain)}>
                    Switch to {getDomainMeta(suggestedDomain).label}
                  </button>
                )}
              </div>
            );
          })}
        </div>
      )}

      {/* Accepted Redlines Action Bar (only visible when revisions staged or reanalyzed) */}
      {showRedlineBar && (
        <div className="wb-redline-strip no-print">
          <RedlineActionBar
            scope={redlineScope}
            contractText={baseReport.extractedText || ""}
            acceptedRevisions={acceptedRevisions}
            delta={reanalysis?.delta || null}
            isReanalyzed={isReanalyzed}
            applied={false}
            onApply={() => {
              setApplied(reanalysis.report);
              setReanalysis(null);
              setAcceptedRevisions([]);
              setView("review");
            }}
            onDiscard={() => {
              setReanalysis(null);
              setAcceptedRevisions([]);
            }}
            onReanalyzed={(res) => setReanalysis(res)}
            onRevertOriginal={() => setReanalysis(null)}
          />
        </div>
      )}

      {/* Slide-down Review Summary Drawer (Preserves Full KPIs, Checklist & How This Was Analyzed) */}
      {summaryOpen && (
        <div className="wb-summary-drawer no-print" role="region" aria-label="Review summary">
          <div className="wb-summary-head">
            <strong>Review Summary &amp; Analysis Audit</strong>
            <button type="button" className="text-btn" onClick={() => setSummaryOpen(false)}>Close</button>
          </div>
          <div className="wb-summary-kpis">
            <div className="wb-skpi"><span>High Risk (inherent)</span><strong>{inherent?.high ?? 0}</strong></div>
            <div className="wb-skpi"><span>Medium Risk</span><strong>{inherent?.medium ?? 0}</strong></div>
            <div className="wb-skpi"><span>Low / Balanced</span><strong>{inherent?.low ?? 0}</strong></div>
            <div className="wb-skpi"><span>Checklist Gaps</span><strong>{missingChecklist.length}</strong></div>
            <div className="wb-skpi"><span>Cross-Clause Conflicts</span><strong>{conflicts.length}</strong></div>
          </div>
          {missingChecklist.length > 0 && (
            <p className="wb-summary-line">
              <strong>Absent protections:</strong> {missingChecklist.join(" · ")}
            </p>
          )}
          {execTrace?.stages?.length > 0 && (
            <div className="wb-summary-trace">
              <div className="wb-sec-k">
                How this was analyzed · {Number(execTrace.totalMs).toFixed(1)} ms · {execTrace.counts?.clausesSegmented ?? 0} clauses · {execTrace.counts?.graphNodes ?? 0} graph nodes
              </div>
              <div className="wb-trace-pills">
                <span>Classifier: {execTrace.engines?.classifier}</span>
                <span>Vector: {execTrace.engines?.vectorSearch}</span>
                <span>Hits: {execTrace.retrievalHits?.bm25 ?? 0} BM25 · {execTrace.retrievalHits?.hybrid ?? 0} Hybrid RRF</span>
                <span>LLM: {execTrace.engines?.llm}</span>
              </div>
            </div>
          )}
        </div>
      )}

      {/* Mobile Pane Switcher (<900px) */}
      {view === "review" && (
        <div className="wb-mobile-tabs no-print" role="tablist" aria-label="Workspace pane">
          {[
            { id: "findings", label: "Findings" },
            { id: "document", label: "Document" },
            { id: "inspector", label: "Analysis" },
            { id: "ask", label: "Ask Docket" },
          ].map((t) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={mobilePane === t.id}
              className={`wb-mobile-tab ${mobilePane === t.id ? "active" : ""}`}
              onClick={() => {
                setMobilePane(t.id);
                if (t.id === "ask") setAskDrawerOpen(true);
              }}
            >
              {t.label}
            </button>
          ))}
        </div>
      )}

      {/* =================================================================== */}
      {/* 3. MAIN VIEWPORT-LOCKED WORKBENCH BODY                              */}
      {/* =================================================================== */}
      {view === "review" && (
        <div
          className={`wb-body no-print ${!railOpen || focusMode ? "no-rail" : ""} ${focusMode ? "is-focus" : ""} ${askDrawerOpen && askExpanded ? "ask-expanded" : ""} mobile-${mobilePane}`}
        >
          {railOpen && !focusMode && (
            <FindingsNavigator
              items={navItems}
              selectedId={selectedId}
              filter={filter}
              stage={stage}
              search={search}
              onSearchChange={setSearch}
              hideReviewed={hideReviewed}
              onHideReviewedChange={setHideReviewed}
              reviewStatuses={reviewStatuses}
              acceptedClauseSet={acceptedClauseSet}
              onSelect={(key) => {
                setSelectedId(key);
                if (window.innerWidth < 900) setMobilePane("inspector");
              }}
              onClearSelection={() => setSelectedId(null)}
            />
          )}

          <DocumentCanvas
            sourceLabel={sourceLabel}
            jurisdictionLabel={jurMeta.label}
            domainLabel={domainMeta.label}
            views={viewerViews}
            defaultMode={isReanalyzed ? "revised" : "original"}
            selectedItem={selectedItem}
            acceptedRevisions={acceptedRevisions}
            showInlineRedlines={showInlineRedlines}
            showAnnotations={showAnnotations}
            onToggleAnnotations={setShowAnnotations}
            onSelectClause={selectClause}
            scrollRef={docScrollRef}
          />

          {!focusMode && !askDrawerOpen && (
            <FindingInspector
              item={selectedItem}
              report={report}
              clauses={clauses}
              partyRole={partyRole}
              tab={inspectorTab}
              onTabChange={setInspectorTab}
              reviewStatus={selectedItem ? reviewStatuses[selectedItem.key] : "unreviewed"}
              onReviewStatusChange={(key, status) =>
                setReviewStatuses((prev) => ({ ...prev, [key]: status }))
              }
              acceptedRevision={
                Number.isInteger(selectedItem?.clauseIndex)
                  ? acceptedRevisions.find((r) => r.clauseIndex === selectedItem.clauseIndex)
                  : null
              }
              redlineEnabled={!isReanalyzed && Boolean(baseReport.extractedText)}
              onAcceptRevision={acceptRevision}
              onRevertRevision={revertRevision}
              onStep={stepFinding}
              onLocate={(idx) => selectClause(idx)}
              onTraceClause={(idx) => openGraph({ clauseIndex: idx, conflict: null })}
              onTraceConflict={(c) => openGraph({ clauseIndex: null, conflict: c })}
              onAskFinding={openAskFor}
            />
          )}

          {/* Keep AskDocket mounted (hidden when closed) to preserve conversation & activePerspective */}
          {!focusMode && (
            <aside className="wb-ask-pane" hidden={!askDrawerOpen} aria-label="Contextual Ask Docket">
              <div className="wb-ask-pane-head">
                <div className="wb-ask-pane-title">
                  <strong>Ask Docket</strong>
                  {askContext && (
                    <span className="wb-ask-ctx-chip">
                      {askContext.label}
                      <button
                        type="button"
                        aria-label="Ask about entire agreement"
                        onClick={() => setAskContext(null)}
                      >
                        ×
                      </button>
                    </span>
                  )}
                </div>
                <div className="wb-ask-pane-btns">
                  <button
                    type="button"
                    className="text-btn wb-mini-link"
                    onClick={() => setAskExpanded((v) => !v)}
                  >
                    {askExpanded ? "Compact" : "Expand"}
                  </button>
                  <button
                    type="button"
                    className="text-btn wb-mini-link"
                    onClick={() => {
                      setAskDrawerOpen(false);
                      setAskExpanded(false);
                      if (window.innerWidth < 900) setMobilePane("inspector");
                    }}
                  >
                    Close
                  </button>
                </div>
              </div>
              <div className="wb-ask-pane-body">
                <AskDocket
                  key={report.documentId + ":" + report.documentVersion}
                  active={askDrawerOpen}
                  report={report}
                  flags={allFlags}
                  activePerspective={activePerspective}
                  onActivePerspectiveChange={setActivePerspective}
                  isExpanded={askExpanded}
                  onToggleExpand={() => setAskExpanded((v) => !v)}
                  onSource={(idx) => {
                    selectClause(idx);
                    if (window.innerWidth < 900) setMobilePane("document");
                  }}
                  onSwitchRole={requestPerspectiveSwitch}
                  comparison={Boolean(reanalysis?.delta || applied)}
                  prompt={prompt}
                />
              </div>
            </aside>
          )}
        </div>
      )}

      {view === "graph" && (
        <div className="wb-subview no-print">
          <div className="wb-subview-bar">
            <button type="button" className="secondary-btn sm" onClick={backToDocument}>
              ← Back to Document
            </button>
            {graphFocus.conflict && (
              <span className="wb-meta-chip">Focused: {graphFocus.conflict.title}</span>
            )}
            {Number.isInteger(graphFocus.clauseIndex) && (
              <span className="wb-meta-chip">
                Focused: {formatClauseRef({ heading: getClauseHeading(clauses, graphFocus.clauseIndex), clauseIndex: graphFocus.clauseIndex, short: true })}
              </span>
            )}
          </div>
          <Suspense fallback={<div className="redline-loading" role="status"><span className="spinner" aria-hidden="true" /> Loading graph…</div>}>
            <KnowledgeGraphPanel
              graph={contractGraph}
              clauses={clauses}
              flags={allFlags}
              conflicts={conflicts}
              focusedClauseIndex={graphFocus.clauseIndex}
              focusedConflict={graphFocus.conflict}
              onJumpToClause={(idx) => {
                selectClause(idx);
                setView("review");
              }}
              onOpenRedline={(idx) => {
                selectClause(idx);
                setInspectorTab("redline");
                setView("review");
              }}
            />
          </Suspense>
        </div>
      )}

      {view === "evidence" && (
        <div className="wb-subview no-print">
          <div className="wb-subview-bar">
            <button type="button" className="secondary-btn sm" onClick={backToDocument}>
              ← Back to Document
            </button>
          </div>
          <EvidenceExplorer
            key={report.documentVersion}
            report={report}
            flags={allFlags}
            onSource={(idx) => {
              selectClause(idx);
              setView("review");
            }}
          />
        </div>
      )}
    </section>
  );
}
