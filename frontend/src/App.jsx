import { useCallback, useEffect, useState } from "react";
import { checkHealth, setCloudPrompts } from "./api/client";
import CheckWorkspace from "./components/CheckWorkspace";
import DraftWorkspace from "./components/DraftWorkspace";
import Header from "./components/Header";
import LandingPage from "./components/LandingPage";
import { applyTheme, getThemePref, subscribeSystemTheme } from "./utils/theme";

export default function App() {
  const [mode, setMode] = useState("landing");
  const [visitedCheck, setVisitedCheck] = useState(false);
  const [health, setHealth] = useState({ status: "checking", latencyMs: null });
  const [askCloud, setAskCloud] = useState(false);
  const [lastConsent, setLastConsent] = useState(false);
  const [visitedDraft, setVisitedDraft] = useState(false);
  const [toast, setToast] = useState(null);
  const [themePref, setThemePref] = useState(() => getThemePref());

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
      cloudAvailable: res.ok ? res.cloudAvailable : false,
    });
  }, [chooseMode]);

  useEffect(() => {
    refreshHealth();
    const recordMode = (event) => setLastConsent(event.detail === true);
    const onToast = (event) => {
      if (typeof event.detail === "string" && event.detail.trim()) notify(event.detail);
    };
    window.addEventListener("docket-processing", recordMode);
    window.addEventListener("docket-toast", onToast);
    return () => {
      window.removeEventListener("docket-processing", recordMode);
      window.removeEventListener("docket-toast", onToast);
      window.clearTimeout(window.__dkToastTimer);
      setCloudPrompts(false);
    };
  }, [refreshHealth, notify]);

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
            <CheckWorkspace onHealthHint={handleHealthHint} onNotify={notify} />
          </div>
        )}
        {visitedDraft && (
          <div hidden={mode !== "draft"}>
            <DraftWorkspace onHealthHint={handleHealthHint} onNotify={notify} />
          </div>
        )}
      </div>

      {toast && (
        <div className="dk-toast no-print" role="status" aria-live="polite">
          {toast}
        </div>
      )}
    </div>
  );
}
