import { useEffect, useMemo, useRef, useState } from "react";
import { generateDraft } from "../api/client";
import {
  INTERVIEW_FIELDS,
  OPTIONAL_DRAFT_FIELDS,
  getDomainMeta,
  getInitialAnswers,
  getInitialOptionalAnswers,
  getJurisdictionMeta,
  getPartyRoleLabel,
  isComboOperational,
} from "../data/jurisdictions";
import {
  copyTextToClipboard,
  downloadDraftAsText,
  downloadReportAsJson,
  formatTimestamp,
} from "../utils/exportDraft";
import { flushSync } from "react-dom";
import AnalysisLoader from "./AnalysisLoader";
import ErrorBanner from "./ErrorBanner";
import { CheckIcon, CopyIcon, DownloadIcon, PrinterIcon } from "./Icons";
import { AnalysisPrintReport, DraftPrintDocument } from "./print/PrintDocuments";
import ReportWorkspace from "./ReportWorkspace";
import RoleSelector from "./RoleSelector";
import ScopeSelector from "./ScopeSelector";

const STEPS = [
  { id: 0, label: "Settings" },
  { id: 1, label: "Parties" },
  { id: 2, label: "Commercial terms" },
  { id: 3, label: "Protections" },
  { id: 4, label: "Review & generate" },
];

const PARTY_NAMES = new Set(["party_a", "party_b", "landlord", "tenant"]);

function PreviewField({ value, placeholder, recentlyChanged }) {
  const filled = Boolean(String(value ?? "").trim());
  if (draftLocked) {
    return (
      <div id="panel-draft" role="tabpanel" aria-labelledby="tab-draft" className="st-review-shell">
        <div className="st-eval-lock" role="region" aria-label="Guided drafting locked">
          <div className="st-eval-lock-title">Guided Drafting Requires Evaluator Access</div>
          <p className="st-eval-lock-desc">
            Custom contract assembly is disabled for anonymous public demo visitors.
            {evaluatorConfigured
              ? " Sign in with Evaluator Access to generate and audit custom agreements on the hosted backend."
              : " Run DocketAI locally for unrestricted guided drafting."}
          </p>
          {evaluatorConfigured && onOpenEvaluatorModal && (
            <button type="button" className="st-eval-pill" onClick={onOpenEvaluatorModal}>
              Unlock Evaluator Access
            </button>
          )}
        </div>
      </div>
    );
  }

  return (
    <span className={`dk-pv-val ${filled ? "is-filled" : "is-blank"} ${recentlyChanged ? "is-updated" : ""}`}>
      {filled ? String(value).trim() : placeholder}
    </span>
  );
}

