import { RefreshIcon, ScaleIcon } from "./Icons";

export default function Header({ mode, onModeChange, health, onRecheckHealth }) {
  const statusClass =
    health.status === "online"
      ? "status-online"
      : health.status === "offline"
      ? "status-offline"
      : "status-checking";

  const statusText =
    health.status === "online"
      ? `API Online${typeof health.latencyMs === "number" ? ` · ${health.latencyMs}ms` : ""}`
      : health.status === "offline"
      ? "Backend Offline"
      : "Checking API…";

  return (
    <header className="top-bar">
      <div className="top-bar-inner">
        <div className="brand-block">
          <span className="brand-mark">
            <ScaleIcon size={18} />
          </span>
          <div>
            <div className="brand-name">Docket</div>
            <div className="brand-subtitle">
              Multi-Jurisdiction Contract Risk Intelligence
            </div>
          </div>
        </div>

        <nav className="mode-switch" role="tablist" aria-label="Workspace mode">
          <button
            type="button"
            role="tab"
            id="tab-check"
            aria-selected={mode === "check"}
            aria-controls="panel-check"
            className={`mode-btn ${mode === "check" ? "active" : ""}`}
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
            className={`mode-btn ${mode === "draft" ? "active" : ""}`}
            onClick={() => onModeChange("draft")}
          >
            Guided Drafting
          </button>
        </nav>

        <div className="header-status">
          <span className={`api-pill ${statusClass}`} role="status" aria-live="polite">
            <span className="api-dot" aria-hidden="true" />
            <span>{statusText}</span>
          </span>
          <button
            type="button"
            className="header-refresh-btn"
            onClick={onRecheckHealth}
            title="Re-check backend health"
            aria-label="Re-check backend health"
          >
            <RefreshIcon size={14} />
          </button>
        </div>
      </div>
    </header>
  );
}
