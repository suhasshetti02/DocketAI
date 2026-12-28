import { useCallback, useEffect, useState } from "react";
import { checkHealth, clearEvaluatorSession, evaluatorLogin, evaluatorLogout, setCloudPrompts } from "./api/client";
import CheckWorkspace from "./components/CheckWorkspace";
import DraftWorkspace from "./components/DraftWorkspace";
import Header from "./components/Header";
import LandingPage from "./components/LandingPage";
import { applyTheme, getThemePref, subscribeSystemTheme } from "./utils/theme";

const DEFAULT_EVALUATOR = {
  authenticated: false,
  limits: { maxUploadMb: 3, maxPages: 40, maxChars: 250000, sessionTtlMinutes: 30 },
};

export default function App() {
  const [mode, setMode] = useState("landing");
  const [visitedCheck, setVisitedCheck] = useState(false);
  const [health, setHealth] = useState({ status: "checking", latencyMs: null });
  const [askCloud, setAskCloud] = useState(false);
  const [lastConsent, setLastConsent] = useState(false);
  const [visitedDraft, setVisitedDraft] = useState(false);
  const [toast, setToast] = useState(null);
  const [themePref, setThemePref] = useState(() => getThemePref());
  const [evaluator, setEvaluator] = useState(DEFAULT_EVALUATOR);
  const [evalModalOpen, setEvalModalOpen] = useState(false);
  const [evalPassword, setEvalPassword] = useState("");
  const [evalError, setEvalError] = useState(null);
  const [evalBusy, setEvalBusy] = useState(false);

  const handleThemeChange = useCallback((nextPref) => {
    const applied = applyTheme(nextPref);
    setThemePref(applied);
  }, []);

  useEffect(() => {
    applyTheme(themePref);
  }, [themePref]);

  useEffect(() => subscribeSystemTheme(), []);

  const notify = useCallback((message) => {
    setToast(message);
    window.clearTimeout(window.__dkToastTimer);
    window.__dkToastTimer = window.setTimeout(() => setToast(null), 2000);
  }, []);

  const chooseMode = useCallback((enabled) => {
    setLastConsent(false);
    setCloudPrompts(enabled);
    setAskCloud(enabled);
  }, []);

  const refreshHealth = useCallback(async () => {
    chooseMode(false);
    setHealth({ status: "checking" });
    const res = await checkHealth();
    setHealth({
      status: res.ok ? "online" : "offline",
      ready: res.ok ? res.ready : false,
      regions: res.ok ? res.regions : undefined,
      providerStatus: res.ok ? res.providerStatus : undefined,
      latencyMs: res.ok ? res.latencyMs ?? null : null,
      local: res.ok ? res.processingMode === "local" : false,
      publicDemo: res.ok ? res.publicDemo === true : false,
      evaluatorConfigured: res.ok ? res.evaluatorConfigured === true : false,
      cloudAvailable: res.ok ? res.cloudAvailable : false,
    });
  }, [chooseMode]);

  useEffect(() => {
    refreshHealth();
    const recordMode = (event) => setLastConsent(event.detail === true);
    const onToast = (event) => {
      if (typeof event.detail === "string" && event.detail.trim()) notify(event.detail);
    };
    const onEvalExpired = () => {
      setEvaluator(DEFAULT_EVALUATOR);
      notify("Evaluator session expired. Sign in again to continue.");
    };
    window.addEventListener("docket-processing", recordMode);
    window.addEventListener("docket-toast", onToast);
    window.addEventListener("docket-evaluator-expired", onEvalExpired);
    return () => {
      window.removeEventListener("docket-processing", recordMode);
      window.removeEventListener("docket-toast", onToast);
      window.removeEventListener("docket-evaluator-expired", onEvalExpired);
      window.clearTimeout(window.__dkToastTimer);
      setCloudPrompts(false);
      clearEvaluatorSession();
    };
  }, [refreshHealth, notify]);

  const handleEvaluatorLogin = useCallback(async (e) => {
    e.preventDefault();
    if (!evalPassword.trim() || evalBusy) return;
    setEvalBusy(true);
    setEvalError(null);
    try {
      const res = await evaluatorLogin(evalPassword);
      setEvaluator({ authenticated: true, limits: res.limits });
      setEvalPassword("");
      setEvalModalOpen(false);
      notify(`Evaluator access enabled (${res.limits.maxUploadMb} MB max · ${res.limits.sessionTtlMinutes} min session)`);
    } catch (err) {
      setEvalError(err?.message || "Authentication failed.");
    } finally {
      setEvalBusy(false);
    }
  }, [evalPassword, evalBusy, notify]);

  const handleEvaluatorLogout = useCallback(async () => {
    await evaluatorLogout();
    setEvaluator(DEFAULT_EVALUATOR);
    notify("Signed out of Evaluator Access.");
  }, [notify]);

  const handleHealthHint = useCallback((isReachable) => {
    setHealth((prev) => ({
      ...prev,
      status: isReachable ? "online" : "offline",
      ready: isReachable ? prev.ready : false,
      local: isReachable ? prev.local : false,
    }));
  }, []);

  const goMode = useCallback((next) => {
    if (next === "check") setVisitedCheck(true);
    if (next === "draft") setVisitedDraft(true);
    setMode(next);
    window.scrollTo({ top: 0, behavior: "auto" });
  }, []);

  return (
    <div className="app-frame">
      <Header
        mode={mode}
        onModeChange={goMode}
        health={health}
        onRecheckHealth={refreshHealth}
        askCloud={askCloud}
        lastConsent={lastConsent}
        onToggleCloud={chooseMode}
        themePref={themePref}
        onThemeChange={handleThemeChange}
        evaluator={evaluator}
        onOpenEvaluatorModal={() => {
          setEvalError(null);
          setEvalModalOpen(true);
        }}
        onLogoutEvaluator={handleEvaluatorLogout}
      />

      {mode === "landing" && (
        <div id="panel-landing" role="tabpanel" aria-label="DocketAI Overview">
          <LandingPage
            onOpenReview={() => goMode("check")}
            onOpenDraft={() => goMode("draft")}
            themePref={themePref}
          />
        </div>
      )}

      <div className="workspace-container" hidden={mode === "landing"}>
        {visitedCheck && (
          <div hidden={mode !== "check"}>
            <CheckWorkspace
              onHealthHint={handleHealthHint}
              onNotify={notify}
              publicDemo={health.publicDemo === true}
              evaluator={evaluator}
              evaluatorConfigured={health.evaluatorConfigured === true}
              onOpenEvaluatorModal={() => {
                setEvalError(null);
                setEvalModalOpen(true);
              }}
            />
          </div>
        )}
        {visitedDraft && (
          <div hidden={mode !== "draft"}>
            <DraftWorkspace
              onHealthHint={handleHealthHint}
              onNotify={notify}
              publicDemo={health.publicDemo === true}
              evaluator={evaluator}
              evaluatorConfigured={health.evaluatorConfigured === true}
              onOpenEvaluatorModal={() => {
                setEvalError(null);
                setEvalModalOpen(true);
              }}
            />
          </div>
        )}
      </div>

      {evalModalOpen && (
        <div
          className="st-eval-backdrop no-print"
          role="dialog"
          aria-modal="true"
          aria-labelledby="eval-modal-title"
          onClick={(e) => {
            if (e.target === e.currentTarget && !evalBusy) setEvalModalOpen(false);
          }}
        >
          <form className="st-eval-modal" onSubmit={handleEvaluatorLogin}>
            <div className="st-eval-modal-head">
              <h2 id="eval-modal-title">Evaluator Access</h2>
              <button
                type="button"
                className="st-eval-close"
                aria-label="Close"
                disabled={evalBusy}
                onClick={() => setEvalModalOpen(false)}
              >
                ×
              </button>
            </div>
            <p className="st-eval-modal-note">
              Enter the evaluator password to upload custom PDF, DOCX, or TXT contracts
              (max 3 MB, 40 pages). Uploaded files are processed in memory on the hosted
              backend and never stored. Do not upload confidential documents.
            </p>
            <label className="st-label" htmlFor="eval-password-input">Evaluator Password</label>
            <input
              id="eval-password-input"
              type="password"
              className="st-select st-eval-input"
              value={evalPassword}
              onChange={(e) => setEvalPassword(e.target.value)}
              placeholder="Enter evaluator password"
              autoComplete="current-password"
              autoFocus
              disabled={evalBusy}
            />
            {evalError && <div className="st-eval-error" role="alert">{evalError}</div>}
            <div className="st-eval-modal-actions">
              <button
                type="button"
                className="st-eval-cancel"
                disabled={evalBusy}
                onClick={() => setEvalModalOpen(false)}
              >
                Cancel
              </button>
              <button
                type="submit"
                className="st-btn-primary"
                disabled={!evalPassword.trim() || evalBusy}
              >
                {evalBusy ? "Verifying…" : "Unlock"}
              </button>
            </div>
          </form>
        </div>
      )}

      {toast && (
        <div className="dk-toast no-print" role="status" aria-live="polite">
          {toast}
        </div>
      )}
    </div>
  );
}
