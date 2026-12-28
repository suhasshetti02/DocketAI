import { useEffect, useMemo, useRef, useState } from "react";

const GROUP_META = [
  { key: "conflict", label: "Cross-Clause Conflicts", dotClass: "wb-dot-conflict", collapsible: false },
  { key: "high", label: "High Risk Findings", dotClass: "wb-dot-high", collapsible: false },
  { key: "medium", label: "Medium Risk Findings", dotClass: "wb-dot-med", collapsible: false },
  { key: "missing", label: "Missing Protections", dotClass: "wb-dot-missing", collapsible: false },
  { key: "uncertain", label: "Uncertain Findings", dotClass: "wb-dot-uncertain", collapsible: false },
  { key: "low", label: "Balanced / Low Risk", dotClass: "wb-dot-low", collapsible: true },
];

export default function FindingsNavigator({
  items,
  selectedId,
  filter,
  stage,
  search,
  onSearchChange,
  hideReviewed,
  onHideReviewedChange,
  reviewStatuses,
  acceptedClauseSet,
  onSelect,
  onClearSelection,
}) {
  const [lowExpanded, setLowExpanded] = useState(false);
  const [collapsedGroups, setCollapsedGroups] = useState({});
  const itemRefs = useRef(new Map());

  // Automatically reveal and scroll the selected finding into view
  useEffect(() => {
    if (!selectedId) return;
    const selected = items.find((i) => i.key === selectedId);
    if (selected?.group === "low" && !lowExpanded) setLowExpanded(true);
    if (selected && collapsedGroups[selected.group]) {
      setCollapsedGroups((prev) => ({ ...prev, [selected.group]: false }));
    }
    const el = itemRefs.current.get(selectedId);
    if (el && typeof el.scrollIntoView === "function") {
      el.scrollIntoView({ block: "nearest", behavior: "smooth" });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedId]);

  const grouped = useMemo(() => {
    const q = search.trim().toLowerCase();
    return GROUP_META.map((g) => {
      const list = items.filter((it) => {
        if (it.group !== g.key) return false;
        if (filter !== "active" && filter !== "all" && filter !== g.key) return false;
        if (stage !== "All" && it.stage && it.stage !== stage) return false;
        if (hideReviewed && reviewStatuses[it.key] === "reviewed") return false;
        if (q) {
          const hay = `${it.clauseRef || ""} ${it.title || ""} ${it.group || ""}`.toLowerCase();
          if (!hay.includes(q)) return false;
        }
        return true;
      });
      return { ...g, items: list };
    }).filter((g) => g.items.length > 0);
  }, [items, filter, stage, hideReviewed, reviewStatuses, search]);

  const visibleCount = grouped.reduce((acc, g) => acc + g.items.length, 0);

  return (
    <aside className="wb-rail no-print" aria-label="Findings navigator">
      <div className="wb-rail-controls">
        <input
          type="search"
          className="wb-rail-search"
          aria-label="Search findings"
          placeholder="Search findings…"
          value={search}
          onChange={(e) => onSearchChange(e.target.value)}
        />
        <div className="wb-rail-meta-row">
          <label className="wb-check-inline">
            <input
              type="checkbox"
              checked={hideReviewed}
              onChange={(e) => onHideReviewedChange(e.target.checked)}
            />
            <span>Hide reviewed</span>
          </label>
          {selectedId && (
            <button type="button" className="text-btn wb-mini-link" onClick={onClearSelection}>
              Clear
            </button>
          )}
        </div>
      </div>

      <div className="wb-rail-scroll">
        {grouped.length === 0 ? (
          <div className="wb-rail-empty">
            <strong>No matching findings</strong>
            <p>Adjust search or filter controls to inspect other clauses.</p>
          </div>
        ) : (
          grouped.map((g) => {
            const isDefaultCollapsed = g.collapsible && filter === "active" && !search.trim() && !lowExpanded;
            const isCollapsed = collapsedGroups[g.key] ?? isDefaultCollapsed;
            const toggle = () => {
              if (g.collapsible && filter === "active") {
                setLowExpanded((v) => !v);
                setCollapsedGroups((prev) => ({ ...prev, [g.key]: undefined }));
              } else {
                setCollapsedGroups((prev) => ({ ...prev, [g.key]: !isCollapsed }));
              }
            };
            return (
              <div className="wb-rail-group" key={g.key}>
                <button
                  type="button"
                  className="wb-rail-group-head"
                  aria-expanded={!isCollapsed}
                  onClick={toggle}
                >
                  <span className="wb-rail-group-title">
                    <span className={`wb-dot ${g.dotClass}`} aria-hidden="true" />
                    <span>{g.label} ({g.items.length})</span>
                  </span>
                  <span aria-hidden="true">{isCollapsed ? "▸" : "▾"}</span>
                </button>

                {!isCollapsed && (
                  <div className="wb-rail-group-list">
                    {g.items.map((it) => {
                      const active = it.key === selectedId;
                      const status = reviewStatuses[it.key] || "unreviewed";
                      const redlined = Number.isInteger(it.clauseIndex) && acceptedClauseSet.has(it.clauseIndex);
                      return (
                        <button
                          key={it.key}
                          ref={(el) => {
                            if (el) itemRefs.current.set(it.key, el);
                            else itemRefs.current.delete(it.key);
                          }}
                          type="button"
                          className={`wb-rail-item ${active ? "is-selected" : ""}`}
                          aria-current={active ? "true" : undefined}
                          onClick={() => onSelect(it.key)}
                        >
                          <span className={`wb-dot wb-rail-dot ${g.dotClass}`} aria-hidden="true" />
                          <div className="wb-rail-item-body">
                            <div className="wb-rail-item-top">
                              <span className="wb-rail-ref">{it.clauseRef}</span>
                              <span className="wb-rail-badges">
                                {redlined && <span className="wb-tag-redlined">Edited</span>}
                                {status === "reviewed" && <span className="wb-tag-reviewed" title="Reviewed">✓</span>}
                                {status === "needs_negotiation" && <span className="wb-tag-neg" title="Needs negotiation">!</span>}
                              </span>
                            </div>
                            <div className="wb-rail-item-title">{it.title}</div>
                          </div>
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>
            );
          })
        )}
      </div>

      <div className="wb-rail-foot">
        <span>Showing {visibleCount} of {items.length}</span>
      </div>
    </aside>
  );
}
