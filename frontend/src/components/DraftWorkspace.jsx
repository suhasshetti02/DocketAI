import { useRef, useState } from "react";
import { generateDraft } from "../api/client";
import {
  INTERVIEW_FIELDS,
  OPTIONAL_DRAFT_FIELDS,
  getDomainMeta,
  getInitialAnswers,
  getInitialOptionalAnswers,
  getJurisdictionMeta,
  isComboOperational,
} from "../data/jurisdictions";
import {
  copyTextToClipboard,
  downloadDraftAsText,
  downloadReportAsJson,
  formatTimestamp,
} from "../utils/exportDraft";
import AnalysisLoader from "./AnalysisLoader";
import EmptyState from "./EmptyState";
import ErrorBanner from "./ErrorBanner";
import { CheckIcon, CopyIcon, DownloadIcon, PrinterIcon } from "./Icons";
import ReportWorkspace from "./ReportWorkspace";
import RoleSelector from "./RoleSelector";
import ScopeSelector from "./ScopeSelector";

export default function DraftWorkspace({ onHealthHint }) {
  const [jurisdiction, setJurisdiction] = useState("india");
  const [domain, setDomain] = useState("nda_service");
  const [answers, setAnswers] = useState(() => getInitialAnswers("nda_service"));
  const [partyRole, setPartyRole] = useState("neutral");
  const [optional, setOptional] = useState(() => getInitialOptionalAnswers("nda_service"));
  const [fieldErrors, setFieldErrors] = useState({});
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [output, setOutput] = useState(null);
  const [copied, setCopied] = useState(false);
  const [activeOutputTab, setActiveOutputTab] = useState("audit");
  const abortRef = useRef(null);

  const fields = INTERVIEW_FIELDS[domain] || [];
  const optionalFields = OPTIONAL_DRAFT_FIELDS[domain] || [];
  const operational = isComboOperational(jurisdiction, domain);
  const jurMeta = getJurisdictionMeta(jurisdiction);
  const domainMeta = getDomainMeta(domain);

  const handleJurisdictionChange = (nextJur) => {
    if (nextJur !== jurisdiction) setOutput(null);
    setJurisdiction(nextJur);
    if (nextJur === "us" && domain !== "nda_service") {
      setDomain("nda_service");
      setAnswers(getInitialAnswers("nda_service"));
      setOptional(getInitialOptionalAnswers("nda_service"));
      setPartyRole("neutral");
      setFieldErrors({});
    }
    setError(null);
  };

  const handleDomainChange = (nextDomain) => {
    setDomain(nextDomain);
    setAnswers(getInitialAnswers(nextDomain));
    setOptional(getInitialOptionalAnswers(nextDomain));
    setPartyRole("neutral");
    setFieldErrors({});
    setError(null);
    setOutput(null);
  };

  const handleOptionalChange = (name, value) => {
    setOutput(null);
    setOptional((prev) => ({ ...prev, [name]: value }));
    setFieldErrors((prev) => {
      if (!prev[name]) return prev;
      const copy = { ...prev };
      delete copy[name];
      return copy;
    });
  };

  const handleFieldChange = (name, value) => {
    setOutput(null);
    setAnswers((prev) => ({ ...prev, [name]: value }));
    setFieldErrors((prev) => {
      if (!prev[name]) return prev;
      const copy = { ...prev };
      delete copy[name];
      return copy;
    });
  };

  const validateAnswers = () => {
    const nextErrors = {};
    for (const field of [...fields, ...optionalFields]) {
      const raw = String((field.required === undefined ? optional : answers)[field.name] ?? "").trim();
      if (field.required && !raw) {
        nextErrors[field.name] = `${field.label} is required.`;
        continue;
      }
      if (field.type === "number" && raw) {
        const num = Number(raw);
        if (!Number.isInteger(num)) {
          nextErrors[field.name] = "Enter a whole number.";
        } else if (typeof field.min === "number" && num < field.min) {
          nextErrors[field.name] = `Must be at least ${field.min}.`;
        } else if (typeof field.max === "number" && num > field.max) {
          nextErrors[field.name] = `Must be at most ${field.max}.`;
        }
      }
    }
    setFieldErrors(nextErrors);
    return Object.keys(nextErrors).length === 0;
  };

  const handleGenerate = async (e) => {
    e.preventDefault();
    if (!operational || loading) return;
    if (!validateAnswers()) return;

    const controller = new AbortController();
    abortRef.current = controller;
    setLoading(true);
    setError(null);
    setCopied(false);

    try {
      const res = await generateDraft({
        jurisdiction,
        domain,
        partyRole,
        answers: {
          ...answers,
          ...Object.fromEntries(
            Object.entries(optional).filter(([, v]) => String(v ?? "").trim() !== "")
          ),
        },
        signal: controller.signal,
      });
      setOutput(res);
      setActiveOutputTab("audit");
      onHealthHint?.(true);
    } catch (err) {
      setError(err.message || "Draft generation failed.");
      if ((err.message || "").includes("Cannot reach Docket backend")) {
        onHealthHint?.(false);
      }
    } finally {
      setLoading(false);
      abortRef.current = null;
    }
  };

  const handleReset = () => {
    abortRef.current?.abort();
    setAnswers(getInitialAnswers(domain));
    setOptional(getInitialOptionalAnswers(domain));
    setFieldErrors({});
    setError(null);
    setOutput(null);
    setCopied(false);
  };

  const handleCopy = async () => {
    if (!output?.draftText) return;
    const ok = await copyTextToClipboard(output.draftText);
    if (ok) {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    }
  };

  const totalFlags = output?.report?.stages
    ? (output.report.stages.Signing?.length ?? 0) +
      (output.report.stages.Performance?.length ?? 0) +
      (output.report.stages.Termination?.length ?? 0)
    : 0;

  return (
    <div id="panel-draft" role="tabpanel" aria-labelledby="tab-draft" className="workspace-split">
      {/* Left Interview Configuration Rail */}
      <aside className="config-rail">
        <form className="panel-card" onSubmit={handleGenerate} noValidate>
          <div className="panel-card-header">
            <h2>Guided Contract Drafting</h2>
            <p>
              Provide core commercial terms to assemble a deterministic baseline draft and run the identical risk pipeline.
            </p>
          </div>

          <ScopeSelector
            idPrefix="draft"
            jurisdiction={jurisdiction}
            domain={domain}
            onJurisdictionChange={handleJurisdictionChange}
            onDomainChange={handleDomainChange}
            disabled={loading}
          />

          <RoleSelector
            idPrefix="draft"
            domain={domain}
            value={partyRole}
            disabled={loading}
            onChange={(role) => {
              if (role !== partyRole) setOutput(null);
              setPartyRole(role);
            }}
          />

          <div className="interview-fields">
            {fields.map((field) => {
              const inputId = `draft-field-${field.name}`;
              const value = answers[field.name] ?? "";
              const fieldError = fieldErrors[field.name];

              return (
                <div className="control-group" key={field.name}>
                  <label className="field-label" htmlFor={inputId}>
                    {field.label}
                    {field.required && <span className="req-star" aria-hidden="true"> *</span>}
                  </label>

                  {field.type === "select" ? (
                    <select
                      id={inputId}
                      value={value}
                      disabled={loading}
                      aria-invalid={Boolean(fieldError)}
                      onChange={(e) => handleFieldChange(field.name, e.target.value)}
                    >
                      {field.options.map((opt) => (
                        <option key={opt} value={opt}>
                          {opt}
                        </option>
                      ))}
                    </select>
                  ) : field.type === "textarea" ? (
                    <textarea
                      id={inputId}
                      rows={field.rows || 2}
                      value={value}
                      placeholder={field.placeholder}
                      disabled={loading}
                      aria-invalid={Boolean(fieldError)}
                      onChange={(e) => handleFieldChange(field.name, e.target.value)}
                    />
                  ) : (
                    <input
                      id={inputId}
                      type={field.type || "text"}
                      min={field.min}
                      max={field.max}
                      value={value}
                      placeholder={field.placeholder}
                      disabled={loading}
                      aria-invalid={Boolean(fieldError)}
                      onChange={(e) => handleFieldChange(field.name, e.target.value)}
                    />
                  )}

                  {fieldError && <div className="field-error">{fieldError}</div>}
                </div>
              );
            })}
          </div>

          <details
            className="optional-prefs"
            open={optionalFields.some((f) => fieldErrors[f.name]) ? true : undefined}
          >
            <summary>Optional Commercial Preferences</summary>
            <div className="optional-prefs-body">
              {optionalFields.map((field) => {
                const inputId = `draft-opt-${field.name}`;
                const value = optional[field.name] ?? "";
                const fieldError = fieldErrors[field.name];
                const placeholder =
                  field.placeholder && typeof field.placeholder === "object"
                    ? field.placeholder[jurisdiction] || ""
                    : field.placeholder;
                return (
                  <div className="control-group" key={field.name}>
                    <label className="field-label" htmlFor={inputId}>{field.label}</label>
                    {field.type === "select" ? (
                      <select
                        id={inputId}
                        value={value}
                        disabled={loading}
                        onChange={(e) => handleOptionalChange(field.name, e.target.value)}
                      >
                        {field.options.map((opt) => (
                          <option key={opt.value} value={opt.value}>{opt.label}</option>
                        ))}
                      </select>
                    ) : (
                      <input
                        id={inputId}
                        type={field.type || "text"}
                        min={field.min}
                        max={field.max}
                        value={value}
                        placeholder={placeholder}
                        disabled={loading}
                        aria-invalid={Boolean(fieldError)}
                        onChange={(e) => handleOptionalChange(field.name, e.target.value)}
                      />
                    )}
                    {fieldError && <div className="field-error">{fieldError}</div>}
                  </div>
                );
              })}
              <div className="field-hint">Blank fields use safe defaults from the clause bank.</div>
            </div>
          </details>

          <ErrorBanner
            title="Drafting Error"
            message={error}
            onDismiss={() => setError(null)}
          />

          <div className="action-stack">
            <button
              type="submit"
              className="primary-btn full-width"
              disabled={!operational || loading}
            >
              {loading ? "Generating & Auditing…" : "Generate Draft & Audit"}
            </button>

            <button
              type="button"
              className="secondary-btn full-width"
              disabled={loading}
              onClick={handleReset}
            >
              Reset Form
            </button>
          </div>
        </form>
      </aside>

      {/* Main Draft & Audit Canvas */}
      <main className="results-canvas">
        {loading ? (
          <AnalysisLoader
            title="Assembling Draft & Running Risk Pipeline"
            subtitle={`Generating ${domainMeta.label} text for ${jurMeta.label} and auditing every clause via POST /api/draft.`}
            onCancel={() => abortRef.current?.abort()}
          />
        ) : output ? (
          <div className="draft-results-stack">
            <div className="report-header">
              <div>
                <div className="report-kicker">Draft & Risk Audit Output</div>
                <h2 className="report-title">
                  {domainMeta.label} — {jurMeta.label}
                </h2>
                <div className="report-badges">
                  <span className="meta-pill">Deterministic Clause Assembly</span>
                  <span className="meta-pill">
                    {output.report?.llmEnabled
                      ? "Gemini-Assisted Explanation"
                      : "Deterministic Scoring"}
                  </span>
                  <span className="report-time">
                    Generated {formatTimestamp(output.report?.generatedAt)}
                  </span>
                </div>
              </div>

              <div className="draft-header-actions">
                <button
                  type="button"
                  className="secondary-btn sm"
                  onClick={handleCopy}
                >
                  {copied ? <CheckIcon size={15} /> : <CopyIcon size={15} />}
                  <span>{copied ? "Copied" : "Copy Draft"}</span>
                </button>
                <button
                  type="button"
                  className="secondary-btn sm"
                  onClick={() =>
                    downloadDraftAsText(output.draftText, {
                      jurisdiction: output.report?.jurisdiction || jurisdiction,
                      domain: output.report?.domain || domain,
                    })
                  }
                >
                  <DownloadIcon size={15} />
                  <span>Download (.txt)</span>
                </button>
                <button
                  type="button"
                  className="secondary-btn sm"
                  onClick={() =>
                    downloadReportAsJson(
                      output.report,
                      `draft-${jurisdiction}-${domain}`
                    )
                  }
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
                  <span>Print / PDF</span>
                </button>
              </div>
            </div>

            {/* Sub-view Switcher between Risk Audit and Contract Text */}
            <div className="subview-tabs" role="tablist" aria-label="Draft output view">
              <button
                type="button"
                role="tab"
                aria-selected={activeOutputTab === "audit"}
                className={`subview-tab ${activeOutputTab === "audit" ? "active" : ""}`}
                onClick={() => setActiveOutputTab("audit")}
              >
                <span>Risk Audit Report</span>
                <span className="count-pill">{totalFlags}</span>
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={activeOutputTab === "document"}
                className={`subview-tab ${activeOutputTab === "document" ? "active" : ""}`}
                onClick={() => setActiveOutputTab("document")}
              >
                <span>Assembled Draft Text</span>
              </button>
            </div>

            {activeOutputTab === "document" ? (
              <div className="draft-document-card">
                <div className="draft-doc-notice">
                  Baseline template clauses assembled deterministically from your interview inputs.
                  Review both the flagged clauses and checklist gaps in the Risk Audit Report before execution.
                </div>
                <pre className="draft-document-text">{output.draftText}</pre>
              </div>
            ) : (
              <div className="draft-audit-combined">
                <div className="draft-preview-strip">
                  <div className="draft-preview-header">
                    <strong>Draft Preview</strong>
                    <button
                      type="button"
                      className="text-btn"
                      onClick={() => setActiveOutputTab("document")}
                    >
                      Open full text
                    </button>
                  </div>
                  <p className="draft-preview-snippet">
                    {output.draftText.split("\n\n").slice(0, 2).join("  ")}
                  </p>
                </div>

                <ReportWorkspace
                  report={output.report}
                  sourceLabel={`${domainMeta.label} Draft`}
                  compactHeader
                />
              </div>
            )}
          </div>
        ) : (
          <EmptyState
            title="Complete the guided interview to assemble and audit a draft"
            description="Docket constructs a deterministic starter contract from your deal parameters and immediately runs it through the full clause classification, statutory grounding, and risk-flagging pipeline."
            steps={[
              {
                title: "Structured Deal Terms",
                detail:
                  "Enter party names, term length, renewal rules, and commercial scope or deposit terms.",
              },
              {
                title: "Same Risk Engine as Check",
                detail:
                  "Every generated clause is evaluated against the selected jurisdiction corpus so gaps in the baseline template remain transparent.",
              },
              {
                title: "Verified Export",
                detail:
                  "Copy clean draft text directly, download as plain text (.txt), or export the structured JSON risk audit.",
              },
            ]}
          />
        )}
      </main>
    </div>
  );
}
