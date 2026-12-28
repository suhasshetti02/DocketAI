import { getDomainMeta, getJurisdictionMeta, getPartyRoleLabel } from "../../data/jurisdictions";
import { formatClauseRef, getClauseHeading } from "../../utils/clauseLabel";
import { isMetadataFlag, parseDraftSections, unwrapPdfLines } from "../../utils/clauseText";
import { formatTimestamp } from "../../utils/exportDraft";

const EVIDENCE_LABELS = {
  direct_support: "Direct Support",
  partial_support: "Partial Support",
  contextual_reference: "Contextual Reference",
  insufficient_evidence: "Insufficient Evidence",
  evidence_unavailable: "Evidence Unavailable",
};

const MODALITY_LABELS = {
  mandatory: "Mandatory",
  permitted: "Permitted",
  prohibited: "Prohibited",
  conditional: "Conditional",
  liability_exclusion: "Liability Exclusion",
};

function formatActor(actor) {
  const raw = String(actor || "").trim().toLowerCase();
  if (!raw || raw === "unknown" || raw === "unspecified") return "Unspecified party";
  return humanize(raw);
}

function formatModality(ob) {
  if (!ob) return "";
  if (ob.modality === "liability_exclusion") return "Liability Exclusion";
  if (ob.is_negated && ob.modality === "prohibited") return "Prohibited";
  if (ob.is_negated) return "Negated Obligation";
  return MODALITY_LABELS[ob.modality] || humanize(ob.modality);
}

function cleanActionText(action) {
  const s = String(action || "").trim().replace(/\.$/, "");
  if (!s) return "";
  return s.charAt(0).toUpperCase() + s.slice(1);
}

