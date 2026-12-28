import { extractSectionNumber, getClauseHeading } from "../utils/clauseLabel";
import { AlertTriangleIcon } from "./Icons";

function humanize(value) {
  return String(value || "conflict")
    .replace(/_/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

function clauseBadge(label, idx, description, fallbackSide, clauses) {
  const sec = extractSectionNumber(getClauseHeading(clauses, idx));
  if (sec) return `Section ${sec}`;
  const m = String(description || "").match(
    fallbackSide === "A" ? /^(Clause\s+\d+(?:\.\d+)*)/i : /\b(?:while|and|whereas)\s+(Clause\s+\d+(?:\.\d+)*)/i
  );
  if (m) return m[1];
  return Number.isInteger(idx) ? `${label} · Segment ${idx + 1}` : label;
}

export default function ContradictionsPanel({ conflicts, clauses = [], onInspect, onTrace }) {
  const list = Array.isArray(conflicts) ? conflicts : [];
  if (!list.length) return null;

  return (
    <section className="conflicts-panel" aria-label="Cross-clause contradictions">
      <div className="conflicts-header">
        <AlertTriangleIcon size={17} />
        <h3>Cross-Clause Contradictions ({list.length})</h3>
        <span className="checklist-caption">Review scope, exceptions and priority</span>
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
              {c.assessment && <strong>{humanize(c.assessment)}</strong>}
              {c.parties && <p>Parties · {c.parties.map(humanize).join(", ") || "Unclear"}</p>}
              {c.conditions?.length > 0 && <p>Conditions and exceptions · {c.conditions.join(" / ")}</p>}
              {c.description && <p className="conflict-desc">{c.description}</p>}

              <div className="conflict-sides">
                <blockquote className="conflict-side">
                  <button type="button" className="clause-num-tag" onClick={() => onInspect({ ...c, clauseAIndex: c.clauseAIndex })}>
                    {clauseBadge("Clause A", c.clauseAIndex, c.description, "A", clauses)}
                  </button>
                  <p>{c.clauseAExcerpt || "Excerpt unavailable."}</p>
                </blockquote>
                <blockquote className="conflict-side">
                  <button type="button" className="clause-num-tag" onClick={() => onInspect({ ...c, clauseAIndex: c.clauseBIndex })}>
                    {clauseBadge("Clause B", c.clauseBIndex, c.description, "B", clauses)}
                  </button>
                  <p>{c.clauseBExcerpt || "Excerpt unavailable."}</p>
                </blockquote>
              </div>

              {c.suggestedResolution && (
                <div className="conflict-resolution">
                  <strong>Suggested resolution:</strong> {c.suggestedResolution}
                </div>
              )}

              {Array.isArray(c.reasoningTrace) && c.reasoningTrace.length > 0 && (
                <details className="clause-facts">
                  <summary>Why flagged · {humanize(c.reasoningClassification || c.assessment || "reasoning trace")}</summary>
                  {c.reasoningTrace.map((step, idx) => (
                    <p key={idx}>
                      <strong>{humanize(step.step)}</strong> · {step.compared} — {step.reason}
                    </p>
                  ))}
                </details>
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
