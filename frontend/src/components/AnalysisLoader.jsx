import { useEffect, useState } from "react";

export default function AnalysisLoader({
  title = "Analyzing Contract",
  subtitle = "Running clause segmentation, jurisdiction-isolated statutory retrieval, and risk scoring on the backend.",
  onCancel,
}) {
  const [elapsedMs, setElapsedMs] = useState(0);

  useEffect(() => {
    const started = performance.now();
    const id = window.setInterval(() => {
      setElapsedMs(performance.now() - started);
    }, 100);
    return () => window.clearInterval(id);
  }, []);

  return (
    <div className="loader-card" role="status" aria-live="polite">
      <div className="loader-header">
        <div className="loader-title-group">
          <span className="spinner" aria-hidden="true" />
          <div>
            <h3>{title}</h3>
            <p>{subtitle}</p>
          </div>
        </div>
        <div className="loader-actions">
          <span className="elapsed-badge">{(elapsedMs / 1000).toFixed(1)}s</span>
          {onCancel && (
            <button type="button" className="secondary-btn sm" onClick={onCancel}>
              Cancel
            </button>
          )}
        </div>
      </div>
      <div className="indeterminate-track" aria-hidden="true">
        <div className="indeterminate-bar" />
      </div>
    </div>
  );
}