export default function DraftWorkspace({
  onHealthHint,
  onNotify,
  publicDemo = false,
  evaluator = null,
  evaluatorConfigured = false,
  onOpenEvaluatorModal = null,
}) {
  const draftLocked = publicDemo && !evaluator?.authenticated;

  useEffect(() => {
    if (draftLocked) {
      setOutput(null);
      setError(null);
    }
  }, [draftLocked]);
  const [step, setStep] = useState(0);
  const [jurisdiction, setJurisdiction] = useState("india");
  const [domain, setDomain] = useState("nda_service");
  const [answers, setAnswers] = useState(() => getInitialAnswers("nda_service"));
  const [partyRole, setPartyRole] = useState("neutral");
  const [optional, setOptional] = useState(() => getInitialOptionalAnswers("nda_service"));
  const [lastChanged, setLastChanged] = useState(null);
  const [fieldErrors, setFieldErrors] = useState({});
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [output, setOutput] = useState(null);
  const [copied, setCopied] = useState(false);
  const [activeOutputTab, setActiveOutputTab] = useState("audit");
  const [printMode, setPrintMode] = useState("agreement"); // "agreement" | "executive" | "detailed"
  const [showMobilePreview, setShowMobilePreview] = useState(false);
  const abortRef = useRef(null);

  const triggerDraftPrint = (mode) => {
    flushSync(() => setPrintMode(mode));
    window.requestAnimationFrame(() => window.setTimeout(() => window.print(), 50));
  };

  const allFields = INTERVIEW_FIELDS[domain] || [];
  const optionalFields = OPTIONAL_DRAFT_FIELDS[domain] || [];
  const partyFields = allFields.filter((f) => PARTY_NAMES.has(f.name));
  const commercialFields = allFields.filter((f) => !PARTY_NAMES.has(f.name));
  const operational = isComboOperational(jurisdiction, domain);
  const jurMeta = getJurisdictionMeta(jurisdiction);
  const domainMeta = getDomainMeta(domain);

  const markChanged = (name) => {
    setLastChanged(name);
    window.clearTimeout(window.__dkDraftGlow);
    window.__dkDraftGlow = window.setTimeout(() => setLastChanged(null), 1100);
  };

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

  const handleFieldChange = (name, value) => {
    setOutput(null);
    setAnswers((prev) => ({ ...prev, [name]: value }));
    markChanged(name);
    setFieldErrors((prev) => {
      if (!prev[name]) return prev;
      const copy = { ...prev };
      delete copy[name];
      return copy;
    });
  };

  const handleOptionalChange = (name, value) => {
    setOutput(null);
    setOptional((prev) => ({ ...prev, [name]: value }));
    markChanged(name);
    setFieldErrors((prev) => {
      if (!prev[name]) return prev;
      const copy = { ...prev };
      delete copy[name];
      return copy;
    });
  };

  const validateList = (list, store) => {
    const errs = {};
    for (const field of list) {
      const raw = String(store[field.name] ?? "").trim();
      if (field.required && !raw) {
        errs[field.name] = `${field.label} is required.`;
        continue;
      }
      if (field.type === "number" && raw) {
        const num = Number(raw);
        if (!Number.isInteger(num)) {
          errs[field.name] = "Enter a whole number.";
        } else if (typeof field.min === "number" && num < field.min) {
          errs[field.name] = `Must be at least ${field.min}.`;
        } else if (typeof field.max === "number" && num > field.max) {
          errs[field.name] = `Must be at most ${field.max}.`;
        }
      }
    }
    return errs;
  };

  const validateStep = (idx) => {
    if (idx === 0) return operational;
    if (idx === 1) {
      const errs = validateList(partyFields, answers);
      setFieldErrors(errs);
      return Object.keys(errs).length === 0;
    }
    if (idx === 2) {
      const errs = validateList(commercialFields, answers);
      setFieldErrors(errs);
      return Object.keys(errs).length === 0;
    }
    if (idx === 3) {
      const errs = validateList(optionalFields, optional);
      setFieldErrors(errs);
      return Object.keys(errs).length === 0;
    }
    return true;
  };

  const validateAll = () => {
    const errs = {
      ...validateList(allFields, answers),
      ...validateList(optionalFields, optional),
    };
    setFieldErrors(errs);
    return Object.keys(errs).length === 0;
  };

  const missingRequiredCount = useMemo(
    () => allFields.filter((f) => f.required && !String(answers[f.name] ?? "").trim()).length,
    [allFields, answers]
  );

  const handleGenerate = async (e) => {
    e?.preventDefault?.();
    if (!operational || loading) return;
    if (!validateAll()) {
      const firstErr = allFields.find((f) => f.required && !String(answers[f.name] ?? "").trim());
      if (firstErr) setStep(PARTY_NAMES.has(firstErr.name) ? 1 : 2);
      return;
    }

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
      onNotify?.("Draft assembled and audited.");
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
    setStep(0);
  };

  const handleCopy = async () => {
    if (!output?.draftText) return;
    const ok = await copyTextToClipboard(output.draftText);
    if (ok) {
      setCopied(true);
      onNotify?.("Draft copied to clipboard.");
      window.setTimeout(() => setCopied(false), 2000);
    }
  };

  const renderField = (field, store, onChange, prefix) => {
    const inputId = `${prefix}-${field.name}`;
    const value = store[field.name] ?? "";
    const fieldError = fieldErrors[field.name];
    const placeholder =
      field.placeholder && typeof field.placeholder === "object"
        ? field.placeholder[jurisdiction] || ""
        : field.placeholder;

    if (draftLocked) {
    return (
      <div id="panel-draft" role="tabpanel" aria-labelledby="tab-draft" className="st-review-shell">
        <div className="st-eval-lock" role="region" aria-label="Guided drafting locked">
          <div className="st-eval-lock-title">Guided Drafting Requires Evaluator Access</div>
          <p className="st-eval-lock-desc">
            Custom contract assembly is disabled for anonymous public demo visitors.
            {evaluatorConfigured
              ? " Sign in with Evaluator Access to generate and audit custom agreements on the hosted backend."
              : " Run DocketAI locally for unrestricted guided drafting."}
          </p>
          {evaluatorConfigured && onOpenEvaluatorModal && (
            <button type="button" className="st-eval-pill" onClick={onOpenEvaluatorModal}>
              Unlock Evaluator Access
            </button>
          )}
        </div>
      </div>
    );
  }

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
            onChange={(e) => onChange(field.name, e.target.value)}
          >
            {field.options.map((opt) => {
              const val = typeof opt === "object" ? opt.value : opt;
              const lbl = typeof opt === "object" ? opt.label : opt;
              return <option key={val} value={val}>{lbl}</option>;
            })}
          </select>
        ) : field.type === "textarea" ? (
          <textarea
            id={inputId}
            rows={field.rows || 3}
            value={value}
            placeholder={placeholder}
            disabled={loading}
            aria-invalid={Boolean(fieldError)}
            onChange={(e) => onChange(field.name, e.target.value)}
          />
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
            onChange={(e) => onChange(field.name, e.target.value)}
          />
        )}
        {fieldError && <div className="field-error">{fieldError}</div>}
      </div>
    );
  };

  if (loading) {
    if (draftLocked) {
    return (
      <div id="panel-draft" role="tabpanel" aria-labelledby="tab-draft" className="st-review-shell">
        <div className="st-eval-lock" role="region" aria-label="Guided drafting locked">
          <div className="st-eval-lock-title">Guided Drafting Requires Evaluator Access</div>
          <p className="st-eval-lock-desc">
            Custom contract assembly is disabled for anonymous public demo visitors.
            {evaluatorConfigured
              ? " Sign in with Evaluator Access to generate and audit custom agreements on the hosted backend."
              : " Run DocketAI locally for unrestricted guided drafting."}
          </p>
          {evaluatorConfigured && onOpenEvaluatorModal && (
            <button type="button" className="st-eval-pill" onClick={onOpenEvaluatorModal}>
              Unlock Evaluator Access
            </button>
          )}
        </div>
      </div>
    );
  }

  return (
      <div id="panel-draft" role="tabpanel" aria-labelledby="tab-draft" className="dk-center-stage">
        <AnalysisLoader
          title="Assembling draft & running audit"
          subtitle={`Generating ${domainMeta.label} for ${jurMeta.label} and evaluating every clause.`}
          onCancel={() => abortRef.current?.abort()}
        />
      </div>
    );
  }

  if (output) {
    const totalFlags =
      (output.report?.stages?.Signing?.length ?? 0) +
      (output.report?.stages?.Performance?.length ?? 0) +
      (output.report?.stages?.Termination?.length ?? 0);

    if (draftLocked) {
    return (
      <div id="panel-draft" role="tabpanel" aria-labelledby="tab-draft" className="st-review-shell">
        <div className="st-eval-lock" role="region" aria-label="Guided drafting locked">
          <div className="st-eval-lock-title">Guided Drafting Requires Evaluator Access</div>
          <p className="st-eval-lock-desc">
            Custom contract assembly is disabled for anonymous public demo visitors.
            {evaluatorConfigured
              ? " Sign in with Evaluator Access to generate and audit custom agreements on the hosted backend."
              : " Run DocketAI locally for unrestricted guided drafting."}
          </p>
          {evaluatorConfigured && onOpenEvaluatorModal && (
            <button type="button" className="st-eval-pill" onClick={onOpenEvaluatorModal}>
              Unlock Evaluator Access
            </button>
          )}
        </div>
      </div>
    );
  }

  return (
      <div id="panel-draft" role="tabpanel" aria-labelledby="tab-draft" className="dk-report-stage">
        <div className="draft-results-stack">
          <div className="report-header">
            <div>
              <div className="report-kicker">Final Generated Contract</div>
              <h2 className="report-title">{domainMeta.label} — {jurMeta.label}</h2>
              <div className="report-badges">
                <span className="meta-pill">Baseline Template</span>
                <span className="meta-pill">{getPartyRoleLabel(domain, partyRole)}</span>
                <span className="report-time">Generated {formatTimestamp(output.report?.generatedAt)}</span>
              </div>
            </div>

            <div className="draft-header-actions">
              <button type="button" className="secondary-btn sm" onClick={() => setOutput(null)}>
                Edit Inputs
              </button>
              <button type="button" className="secondary-btn sm" onClick={handleCopy}>
                {copied ? <CheckIcon size={15} /> : <CopyIcon size={15} />}
                <span>{copied ? "Copied" : "Copy"}</span>
              </button>
              <button type="button" className="primary-btn sm" onClick={() => triggerDraftPrint("agreement")}>
                <PrinterIcon size={15} />
                <span>Agreement PDF</span>
              </button>
              <details className="dk-export-menu">
                <summary className="secondary-btn sm">
                  <DownloadIcon size={13} />
                  <span>More</span>
                </summary>
                <div className="dk-export-popover">
                  <button type="button" onClick={() => triggerDraftPrint("executive")}>
                    <PrinterIcon size={13} /> Analysis PDF (Executive)
                  </button>
                  <button type="button" onClick={() => triggerDraftPrint("detailed")}>
                    <PrinterIcon size={13} /> Analysis PDF (Detailed)
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      downloadDraftAsText(output.draftText, {
                        jurisdiction: output.report?.jurisdiction || jurisdiction,
                        domain: output.report?.domain || domain,
                      });
                      onNotify?.("Downloaded draft (.txt)");
                    }}
                  >
                    <DownloadIcon size={13} /> Download Agreement (.txt)
                  </button>
                  <button
                    type="button"
                    onClick={() => downloadReportAsJson(output.report, `draft-${jurisdiction}-${domain}`)}
                  >
                    Download JSON Report
                  </button>
                </div>
              </details>
            </div>
          </div>

          <div className="subview-tabs" role="tablist" aria-label="Draft output view">
            <button
              type="button"
              role="tab"
              aria-selected={activeOutputTab === "audit"}
              className={`subview-tab ${activeOutputTab === "audit" ? "active" : ""}`}
              onClick={() => setActiveOutputTab("audit")}
            >
              <span>Risk Audit</span>
              <span className="count-pill">{totalFlags}</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeOutputTab === "document"}
              className={`subview-tab ${activeOutputTab === "document" ? "active" : ""}`}
              onClick={() => setActiveOutputTab("document")}
            >
              <span>Contract Text</span>
            </button>
          </div>

          <div hidden={activeOutputTab !== "document"} className="draft-document-card">
            <div className="draft-doc-notice">
              Generated baseline contract — review findings and checklist items before signing.
            </div>
            <pre className="draft-document-text">{output.draftText}</pre>
          </div>
          <div hidden={activeOutputTab !== "audit"} className="draft-audit-combined">
            <ReportWorkspace report={output.report} sourceLabel={`${domainMeta.label} Draft`} compactHeader suppressPrint />
          </div>

          {printMode === "agreement" ? (
            <DraftPrintDocument
              draftText={output.draftText}
              report={output.report}
              sourceLabel={`${domainMeta.label} — ${jurMeta.label}`}
            />
          ) : (
            <AnalysisPrintReport
              report={output.report}
              mode={printMode}
              sourceLabel={`${domainMeta.label} Draft`}
            />
          )}
        </div>
      </div>
    );
  }

  if (draftLocked) {
    return (
      <div id="panel-draft" role="tabpanel" aria-labelledby="tab-draft" className="st-review-shell">
        <div className="st-eval-lock" role="region" aria-label="Guided drafting locked">
          <div className="st-eval-lock-title">Guided Drafting Requires Evaluator Access</div>
          <p className="st-eval-lock-desc">
            Custom contract assembly is disabled for anonymous public demo visitors.
            {evaluatorConfigured
              ? " Sign in with Evaluator Access to generate and audit custom agreements on the hosted backend."
              : " Run DocketAI locally for unrestricted guided drafting."}
          </p>
          {evaluatorConfigured && onOpenEvaluatorModal && (
            <button type="button" className="st-eval-pill" onClick={onOpenEvaluatorModal}>
              Unlock Evaluator Access
            </button>
          )}
        </div>
      </div>
    );
  }

  return (
    <div id="panel-draft" role="tabpanel" aria-labelledby="tab-draft" className="dk-draft-studio">
      <div className="dk-studio-head">
        <div>
          <h1 className="dk-studio-title">Guided drafting</h1>
          <p className="dk-studio-sub">Configure key terms step by step with a live draft preview.</p>
        </div>
        <button
          type="button"
          className="secondary-btn sm dk-mobile-preview-btn"
          onClick={() => setShowMobilePreview((v) => !v)}
        >
          {showMobilePreview ? "Hide Preview" : "Live Preview"}
        </button>
      </div>

      <ol className="dk-stepper" aria-label="Drafting steps">
        {STEPS.map((s) => {
          const isActive = step === s.id;
          const isDone = step > s.id;
          if (draftLocked) {
    return (
      <div id="panel-draft" role="tabpanel" aria-labelledby="tab-draft" className="st-review-shell">
        <div className="st-eval-lock" role="region" aria-label="Guided drafting locked">
          <div className="st-eval-lock-title">Guided Drafting Requires Evaluator Access</div>
          <p className="st-eval-lock-desc">
            Custom contract assembly is disabled for anonymous public demo visitors.
            {evaluatorConfigured
              ? " Sign in with Evaluator Access to generate and audit custom agreements on the hosted backend."
              : " Run DocketAI locally for unrestricted guided drafting."}
          </p>
          {evaluatorConfigured && onOpenEvaluatorModal && (
            <button type="button" className="st-eval-pill" onClick={onOpenEvaluatorModal}>
              Unlock Evaluator Access
            </button>
          )}
        </div>
      </div>
    );
  }

  return (
            <li key={s.id}>
              <button
                type="button"
                className={`dk-step ${isActive ? "active" : ""} ${isDone ? "done" : ""}`}
                onClick={() => setStep(s.id)}
              >
                <span className="dk-step-num">{isDone ? "✓" : s.id + 1}</span>
                <span className="dk-step-label">{s.label}</span>
              </button>
            </li>
          );
        })}
      </ol>

      <div className="dk-studio-grid">
        <form className="dk-step-card" onSubmit={handleGenerate} noValidate>
          {step === 0 && (
            <div className="dk-step-body">
              <h3>Agreement settings</h3>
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
                onChange={(role) => setPartyRole(role)}
              />
            </div>
          )}

          {step === 1 && (
            <div className="dk-step-body">
              <h3>Party information</h3>
              {partyFields.map((f) => renderField(f, answers, handleFieldChange, "draft-field"))}
            </div>
          )}

          {step === 2 && (
            <div className="dk-step-body">
              <h3>Commercial terms</h3>
              {commercialFields.map((f) => renderField(f, answers, handleFieldChange, "draft-field"))}
            </div>
          )}

          {step === 3 && (
            <div className="dk-step-body">
              <h3>Additional protections</h3>
              <p className="dk-step-hint">Optional preferences — leave blank to use safe defaults.</p>
              {optionalFields.map((f) => renderField(f, optional, handleOptionalChange, "draft-opt"))}
            </div>
          )}

          {step === 4 && (
            <div className="dk-step-body">
              <h3>Review &amp; generate</h3>
              <dl className="dk-review-list">
                <div><dt>Jurisdiction</dt><dd>{jurMeta.label}</dd></div>
                <div><dt>Agreement</dt><dd>{domainMeta.label}</dd></div>
                <div><dt>Perspective</dt><dd>{getPartyRoleLabel(domain, partyRole)}</dd></div>
                {allFields.map((f) => (
                  <div key={f.name}>
                    <dt>{f.label}</dt>
                    <dd className={!String(answers[f.name] ?? "").trim() ? "is-missing" : ""}>
                      {String(answers[f.name] ?? "").trim() || "Missing"}
                    </dd>
                  </div>
                ))}
                {optionalFields.map((f) => {
                  const val = String(optional[f.name] ?? "").trim();
                  return val ? (
                    <div key={f.name}><dt>{f.label}</dt><dd>{val}</dd></div>
                  ) : null;
                })}
              </dl>
            </div>
          )}

          <ErrorBanner title="Drafting error" message={error} onDismiss={() => setError(null)} />

          <div className="dk-step-nav">
            <button
              type="button"
              className="secondary-btn sm"
              onClick={step === 0 ? handleReset : () => setStep((s) => Math.max(0, s - 1))}
            >
              {step === 0 ? "Reset" : "Back"}
            </button>
            {step < 4 ? (
              <button
                type="button"
                className="primary-btn sm"
                disabled={!operational && step === 0}
                onClick={() => {
                  if (validateStep(step)) setStep((s) => Math.min(4, s + 1));
                }}
              >
                Continue
              </button>
            ) : (
              <button
                type="submit"
                className="primary-btn sm"
                disabled={!operational || loading}
              >
                Generate Draft &amp; Audit
              </button>
            )}
          </div>
        </form>

        <aside className={`dk-preview-card ${showMobilePreview ? "is-mobile-open" : ""}`} aria-label="Live draft preview">
          <div className="dk-preview-head">
            <strong>Live preview</strong>
            <span className={`dk-preview-badge ${missingRequiredCount > 0 ? "is-incomplete" : "is-ready"}`}>
              {missingRequiredCount > 0 ? `Incomplete · ${missingRequiredCount} left` : "Ready to generate"}
            </span>
          </div>

          <div className="dk-preview-paper">
            <div className="dk-pv-title">{domainMeta.label.toUpperCase()}</div>
            <div className="dk-pv-meta">
              Governing jurisdiction: <PreviewField value={jurMeta.label} placeholder="[Jurisdiction]" />
            </div>

            {domain === "nda_service" ? (
              <>
                <p>
                  This agreement is entered into between{" "}
                  <PreviewField value={answers.party_a} placeholder="[Disclosing Party]" recentlyChanged={lastChanged === "party_a"} />{" "}
                  and{" "}
                  <PreviewField value={answers.party_b} placeholder="[Receiving Party]" recentlyChanged={lastChanged === "party_b"} />.
                </p>
                <p>
                  <strong>Scope:</strong>{" "}
                  <PreviewField value={answers.scope} placeholder="[Scope of work or evaluation purpose]" recentlyChanged={lastChanged === "scope"} />
                </p>
                <p>
                  <strong>Term &amp; renewal:</strong> Initial term of{" "}
                  <PreviewField value={answers.term_months} placeholder="12" recentlyChanged={lastChanged === "term_months"} />{" "}
                  month(s). Auto-renewal:{" "}
                  <PreviewField value={answers.auto_renew} placeholder="No" recentlyChanged={lastChanged === "auto_renew"} />.
                </p>
                <p>
                  <strong>Protections:</strong> Confidentiality survival of{" "}
                  <PreviewField value={optional.confidentiality_years} placeholder="3" recentlyChanged={lastChanged === "confidentiality_years"} />{" "}
                  year(s); liability cap at{" "}
                  <PreviewField value={optional.liability_cap_months} placeholder="12" recentlyChanged={lastChanged === "liability_cap_months"} />{" "}
                  months of fees; disputes via{" "}
                  <PreviewField value={optional.dispute_method} placeholder="arbitration" recentlyChanged={lastChanged === "dispute_method"} />.
                </p>
              </>
            ) : (
              <>
                <p>
                  This residential tenancy is made between{" "}
                  <PreviewField value={answers.landlord} placeholder="[Landlord Legal Name]" recentlyChanged={lastChanged === "landlord"} />{" "}
                  (Landlord) and{" "}
                  <PreviewField value={answers.tenant} placeholder="[Tenant Legal Name]" recentlyChanged={lastChanged === "tenant"} />{" "}
                  (Tenant).
                </p>
                <p>
                  <strong>Premises &amp; rent:</strong>{" "}
                  <PreviewField value={optional.property_address} placeholder="[Property address — optional]" recentlyChanged={lastChanged === "property_address"} />.
                  Monthly rent:{" "}
                  <PreviewField value={optional.monthly_rent} placeholder="[Optional monthly rent]" recentlyChanged={lastChanged === "monthly_rent"} />{" "}
                  due on day{" "}
                  <PreviewField value={optional.rent_due_day} placeholder="[due day]" recentlyChanged={lastChanged === "rent_due_day"} />.
                </p>
                <p>
                  <strong>Term &amp; deposit:</strong> Fixed term of{" "}
                  <PreviewField value={answers.term_months} placeholder="11" recentlyChanged={lastChanged === "term_months"} />{" "}
                  month(s); security deposit{" "}
                  <PreviewField value={answers.deposit_amount} placeholder="[Deposit amount]" recentlyChanged={lastChanged === "deposit_amount"} />;
                  renewal/termination notice{" "}
                  <PreviewField value={answers.renewal_notice_days} placeholder="30" recentlyChanged={lastChanged === "renewal_notice_days"} />{" "}
                  days.
                </p>
              </>
            )}

            <div className="dk-pv-footnote">
              Live outline only — final statutory language is assembled when you click <em>Generate Draft &amp; Audit</em>.
            </div>
          </div>
        </aside>
      </div>
    </div>
  );
}