function humanize(val) {
  return String(val || "").replaceAll("_", " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

function humanizeParties(parties) {
  if (!Array.isArray(parties) || !parties.length) return "Unspecified";
  return parties.map((p) => formatActor(p)).join(", ");
}

function collectOperativeFlags(report) {
  const stages = report?.stages || {};
  const rank = { high: 0, medium: 1, uncertain: 2, low: 3 };
  return ["Signing", "Performance", "Termination"]
    .flatMap((stage) =>
      (stages[stage] || []).map((f) => ({
        ...f,
        severity: f.baseSeverity ?? f.severity ?? "low",
        stageName: stage,
      }))
    )
    .filter((f) => !isMetadataFlag(f))
    .sort((a, b) => {
      const sDiff = (rank[a.severity] ?? 9) - (rank[b.severity] ?? 9);
      return sDiff !== 0 ? sDiff : (a.clauseIndex ?? 0) - (b.clauseIndex ?? 0);
    });
}

function extractKeyTerms(report, clauses) {
  const semantics = Array.isArray(report?.extractedSemantics) ? report.extractedSemantics : [];
  const rows = [];
  semantics.forEach((s) => {
    const idx = s.clause_index;
    const ref = formatClauseRef({
      heading: getClauseHeading(clauses, idx),
      clauseIndex: idx,
      short: true,
    });
    const amounts = (s.amounts || []).map((a) => a.text).filter(Boolean);
    const deadlines = [
      ...(s.deadlines || []),
      s.notice_days != null ? `${s.notice_days} days notice` : null,
      s.payment_days != null ? `${s.payment_days} days payment window` : null,
    ].filter(Boolean);
    const obligations = (s.obligations || [])
      .map((o) => {
        const actor = formatActor(o.actor);
        const action = cleanActionText(o.action);
        const mod = formatModality(o);
        const exc = o.exception_text ? ` [${o.exception_text}]` : "";
        return `${actor}: ${action} (${mod})${exc}`;
      })
      .filter(Boolean);
    if (amounts.length || deadlines.length || obligations.length) {
      rows.push({
        ref,
        idx,
        amounts: [...new Set(amounts)],
        deadlines: [...new Set(deadlines)],
        obligations: [...new Set(obligations)].slice(0, 3),
      });
    }
  });
  return rows;
}

/**
 * Dedicated A4 print layout for the COMPLETE generated agreement text.
 * Never prints risk summaries or workspace UI chrome.
 * Never invents missing party details, amounts, dates, or witnesses.
 */
export function DraftPrintDocument({ draftText, report, sourceLabel = "Generated Agreement" }) {
  const jurMeta = getJurisdictionMeta(report?.jurisdiction);
  const domainMeta = getDomainMeta(report?.domain);
  const { title, preamble, sections } = parseDraftSections(draftText);

  return (
    <article className="dk-print-doc dk-print-agreement" aria-label="Printable generated agreement">
      <header className="dk-pr-agreement-head">
        <div className="dk-pr-kicker">
          {jurMeta.label} · {domainMeta.label} · Generated Baseline Draft
        </div>
        <h1 className="dk-pr-agreement-title">{title || sourceLabel}</h1>
        <div className="dk-pr-agreement-meta">
          <span>Prepared: {formatTimestamp(report?.generatedAt)}</span>
          <span>Drafting perspective: {getPartyRoleLabel(report?.domain, report?.partyRole || "neutral")}</span>
        </div>
      </header>

      {preamble && <p className="dk-pr-preamble">{unwrapPdfLines(preamble)}</p>}

      {sections.length > 0 ? (
        <div className="dk-pr-sections">
          {sections.map((sec, i) => (
            <section className="dk-pr-section" key={i}>
              {sec.heading && <h2 className="dk-pr-section-h">{sec.heading}</h2>}
              <p className="dk-pr-section-body">{unwrapPdfLines(sec.body)}</p>
            </section>
          ))}
        </div>
      ) : draftText ? (
        <div className="dk-pr-raw">{unwrapPdfLines(draftText)}</div>
      ) : (
        <p className="dk-pr-empty">No generated agreement text is available.</p>
      )}

      <footer className="dk-pr-disclaimer">
        <strong>Notice:</strong> This document is a baseline draft generated locally by DocketAI from user-provided terms. Verify all legal language, blanks, execution blocks, and statutory requirements with qualified legal counsel prior to signing.
      </footer>
    </article>
  );
}

/**
 * Dedicated A4 print layout for Contract Risk Analysis Reports.
 * Supports "executive" (concise summary) and "detailed" (complete clause-by-clause audit).
 * Never depends on current UI filter state or light/dark mode.
 */
export function AnalysisPrintReport({
  report,
  mode = "executive",
  sourceLabel = "Uploaded Contract",
  isRevised = false,
  delta = null,
}) {
  if (!report) return null;
  const jurMeta = getJurisdictionMeta(report.jurisdiction);
  const domainMeta = getDomainMeta(report.domain);
  const partyRole = report.partyRole || "neutral";
  const clauses = Array.isArray(report.clauses) ? report.clauses : [];
  const conflicts = Array.isArray(report.conflicts) ? report.conflicts : [];
  const missing = Array.isArray(report.missingClauses) ? report.missingClauses : [];
  const warnings = Array.isArray(report.warnings) ? report.warnings : [];
  const checklistDetails = report.checklistDetails || {};
  const checklistPresent = Array.isArray(checklistDetails.present) ? checklistDetails.present : [];
  const checklistTotal = checklistPresent.length + missing.length;

  const operativeFlags = collectOperativeFlags(report);
  const highFlags = operativeFlags.filter((f) => f.severity === "high");
  const medFlags = operativeFlags.filter((f) => f.severity === "medium");
  const uncertainFlags = operativeFlags.filter((f) => f.severity === "uncertain");
  const lowFlags = operativeFlags.filter((f) => f.severity === "low");
  const elevatedFlags = [...highFlags, ...medFlags];
  const provisionsReviewed =
    report.contractualProvisionsCount ||
    new Set(operativeFlags.map((f) => f.clauseIndex).filter(Number.isInteger)).size ||
    clauses.length;

  const keyTerms = extractKeyTerms(report, clauses);
  const financialRows = keyTerms.filter((r) => r.amounts.length > 0);
  const deadlineRows = keyTerms.filter((r) => r.deadlines.length > 0);
  const obligationRows = keyTerms.filter((r) => r.obligations.length > 0);
  const metadataCount = Number(report.documentMetadataCount || 0);
  const isDetailed = mode === "detailed";

  const renderFindingCard = (f, idx, showFullExcerpt = false) => {
    const ref = formatClauseRef({
      heading: f.heading || getClauseHeading(clauses, f.clauseIndex),
      clauseIndex: f.clauseIndex,
      pages: f.pages,
    });
    const explanation = String(f.explanation || f.body || "")
      .split("Retrieved statutory reference:")[0]
      .trim();
    const excerpt = showFullExcerpt
      ? unwrapPdfLines(f.clauseText || "")
      : f.matchedSpan
      ? unwrapPdfLines(f.matchedSpan)
      : "";
    const evLabel = f.evidenceStatus ? EVIDENCE_LABELS[f.evidenceStatus] || humanize(f.evidenceStatus) : null;

    return (
      <article className={`dk-pr-card is-${f.severity}`} key={f.id || idx}>
        <div className="dk-pr-card-head">
          <div>
            <div className="dk-pr-card-ref">
              {ref} · {f.stageName}
              {f.clauseType ? ` · ${f.clauseType}` : ""}
            </div>
            <h4 className="dk-pr-card-title">{f.title}</h4>
          </div>
          <span className={`dk-pr-sev is-${f.severity}`}>
            {f.severity === "low" ? "Balanced / Low" : humanize(f.severity)}
          </span>
        </div>

        {excerpt && <blockquote className="dk-pr-excerpt">“{excerpt}”</blockquote>}

        {explanation && (
          <p className="dk-pr-text">
            <strong>Assessment:</strong> {explanation}
          </p>
        )}

        {partyRole !== "neutral" && f.roleImpactSummary && (
          <p className="dk-pr-text">
            <strong>Perspective ({getPartyRoleLabel(report.domain, partyRole)}):</strong> {f.roleImpactSummary}
          </p>
        )}

        {f.recommendation && f.recommendation.trim() !== explanation && (
          <p className="dk-pr-text">
            <strong>Recommended Action:</strong> {f.recommendation}
          </p>
        )}

        {(f.citationLabel || f.citationId) && (
          <div className="dk-pr-citation">
            <strong>Statutory Reference:</strong> {f.citationLabel || f.citationId}
            {evLabel && <span className="dk-pr-ev"> · {evLabel}</span>}
            {isDetailed && f.supportingExcerpt && (
              <div className="dk-pr-cite-quote">“{unwrapPdfLines(f.supportingExcerpt)}”</div>
            )}
          </div>
        )}
      </article>
    );
  };

  return (
    <article
      className={`dk-print-doc dk-print-analysis ${isDetailed ? "is-detailed" : "is-executive"}`}
      aria-label={isDetailed ? "Detailed analysis report" : "Executive analysis report"}
    >
      {/* Header */}
      <header className="dk-pr-report-head">
        <div>
          <div className="dk-pr-brand">DocketAI</div>
          <div className="dk-pr-sub">
            {isDetailed ? "Detailed Contract Risk Analysis Report" : "Executive Contract Risk Summary"}
          </div>
        </div>
        <div className="dk-pr-meta-right">
          <div>Generated: {formatTimestamp(report.generatedAt)}</div>
          <div>
            Scope: {jurMeta.label} · {domainMeta.label}
          </div>
          <div>
            Version: <strong>{isRevised ? "Revised Working Version" : "Original Uploaded / Draft Version"}</strong>
          </div>
        </div>
      </header>

      {/* Metadata strip */}
      <section className="dk-pr-meta-grid">
        <div><span>Document</span><strong>{sourceLabel}</strong></div>
        <div><span>Perspective</span><strong>{getPartyRoleLabel(report.domain, partyRole)}</strong></div>
        <div><span>Provisions Reviewed</span><strong>{provisionsReviewed}</strong></div>
        <div><span>Document Version</span><strong>{isRevised ? "Revised" : "Original"}</strong></div>
      </section>

      {/* Warnings */}
      {warnings.length > 0 && (
        <section className="dk-pr-block">
          <h3 className="dk-pr-h3">Pre-Flight Notices</h3>
          <ul className="dk-pr-bullets">
            {warnings.map((w, i) => (
              <li key={i}>
                <strong>{humanize(w.code || "Notice")}:</strong> {w.message}
              </li>
            ))}
          </ul>
        </section>
      )}

      {/* Revision Delta if exporting revised version */}
      {isRevised && delta && (
        <section className="dk-pr-block dk-pr-delta-box">
          <h3 className="dk-pr-h3">Revision Impact Summary (Original → Revised)</h3>
          <p className="dk-pr-text">
            High Risk: {delta.highBefore ?? 0} → {delta.highAfter ?? 0} ·{" "}
            Medium Risk: {delta.mediumBefore ?? 0} → {delta.mediumAfter ?? 0} ·{" "}
            Cross-Clause Conflicts: {delta.conflictsBefore ?? 0} → {delta.conflictsAfter ?? 0}
          </p>
          {delta.resolved?.length > 0 && (
            <p className="dk-pr-text"><strong>Resolved / Reclassified:</strong> {delta.resolved.join(" · ")}</p>
          )}
          {delta.introduced?.length > 0 && (
            <p className="dk-pr-text"><strong>Newly Introduced / Changed:</strong> {delta.introduced.join(" · ")}</p>
          )}
        </section>
      )}

      {/* KPI Strip */}
      <section className="dk-pr-kpis">
        <div className="dk-pr-kpi is-high"><span>High Risk</span><strong>{highFlags.length}</strong></div>
        <div className="dk-pr-kpi is-med"><span>Medium Risk</span><strong>{medFlags.length}</strong></div>
        <div className="dk-pr-kpi is-conflict"><span>Conflicts</span><strong>{conflicts.length}</strong></div>
        <div className="dk-pr-kpi is-missing"><span>Missing</span><strong>{missing.length}</strong></div>
        <div className="dk-pr-kpi is-uncertain"><span>Uncertain</span><strong>{uncertainFlags.length}</strong></div>
        <div className="dk-pr-kpi is-low"><span>Balanced / Low</span><strong>{lowFlags.length}</strong></div>
      </section>

      {/* Meaningful summary note (especially important when 0 elevated findings!) */}
      <section className="dk-pr-summary-note">
        {elevatedFlags.length === 0 && conflicts.length === 0 ? (
          <p>
            <strong>Automated screening summary:</strong> No high-risk findings, medium-risk findings, or cross-clause contradictions were triggered across{" "}
            <strong>{provisionsReviewed}</strong> reviewed contractual provision{provisionsReviewed === 1 ? "" : "s"}
            {checklistTotal > 0 ? ` (${checklistPresent.length} of ${checklistTotal} standard domain checklist items present)` : ""}.{" "}
            Absence of detected risks reflects rule-based and retrieval screening only — it does <strong>not</strong> guarantee legal safety, commercial fairness, or statutory enforceability.
          </p>
        ) : (
          <p>
            <strong>Automated screening summary:</strong> Identified{" "}
            <strong>{highFlags.length}</strong> high-risk finding{highFlags.length === 1 ? "" : "s"},{" "}
            <strong>{medFlags.length}</strong> medium-risk finding{medFlags.length === 1 ? "" : "s"},{" "}
            <strong>{conflicts.length}</strong> cross-clause conflict{conflicts.length === 1 ? "" : "s"}, and{" "}
            <strong>{missing.length}</strong> missing standard protection{missing.length === 1 ? "" : "s"} across{" "}
            <strong>{provisionsReviewed}</strong> operative contractual provision{provisionsReviewed === 1 ? "" : "s"}.
            Multiple findings can arise inside the same clause.
          </p>
        )}
        {metadataCount > 0 && (
          <p className="dk-pr-subnote">
            Note: {metadataCount} non-contractual header, title, or disclaimer segment{metadataCount === 1 ? "" : "s"} were excluded from risk and balanced totals.
          </p>
        )}
      </section>

      {/* Elevated Findings */}
      {elevatedFlags.length > 0 && (
        <section className="dk-pr-block">
          <h3 className="dk-pr-h3">Elevated Risk Findings ({elevatedFlags.length})</h3>
          <div className="dk-pr-list">
            {elevatedFlags.map((f, i) => renderFindingCard(f, i, isDetailed))}
          </div>
        </section>
      )}

      {/* Cross-Clause Conflicts */}
      {conflicts.length > 0 && (
        <section className="dk-pr-block">
          <h3 className="dk-pr-h3">Cross-Clause Conflicts ({conflicts.length})</h3>
          <div className="dk-pr-list">
            {conflicts.map((c, i) => {
              const aRef = formatClauseRef({ heading: getClauseHeading(clauses, c.clauseAIndex), clauseIndex: c.clauseAIndex, short: true });
              const bRef = formatClauseRef({ heading: getClauseHeading(clauses, c.clauseBIndex), clauseIndex: c.clauseBIndex, short: true });
              return (
                <article className="dk-pr-card is-conflict" key={c.id || i}>
                  <div className="dk-pr-card-head">
                    <div>
                      <div className="dk-pr-card-ref">{aRef} ↔ {bRef}</div>
                      <h4 className="dk-pr-card-title">{c.title}</h4>
                    </div>
                    <span className="dk-pr-sev is-conflict">Conflict</span>
                  </div>
                  <p className="dk-pr-text">{c.description}</p>
                  <div className="dk-pr-conflict-pair">
                    <div><strong>{aRef}{c.valueA != null ? ` (${c.valueA})` : ""}:</strong> “{unwrapPdfLines(c.clauseAExcerpt || "Unavailable")}”</div>
                    <div><strong>{bRef}{c.valueB != null ? ` (${c.valueB})` : ""}:</strong> “{unwrapPdfLines(c.clauseBExcerpt || "Unavailable")}”</div>
                  </div>
                  {c.suggestedResolution && (
                    <p className="dk-pr-text"><strong>Suggested Resolution:</strong> {c.suggestedResolution}</p>
                  )}
                  {isDetailed && Array.isArray(c.reasoningTrace) && c.reasoningTrace.length > 0 && (
                    <div className="dk-pr-trace">
                      <strong>Reasoning Trace:</strong>
                      <ul>
                        {c.reasoningTrace.map((st, idx) => (
                          <li key={idx}>
                            <strong>{humanize(st.step)}</strong> —{" "}
                            <span>{String(st.compared || "").replace(/parties=\[[^\]]*\]/i, `Parties: ${humanizeParties(c.parties)}`)}</span>:{" "}
                            {st.reason}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </article>
              );
            })}
          </div>
        </section>
      )}

      {/* Checklist Coverage & Missing Protections */}
      {(missing.length > 0 || checklistPresent.length > 0) && (
        <section className="dk-pr-block">
          <h3 className="dk-pr-h3">
            Domain Checklist Coverage ({checklistPresent.length}/{checklistTotal || checklistPresent.length + missing.length} present)
          </h3>
          {missing.length > 0 && (
            <div className="dk-pr-checklist-row is-miss">
              <strong>Missing Protections ({missing.length}):</strong> {missing.join(" · ")}
            </div>
          )}
          {checklistPresent.length > 0 && (
            <div className="dk-pr-checklist-row is-ok">
              <strong>Detected Protections ({checklistPresent.length}):</strong>{" "}
              {checklistPresent.map((x) => (typeof x === "string" ? x : x.item)).filter(Boolean).join(" · ")}
            </div>
          )}
        </section>
      )}

      {/* Key Extracted Terms (always shown in executive when zero elevated risks, and always in detailed) */}
      {(isDetailed || elevatedFlags.length === 0) && (financialRows.length > 0 || deadlineRows.length > 0 || obligationRows.length > 0) && (
        <section className="dk-pr-block">
          <h3 className="dk-pr-h3">Extracted Obligations, Financial Terms &amp; Deadlines</h3>
          <table className="dk-pr-table">
            <thead>
              <tr>
                <th>Clause</th>
                <th>Amounts / Financial</th>
                <th>Deadlines &amp; Notice</th>
                <th>Key Obligations</th>
              </tr>
            </thead>
            <tbody>
              {keyTerms.map((r, i) => (
                <tr key={`${r.idx}-${i}`}>
                  <td><strong>{r.ref}</strong></td>
                  <td>{r.amounts.join("; ") || "—"}</td>
                  <td>{r.deadlines.join("; ") || "—"}</td>
                  <td>{r.obligations.join("; ") || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}

      {/* Detailed Mode: ALL remaining clauses (Uncertain + Low / Balanced) */}
      {isDetailed && (uncertainFlags.length > 0 || lowFlags.length > 0) && (
        <section className="dk-pr-block">
          <h3 className="dk-pr-h3">
            All Other Reviewed Provisions ({uncertainFlags.length + lowFlags.length})
          </h3>
          <div className="dk-pr-list">
            {[...uncertainFlags, ...lowFlags].map((f, i) => renderFindingCard(f, i, true))}
          </div>
        </section>
      )}

      {/* Executive Mode fallback list of reviewed headings when zero elevated risks */}
      {!isDetailed && elevatedFlags.length === 0 && lowFlags.length > 0 && (
        <section className="dk-pr-block">
          <h3 className="dk-pr-h3">Provisions Reviewed ({provisionsReviewed})</h3>
          <table className="dk-pr-table">
            <thead>
              <tr>
                <th>Reference</th>
                <th>Category</th>
                <th>Assessment</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {lowFlags.map((f, i) => (
                <tr key={f.id || i}>
                  <td><strong>{formatClauseRef({ heading: f.heading || getClauseHeading(clauses, f.clauseIndex), clauseIndex: f.clauseIndex, short: true })}</strong></td>
                  <td>{f.clauseType || "General"}</td>
                  <td>{f.title}</td>
                  <td>Balanced / Low</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}

      {/* Limitations & Disclaimer */}
      <footer className="dk-pr-disclaimer">
        <strong>Limitations &amp; Advisory Notice:</strong> This report is produced locally by DocketAI using deterministic rules, local semantic retrieval, and cross-clause constraint checks against the {jurMeta.label} statutory corpus. It is provided for informational contract screening only and does not constitute legal advice. Verify all findings, citations, and amendments against consolidated legislation and consult a qualified attorney before signing.
      </footer>
    </article>
  );
}
