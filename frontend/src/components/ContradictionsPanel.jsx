import { AlertTriangleIcon } from "./Icons";

function humanize(value) {
  return String(value || "conflict")
    .replace(/_/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

export default function ContradictionsPanel({ conflicts, onInspect, onTrace }) {
  const list = Array.isArray(conflicts) ? conflicts : [];
  if (!list.length) return null;

  return (
    <section className="conflicts-panel" aria-label="Cross-clause contradictions">
      <div className="conflicts-header">
        <AlertTriangleIcon size={17} />
        <h3>Cross-Clause Contradictions ({list.length})</h3>
        <span className="checklist-caption">Terms that cannot all be true at once</span>
      </div>

      <div className="conflicts-list">
        {list.map((c, i) => {
          const hasValues = c.valueA != null && c.valueB != null;
          return (
            <article className="conflict-card" key={c.id || i}>
              <div className="conflict-top">
                <span className="conflict-type">{humanize(c.conflictType)}</span>
                {c.severity && (
                  <span className={`severity-badge sev-${c.severity === "high" ? "high" : "medium"}`}>
                    {String(c.severity).toUpperCase()}
                  </span>
                )}
                {hasValues && (
                  <span className="conflict-values">
                    <code>{String(c.valueA)}</code> vs <code>{String(c.valueB)}</code>
                  </span>
                )}
              </div>

              <h4 className="conflict-title">{c.title || "Conflicting terms"}</h4>
              {c.description && <p className="conflict-desc">{c.description}</p>}

              <div className="conflict-sides">
                <blockquote className="conflict-side">
                  <span className="clause-excerpt-label">
                    Clause A{Number.isInteger(c.clauseAIndex) ? ` · #${c.clauseAIndex + 1}` : ""}
                  </span>
                  <p>{c.clauseAExcerpt || "Excerpt unavailable."}</p>
                </blockquote>
                <blockquote className="conflict-side">
                  <span className="clause-excerpt-label">
                    Clause B{Number.isInteger(c.clauseBIndex) ? ` · #${c.clauseBIndex + 1}` : ""}
                  </span>
                  <p>{c.clauseBExcerpt || "Excerpt unavailable."}</p>
                </blockquote>
              </div>

              {c.suggestedResolution && (
                <div className="conflict-resolution">
                  <strong>Suggested resolution:</strong> {c.suggestedResolution}
                </div>
              )}

              <div className="flag-actions no-print">
                <button type="button" className="secondary-btn sm" onClick={() => onInspect(c)}>
                  Inspect in Contract
                </button>
                <button type="button" className="secondary-btn sm" onClick={() => onTrace(c)}>
                  Trace in Graph
                </button>
              </div>
            </article>
          );
        })}
      </div>
    </section>
  );
}
