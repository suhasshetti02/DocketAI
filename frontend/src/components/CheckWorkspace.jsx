import { useEffect, useRef, useState } from "react";
import { analyzeContract } from "../api/client";
import {
  CONTRACT_TYPES,
  JURISDICTIONS,
  PARTY_ROLES,
  getJurisdictionMeta,
  isComboOperational,
} from "../data/jurisdictions";
import { BUNDLED_SAMPLES, sampleToFile } from "../data/sampleContracts";
import AnalysisLoader from "./AnalysisLoader";
import ErrorBanner from "./ErrorBanner";
import FileDropzone from "./FileDropzone";
import ReportWorkspace from "./ReportWorkspace";

export default function CheckWorkspace({
  onHealthHint,
  onNotify,
  publicDemo = false,
  evaluator = null,
  evaluatorConfigured = false,
  onOpenEvaluatorModal = null,
}) {
  const isEvalActive = Boolean(evaluator?.authenticated);
  const uploadLocked = publicDemo && !isEvalActive;
  const maxUploadMb = publicDemo ? (evaluator?.limits?.maxUploadMb || 3) : 15;
  const maxPages = evaluator?.limits?.maxPages || 40;

  useEffect(() => {
    if (publicDemo && !isEvalActive) {
      setFile(null);
      setReport(null);
      setAnalyzedFilename("");
      setError(null);
    }
  }, [publicDemo, isEvalActive]);
  const [jurisdiction, setJurisdiction] = useState("india");
  const [domain, setDomain] = useState("nda_service");
  const [partyRole, setPartyRole] = useState("neutral");
  const [file, setFile] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [report, setReport] = useState(null);
  const [analyzedFilename, setAnalyzedFilename] = useState("");
  const abortRef = useRef(null);

  const operational = isComboOperational(jurisdiction, domain);
  const jurMeta = getJurisdictionMeta(jurisdiction);
  const availableDomains = CONTRACT_TYPES.filter((d) => jurMeta.domains.includes(d.id));
  const roles = PARTY_ROLES[domain] || PARTY_ROLES.nda_service;

  const clearReport = () => {
    setReport(null);
    setAnalyzedFilename("");
  };

  const handleJurisdictionChange = (nextJur) => {
    if (nextJur !== jurisdiction) clearReport();
    setJurisdiction(nextJur);
    if (!getJurisdictionMeta(nextJur).domains.includes(domain)) {
      setDomain("nda_service");
      setPartyRole("neutral");
    }
    setError(null);
  };

  const handleDomainChange = (nextDomain) => {
    if (nextDomain !== domain) clearReport();
    setDomain(nextDomain);
    setPartyRole("neutral");
    setError(null);
  };

  const handleLoadSample = (sample) => {
    const sampleFile = sampleToFile(sample);
    setJurisdiction(sample.jurisdiction);
    setDomain(sample.domain);
    setPartyRole(sample.partyRole);
    setFile(sampleFile);
    setError(null);
    clearReport();
    onNotify?.(`Loaded sample: ${sample.label}`);
  };

  const handleCancel = () => {
    abortRef.current?.abort();
  };

  const handleReset = () => {
    abortRef.current?.abort();
    setFile(null);
    setReport(null);
    setError(null);
    setAnalyzedFilename("");
  };

  const handleAnalyze = async (e) => {
    e?.preventDefault?.();
    if (!file || !operational || loading) return;

    const controller = new AbortController();
    abortRef.current = controller;
    setLoading(true);
    setError(null);

    try {
      const res = await analyzeContract({
        jurisdiction,
        domain,
        partyRole,
        file,
        signal: controller.signal,
      });
      setReport(res);
      setAnalyzedFilename(file.name);
      onHealthHint?.(true);
    } catch (err) {
      setError(err.message || "Contract analysis failed.");
      if ((err.message || "").includes("Cannot reach Docket backend")) {
        onHealthHint?.(false);
      }
    } finally {
      setLoading(false);
      abortRef.current = null;
    }
  };

  const handleSwitchDomain = async (nextDomain) => {
    if (!nextDomain || nextDomain === domain || loading) return;
    setDomain(nextDomain);
    setPartyRole("neutral");
    if (!file || !isComboOperational(jurisdiction, nextDomain)) {
      clearReport();
      return;
    }
    const controller = new AbortController();
    abortRef.current = controller;
    setLoading(true);
    setError(null);
    try {
      const res = await analyzeContract({
        jurisdiction,
        domain: nextDomain,
        partyRole: "neutral",
        file,
        signal: controller.signal,
      });
      setReport(res);
      setAnalyzedFilename(file.name);
      onHealthHint?.(true);
    } catch (err) {
      setError(err.message || "Contract analysis failed.");
    } finally {
      setLoading(false);
      abortRef.current = null;
    }
  };

  const handleSwitchRole = async (nextRole, opts = null) => {
    if (!nextRole || !operational || loading) return;
    if (nextRole === partyRole && !opts?.revisedText) return;
    setPartyRole(nextRole);
    const controller = new AbortController();
    abortRef.current = controller;
    setLoading(true);
    setError(null);
    try {
      // Never silently revert to the original uploaded file when accepted/applied revisions exist
      const sourceFile = opts?.revisedText
        ? new File(
            [opts.revisedText],
            (analyzedFilename || file?.name || "contract.txt").replace(/\.[^.]+$/, "") + "_revised.txt",
            { type: "text/plain" }
          )
        : file;
      if (!sourceFile) return;
      const res = await analyzeContract({
        jurisdiction,
        domain,
        partyRole: nextRole,
        file: sourceFile,
        signal: controller.signal,
      });
      setReport(res);
      setAnalyzedFilename(sourceFile.name);
      onHealthHint?.(true);
      onNotify?.(
        opts?.revisedText
          ? "Switched perspective on revised working version."
          : "Dashboard switched to requested perspective."
      );
    } catch (err) {
      setError(err.message || "Contract analysis failed.");
    } finally {
      setLoading(false);
      abortRef.current = null;
    }
  };

  if (loading) {
    return (
      <div id="panel-check" role="tabpanel" aria-labelledby="tab-check" className="dk-center-stage">
        <AnalysisLoader
          title={`Analyzing ${file?.name || "contract"}`}
          subtitle={`Reviewing against ${jurMeta.label} statutory sources and clause rules.`}
          onCancel={handleCancel}
        />
      </div>
    );
  }

  if (report) {
    return (
      <div id="panel-check" role="tabpanel" aria-labelledby="tab-check" className="dk-report-stage">
        <ReportWorkspace
          report={report}
          sourceLabel={analyzedFilename || "Uploaded Contract"}
          onNewReview={handleReset}
          onSwitchDomain={handleSwitchDomain}
          onSwitchRole={handleSwitchRole}
        />
      </div>
    );
  }

  return (
    <div id="panel-check" role="tabpanel" aria-labelledby="tab-check" className="st-review-shell">
      <div className="st-review-header">
        <div className="st-kicker">CONTRACT REVIEW WORKSPACE</div>
        <h1 className="st-page-title">Upload an agreement for local-first analysis</h1>
        <p className="st-page-sub">
          {publicDemo
            ? isEvalActive
              ? `Evaluator Mode active: upload PDF, DOCX, or TXT contracts (up to ${maxUploadMb} MB, ${maxPages} pages) or test the built-in samples on the hosted backend.`
              : "Public Demo mode: analyze any of the three approved fictional sample contracts. Custom uploads require Evaluator Access."
            : "Select jurisdiction, agreement type, and review perspective. DocketAI extracts clauses locally using MiniLM ONNX, FAISS, BM25Plus, NetworkX, and symbolic rules."}
        </p>
      </div>

      <div className="st-review-grid">
        <form className="st-review-main" onSubmit={handleAnalyze} noValidate>
          <div className="st-drop-surface">
            {uploadLocked ? (
              <div className="st-eval-lock" role="region" aria-label="Custom uploads locked">
                <div className="st-eval-lock-title">Custom Uploads Require Evaluator Access</div>
                <p className="st-eval-lock-desc">
                  Anonymous visitors can inspect the three built-in fictional sample contracts.
                  {evaluatorConfigured
                    ? " Sign in with Evaluator Access to upload custom PDF, DOCX, or TXT agreements."
                    : " Run DocketAI locally for unrestricted file uploads."}
                </p>
                {evaluatorConfigured && onOpenEvaluatorModal && (
                  <button
                    type="button"
                    className="st-eval-pill"
                    onClick={onOpenEvaluatorModal}
                  >
                    Unlock Evaluator Access
                  </button>
                )}
              </div>
            ) : (
              <>
                <FileDropzone
                  file={file}
                  disabled={loading}
                  maxSizeMb={maxUploadMb}
                  onSelectFile={(selected) => {
                    clearReport();
                    setFile(selected);
                    setError(null);
                  }}
                  onClearFile={() => {
                    clearReport();
                    setFile(null);
                    setError(null);
                  }}
                  onValidationError={(msg) => setError(msg)}
                />
                {publicDemo && isEvalActive && (
                  <div className="st-eval-notice" role="note">
                    <strong>Hosted Evaluator Processing:</strong> Uploaded contracts (PDF, DOCX, TXT · max{" "}
                    {maxUploadMb} MB, {maxPages} pages) are processed in memory on the hosted backend and
                    never stored. Do not upload confidential or client-privileged documents.
                  </div>
                )}
              </>
            )}
          </div>

          <div className="st-config-card">
            <div className="st-config-row">
              <div className="st-field">
                <label className="st-label" htmlFor="check-jurisdiction">Jurisdiction</label>
                <select
                  id="check-jurisdiction"
                  className="st-select"
                  value={jurisdiction}
                  disabled={loading}
                  onChange={(e) => handleJurisdictionChange(e.target.value)}
                >
                  {JURISDICTIONS.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.id === "uk" ? "United Kingdom (England & Wales)" : "India (Central Statutes)"}
                    </option>
                  ))}
                </select>
              </div>

              <div className="st-field">
                <label className="st-label" htmlFor="check-domain">Agreement Type</label>
                <select
                  id="check-domain"
                  className="st-select"
                  value={domain}
                  disabled={loading}
                  onChange={(e) => handleDomainChange(e.target.value)}
                >
                  {availableDomains.map((item) => (
                    <option key={item.id} value={item.id}>{item.label}</option>
                  ))}
                </select>
              </div>
            </div>

            <div className="st-field">
              <span className="st-label" id="chk-role-label">Review Perspective</span>
              <div className="st-role-seg" role="radiogroup" aria-labelledby="chk-role-label">
                {roles.map((r) => (
                  <button
                    key={r.id}
                    type="button"
                    role="radio"
                    aria-checked={partyRole === r.id}
                    className={`st-role-btn ${partyRole === r.id ? "active" : ""}`}
                    onClick={() => setPartyRole(r.id)}
                  >
                    {r.label.replace(" Review", "")}
                  </button>
                ))}
              </div>
            </div>

            <ErrorBanner
              title="Could not analyze contract"
              message={error}
              onDismiss={() => setError(null)}
            />

            <div className="st-config-footer">
              <span className="st-footer-hint">
                Deterministic symbolic rules + NetworkX conflict detection
              </span>
              <button
                type="submit"
                className="st-btn-primary"
                disabled={!file || !operational || loading}
              >
                <span>Analyze Contract</span>
                <span aria-hidden="true">→</span>
              </button>
            </div>
          </div>
        </form>

        <aside className="st-samples-rail" aria-label="Sample contracts">
          <div className="st-samples-rail-head">
            <h2>Sample Contracts</h2>
            <span className="st-mono-count">{BUNDLED_SAMPLES.length} BUILT-IN</span>
          </div>

          <div className="st-samples-stack">
            {BUNDLED_SAMPLES.map((s) => {
              const isSelected = file?.name === s.filename;
              return (
                <button
                  key={s.id}
                  type="button"
                  className={`st-sample-card ${isSelected ? "is-selected" : ""}`}
                  onClick={() => handleLoadSample(s)}
                >
                  <div className="st-sample-head">
                    <span className="st-sample-title">{s.label}</span>
                    <span className={`st-sample-badge ${
                      /conflict/i.test(s.badge)
                        ? "is-conflict"
                        : /balanced/i.test(s.badge)
                        ? "is-ok"
                        : "is-med"
                    }`}>
                      {s.badge}
                    </span>
                  </div>
                  <p className="st-sample-desc">{s.summary}</p>
                  <div className="st-sample-foot">
                    {s.jurisdiction === "uk" ? "United Kingdom" : "India"} ·{" "}
                    {s.domain === "rental_tenancy" ? "Tenancy" : "NDA / Services"}
                  </div>
                </button>
              );
            })}
          </div>
        </aside>
      </div>
    </div>
  );
}
