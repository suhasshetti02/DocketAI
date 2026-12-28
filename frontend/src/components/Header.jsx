import { useEffect, useRef, useState } from "react";
import { resolveDark } from "../utils/theme";
import { RefreshIcon } from "./Icons";

function DocketLogo() {
  return (
    <svg width="26" height="26" viewBox="0 0 28 28" fill="none" aria-hidden="true">
      <rect width="28" height="28" rx="6" fill="var(--accent-primary)" />
      <text
        x="14"
        y="19.5"
        textAnchor="middle"
        fontSize="16"
        fontWeight="600"
        fill="var(--ink-on-accent)"
        fontFamily="var(--font-display)"
      >
        D
      </text>
    </svg>
  );
}

function SunIcon() {
  return (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41" />
    </svg>
  );
}

function MoonIcon() {
  return (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z" />
    </svg>
  );
}

export default function Header({
  mode,
  onModeChange,
  health,
  onRecheckHealth,
  askCloud = false,
  lastConsent = false,
  onToggleCloud = null,
  themePref = "system",
  onThemeChange = null,
  evaluator = null,
  onOpenEvaluatorModal = null,
  onLogoutEvaluator = null,
}) {
  const [privacyOpen, setPrivacyOpen] = useState(false);
  const popRef = useRef(null);

  useEffect(() => {
    if (!privacyOpen) return;
    const onDocClick = (e) => {
      if (popRef.current && !popRef.current.contains(e.target)) setPrivacyOpen(false);
    };
    const onKey = (e) => {
      if (e.key === "Escape") setPrivacyOpen(false);
    };
    document.addEventListener("mousedown", onDocClick);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDocClick);
      document.removeEventListener("keydown", onKey);
    };
  }, [privacyOpen]);

  const isOnline = health.status === "online";
  const isOffline = health.status === "offline";
  const isReady = isOnline && health.ready !== false;

  const statusText = isOnline
    ? health.publicDemo
      ? "Public Demo · Local Engine"
      : health.ready === true
      ? "Local-First · Ready"
      : health.ready === false
      ? "Limited"
      : "Local · Online"
    : isOffline
    ? "Backend Offline"
    : "Connecting…";

  const privacyLabel = !isOnline || !health.local
    ? statusText
    : lastConsent
    ? "Cloud authorized"
    : askCloud
    ? "Ask before cloud"
    : statusText;

  const detail = Object.entries(health.regions || {}).map(([region, r]) => {
    const denseLabel = r.denseLoaded
      ? "dense loaded"
      : r.denseAvailable ?? r.dense
      ? "dense ready (lazy)"
      : "dense —";
    return [region.toUpperCase(), `corpus ${r.corpus ? "✓" : "—"}`, `graph ${r.graph ? "✓" : "—"}`, `bm25 ${r.bm25 ? "✓" : "—"}`, denseLabel].join(" · ");
  });
  const statusTitle = isOffline
    ? "Backend unreachable. Click Retry to reconnect."
    : [...detail, `Provider: ${health.providerStatus || "local"}`].join("\n");

  const isDark = resolveDark(themePref);
  const toggleTheme = () => onThemeChange?.(isDark ? "light" : "dark");

  return (
    <header className="top-bar dk-header st-header">
      <div className="dk-header-inner st-header-inner">
        <button
          type="button"
          className="dk-brand dk-brand-btn"
          onClick={() => onModeChange("landing")}
          aria-label="DocketAI home"
        >
          <DocketLogo />
          <span className="st-brand-name">DocketAI</span>
        </button>

        {mode === "landing" ? (
          <nav className="st-landing-nav" aria-label="Page sections">
            <a href="#lp-demo" className="st-nav-link">Interactive Demo</a>
            <a href="#lp-capabilities" className="st-nav-link">Capabilities</a>
            <a href="#lp-graph" className="st-nav-link">Knowledge Graph</a>
            <a href="#lp-privacy" className="st-nav-link">Local-First</a>
          </nav>
        ) : (
          <nav className="dk-nav st-workspace-nav" role="tablist" aria-label="Workspace mode">
            <button
              type="button"
              role="tab"
              id="tab-check"
              aria-selected={mode === "check"}
              aria-controls="panel-check"
              className={`dk-nav-btn ${mode === "check" ? "active" : ""}`}
              onClick={() => onModeChange("check")}
            >
              Contract Review
            </button>
            <button
              type="button"
              role="tab"
              id="tab-draft"
              aria-selected={mode === "draft"}
              aria-controls="panel-draft"
              className={`dk-nav-btn ${mode === "draft" ? "active" : ""}`}
              onClick={() => onModeChange("draft")}
            >
              Guided Drafting
            </button>
          </nav>
        )}

        <div className="dk-header-right st-header-right">
          {mode !== "landing" && health.publicDemo && health.evaluatorConfigured && (
            evaluator?.authenticated ? (
              <button
                type="button"
                className="st-eval-pill is-active"
                onClick={onLogoutEvaluator}
                title="Evaluator session active — click to sign out"
              >
                Evaluator Active · Sign out
              </button>
            ) : (
              <button
                type="button"
                className="st-eval-pill"
                onClick={onOpenEvaluatorModal}
                title="Sign in with evaluator credentials for custom contract uploads"
              >
                Evaluator Access
              </button>
            )
          )}

          {mode !== "landing" && (
            <div className="dk-privacy-wrap" ref={popRef}>
              <button
                type="button"
                className={`st-status-pill ${isReady && health.local ? "is-ready" : isOffline ? "is-offline" : "is-warn"}`}
                aria-expanded={privacyOpen}
                onClick={() => setPrivacyOpen((v) => !v)}
                title={statusTitle}
              >
                <span className="st-status-dot" aria-hidden="true" />
                <span className="st-status-text">{privacyLabel}</span>
              </button>
              {privacyOpen && (
                <div className="dk-popover st-popover" role="dialog" aria-label="Processing policy">
                  <div className="dk-popover-title">Processing &amp; Readiness</div>
                  <p className="dk-popover-desc">
                    {isOffline
                      ? "Backend is unreachable (if hosted on a free cloud tier, it may be waking up from sleep — wait 30–60 s and click Retry)."
                      : health.publicDemo
                      ? "Public demo mode: restricted to approved fictional sample contracts. Analysis runs on this hosted backend using MiniLM ONNX, FAISS, BM25Plus, and NetworkX. External AI APIs are disabled."
                      : health.local
                      ? "Contracts are analyzed locally on this machine by default (MiniLM ONNX, FAISS, BM25Plus, NetworkX)."
                      : "Processing mode could not be verified from the backend."}
                  </p>
                  {detail.length > 0 && (
                    <pre className="st-popover-diag">{detail.join("\n")}</pre>
                  )}
                  {isOnline && health.local && health.cloudAvailable && onToggleCloud && (
                    <label className="dk-popover-check">
                      <input
                        type="checkbox"
                        checked={askCloud}
                        onChange={(e) => onToggleCloud(e.target.checked)}
                      />
                      <span>Ask before using Google Gemini cloud assistance</span>
                    </label>
                  )}
                </div>
              )}
            </div>
          )}

          {onThemeChange && (
            <button
              type="button"
              className="st-theme-toggle"
              onClick={toggleTheme}
              aria-label={isDark ? "Switch to light mode" : "Switch to dark mode"}
              title={isDark ? "Switch to light mode" : "Switch to dark mode"}
              aria-pressed={isDark}
            >
              {isDark ? <SunIcon /> : <MoonIcon />}
            </button>
          )}

          {mode === "landing" ? (
            <button
              type="button"
              className="st-header-cta"
              onClick={() => onModeChange("check")}
            >
              Review a contract
            </button>
          ) : (
            <button
              type="button"
              className={`dk-icon-btn st-refresh-btn ${isOffline ? "is-retry" : ""}`}
              onClick={onRecheckHealth}
              title={isOffline ? "Retry backend connection" : "Refresh backend status"}
              aria-label={isOffline ? "Retry backend connection" : "Refresh backend status"}
            >
              <RefreshIcon size={14} />
              {isOffline && <span className="dk-retry-text">Retry</span>}
            </button>
          )}
        </div>
      </div>
    </header>
  );
}
