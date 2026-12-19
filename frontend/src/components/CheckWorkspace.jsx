import { useRef, useState } from "react";
import { analyzeContract } from "../api/client";
import { isComboOperational } from "../data/jurisdictions";
import AnalysisLoader from "./AnalysisLoader";
import EmptyState from "./EmptyState";
import ErrorBanner from "./ErrorBanner";
import FileDropzone from "./FileDropzone";
import ReportWorkspace from "./ReportWorkspace";
import RoleSelector from "./RoleSelector";
import ScopeSelector from "./ScopeSelector";

export default function CheckWorkspace({ onHealthHint }) {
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

  const clearReport = () => {
    setReport(null);
    setAnalyzedFilename("");
  };

  const handleJurisdictionChange = (nextJur) => {
    if (nextJur !== jurisdiction) clearReport();
    setJurisdiction(nextJur);
    if (nextJur === "us") {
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
    e.preventDefault();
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

  return (
    <div id="panel-check" role="tabpanel" aria-labelledby="tab-check" className="workspace-split">
      {/* Left Configuration Rail */}
      <aside className="config-rail">
        <form className="panel-card" onSubmit={handleAnalyze} noValidate>
          <div className="panel-card-header">
            <h2>Contract Review Setup</h2>
            <p>Select target governing law and upload a contract for statutory screening.</p>
          </div>

          <ScopeSelector
            idPrefix="check"
            jurisdiction={jurisdiction}
            domain={domain}
            onJurisdictionChange={handleJurisdictionChange}
            onDomainChange={handleDomainChange}
            disabled={loading}
          />

          <RoleSelector
            idPrefix="check"
            domain={domain}
            value={partyRole}
            disabled={loading}
            onChange={(role) => {
              if (role !== partyRole) clearReport();
              setPartyRole(role);
            }}
          />

          <FileDropzone
            file={file}
            disabled={loading}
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

          <ErrorBanner
            title="Validation / Analysis Error"
            message={error}
            onDismiss={() => setError(null)}
          />

          <div className="action-stack">
            <button
              type="submit"
              className="primary-btn full-width"
              disabled={!file || !operational || loading}
            >
              {loading ? "Analyzing Contract…" : "Analyze Contract"}
            </button>

            {(file || report) && !loading && (
              <button
                type="button"
                className="secondary-btn full-width"
                onClick={handleReset}
              >
                Clear Workspace
              </button>
            )}
          </div>
        </form>
      </aside>

      {/* Main Results Canvas */}
      <main className="results-canvas">
        {loading ? (
          <AnalysisLoader
            title={`Analyzing ${file?.name || "Contract"}`}
            subtitle={`Evaluating against ${jurisdiction.toUpperCase()} statutory graph and clause rules via POST /api/check.`}
            onCancel={handleCancel}
          />
        ) : report ? (
          <ReportWorkspace
            report={report}
            sourceLabel={analyzedFilename || "Uploaded Contract"}
          />
        ) : (
          <EmptyState
            title="Upload a contract to begin statutory risk screening"
            description="Docket extracts text, segments individual clauses, queries a jurisdiction-isolated statutory knowledge graph and index, and surfaces clause-level exposures with cited statutory text."
            steps={[
              {
                title: "Jurisdiction Isolation",
                detail:
                  "India and United Kingdom corpora execute against separate static graphs and metadata indexes so statutes never bleed across borders.",
              },
              {
                title: "Clause & Lifecycle Tagging",
                detail:
                  "Each segmented clause is classified by topic and mapped to Signing, Performance, or Termination lifecycle stages.",
              },
              {
                title: "Grounded Findings & Gaps",
                detail:
                  "Review high/medium risk triggers, low-signal clauses, retrieved statute passages, and undetected domain checklist clauses.",
              },
            ]}
          />
        )}
      </main>
    </div>
  );
}
