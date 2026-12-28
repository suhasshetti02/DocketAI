import { useEffect, useState } from "react";

export default function AnalysisLoader({
  title = "Analyzing contract",
  subtitle = "Extracting clauses, checking statutory references, and detecting contradictions.",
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
    <div className="dk-loader" role="status" aria-live="polite">
      <div className="dk-loader-top">
        <div className="dk-loader-info">
          <span className="spinner" aria-hidden="true" />
          <div>
            <h3>{title}</h3>
            <p>{subtitle}</p>
          </div>
        </div>
        <div className="dk-loader-actions">
          <span className="dk-elapsed">{(elapsedMs / 1000).toFixed(1)}s</span>
          {onCancel && (
            <button type="button" className="secondary-btn sm" onClick={onCancel}>
              Cancel
            </button>
          )}
        </div>
      </div>

      <div className="dk-skeleton-grid" aria-hidden="true">
        <div className="dk-skel dk-skel-kpi" />
        <div className="dk-skel dk-skel-kpi" />
        <div className="dk-skel dk-skel-kpi" />
        <div className="dk-skel dk-skel-kpi" />
      </div>
      <div className="dk-skeleton-rows" aria-hidden="true">
        <div className="dk-skel dk-skel-row" />
        <div className="dk-skel dk-skel-row short" />
        <div className="dk-skel dk-skel-row" />
      </div>
    </div>
  );
}
