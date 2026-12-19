import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Background,
  Controls,
  Handle,
  MarkerType,
  MiniMap,
  Position,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
} from "@xyflow/react";
import { graphlib, layout } from "@dagrejs/dagre";
import "@xyflow/react/dist/style.css";

const STRUCTURAL_TYPES = new Set(["ClauseType", "LifecycleStage"]);

const NODE_SIZE = {
  Clause: { w: 264, h: 96 },
  Party: { w: 160, h: 40 },
  Obligation: { w: 232, h: 80 },
  ContractParameter: { w: 210, h: 36 },
  StatuteSection: { w: 256, h: 92 },
  ClauseType: { w: 170, h: 34 },
  LifecycleStage: { w: 170, h: 34 },
};
const DEFAULT_SIZE = { w: 180, h: 40 };

const EDGE_STYLES = {
  CONFLICTS_WITH: { color: "#b91c1c", width: 2.6, dash: "7 5", animated: true },
  AMENDED_BY: { color: "#b45309", width: 2, label: "AMENDED BY" },
  DISADVANTAGES: { color: "#dc2626", width: 1.8 },
  INVOKES: { color: "#1d4ed8", width: 1.8 },
  OBLIGATES: { color: "#64748b", width: 1.2 },
  HAS_PARAMETER: { color: "#64748b", width: 1.2 },
  BELONGS_TO_TYPE: { color: "#64748b", width: 1.2 },
  HAS_STAGE: { color: "#64748b", width: 1.2 },
};
const DEFAULT_EDGE_STYLE = { color: "#94a3b8", width: 1.2 };

const LEGEND = [
  { label: "Clause", color: "#4338ca" },
  { label: "Party", color: "#0f766e" },
  { label: "Obligation", color: "#2563eb" },
  { label: "Parameter", color: "#64748b" },
  { label: "Statute", color: "#92400e" },
  { label: "Conflicts with", color: "#b91c1c", line: "dashed" },
  { label: "Invokes", color: "#1d4ed8", line: "solid" },
  { label: "Amended by", color: "#b45309", line: "solid" },
  { label: "Disadvantages", color: "#dc2626", line: "solid" },
];

const MINIMAP_COLORS = {
  Clause: "#4338ca",
  Party: "#0f766e",
  Obligation: "#60a5fa",
  ContractParameter: "#94a3b8",
  StatuteSection: "#d97706",
  ClauseType: "#cbd5e1",
  LifecycleStage: "#cbd5e1",
};

const SEVERITY_RANK = { high: 0, medium: 1, uncertain: 2, low: 3 };
const SEVERITY_DOT = { high: "#b91c1c", medium: "#d97706", uncertain: "#7c3aed", low: "#64748b" };

/* ---------- custom nodes ---------- */

function Ports() {
  return (
    <>
      <Handle type="target" position={Position.Left} className="kg-handle" />
      <Handle type="source" position={Position.Right} className="kg-handle" />
    </>
  );
}

function ClauseNode({ data }) {
  const { raw, severity } = data;
  const index = clauseIndexOf(raw.id);
  return (
    <div className={`kg-node kg-clause ${data.selected ? "is-selected" : ""}`}>
      <Ports />
      <div className="kg-clause-top">
        <span className="kg-node-kicker">Clause {index != null ? index + 1 : ""}</span>
        {severity && (
          <span
            className="kg-sev-dot"
            style={{ background: SEVERITY_DOT[severity] || "#64748b" }}
            title={`${severity} severity finding`}
          />
        )}
      </div>
      <div className="kg-node-title">{raw.attrs?.heading || raw.label}</div>
      {raw.attrs?.clause_type && <div className="kg-node-sub">{raw.attrs.clause_type}</div>}
    </div>
  );
}

function PartyNode({ data }) {
  return (
    <div className={`kg-node kg-party ${data.selected ? "is-selected" : ""}`}>
      <Ports />
      {data.raw.label}
    </div>
  );
}

function ObligationNode({ data }) {
  const a = data.raw.attrs || {};
  return (
    <div className={`kg-node kg-obligation ${data.selected ? "is-selected" : ""}`}>
      <Ports />
      <div className="kg-node-kicker">{a.actor || "party"} · {a.modality || "obligation"}</div>
      <div className="kg-node-title">{a.action || data.raw.label}</div>
    </div>
  );
}

function ParameterNode({ data }) {
  const a = data.raw.attrs || {};
  const text = a.name != null && a.value != null ? `${a.name}: ${a.value}` : data.raw.label;
  return (
    <div className={`kg-node kg-param ${data.selected ? "is-selected" : ""}`}>
      <Ports />
      {text}
    </div>
  );
}

function StatuteNode({ data }) {
  const { raw, amended } = data;
  const a = raw.attrs || {};
  return (
    <div className={`kg-node kg-statute ${data.selected ? "is-selected" : ""}`}>
      <Ports />
      <div className="kg-statute-top">
        {raw.jurisdiction && <span className="kg-juris">{raw.jurisdiction.toUpperCase()}</span>}
        {amended && <span className="kg-amended">Amended</span>}
      </div>
      <div className="kg-node-title kg-serif">{raw.label}</div>
      {(a.act_short || a.section_id) && (
        <div className="kg-node-sub">{[a.act_short, a.section_id].filter(Boolean).join(" · ")}</div>
      )}
    </div>
  );
}

function StructuralNode({ data }) {
  return (
    <div className={`kg-node kg-structural ${data.selected ? "is-selected" : ""}`}>
      <Ports />
      {data.raw.label}
    </div>
  );
}

const nodeTypes = {
  Clause: ClauseNode,
  Party: PartyNode,
  Obligation: ObligationNode,
  ContractParameter: ParameterNode,
  StatuteSection: StatuteNode,
  ClauseType: StructuralNode,
  LifecycleStage: StructuralNode,
  Unknown: StructuralNode,
};

/* ---------- helpers ---------- */

function clauseIndexOf(nodeId) {
  const m = /^clause:(\d+)$/.exec(String(nodeId));
  return m ? Number(m[1]) : null;
}

function layoutGraph(nodes, edges) {
  const g = new graphlib.Graph();
  g.setGraph({ rankdir: "LR", ranksep: 130, nodesep: 46, marginx: 24, marginy: 24 });
  g.setDefaultEdgeLabel(() => ({}));
  nodes.forEach((n) => {
    const size = NODE_SIZE[n.type] || DEFAULT_SIZE;
    g.setNode(n.id, { width: size.w, height: size.h });
  });
  edges.forEach((e) => g.setEdge(e.source, e.target));
  layout(g);
  const positions = {};
  nodes.forEach((n) => {
    const p = g.node(n.id);
    const size = NODE_SIZE[n.type] || DEFAULT_SIZE;
    positions[n.id] = { x: p.x - size.w / 2, y: p.y - size.h / 2 };
  });
  return positions;
}

function neighborhood(edges, seeds, hops = 2) {
  const adj = new Map();
  edges.forEach((e) => {
    if (!adj.has(e.source)) adj.set(e.source, []);
    if (!adj.has(e.target)) adj.set(e.target, []);
    adj.get(e.source).push(e.target);
    adj.get(e.target).push(e.source);
  });
  const seen = new Set(seeds);
  let frontier = [...seeds];
  for (let depth = 0; depth < hops; depth += 1) {
    const next = [];
    frontier.forEach((id) => {
      (adj.get(id) || []).forEach((nid) => {
        if (!seen.has(nid)) {
          seen.add(nid);
          next.push(nid);
        }
      });
    });
    frontier = next;
  }
  return seen;
}

function edgeLabel(edge) {
  if (edge.type === "CONFLICTS_WITH") {
    const values =
      edge.value_a != null && edge.value_b != null ? `${edge.value_a} vs ${edge.value_b}` : "";
    return [edge.conflict_type, values].filter(Boolean).join(" · ") || "CONFLICTS WITH";
  }
  return EDGE_STYLES[edge.type]?.label || "";
}

/* ---------- inner canvas ---------- */

function GraphCanvas({
  graph,
  clauses,
  flags,
  focusedClauseIndex,
  focusedConflict,
  onJumpToClause,
}) {
  const [showStructural, setShowStructural] = useState(false);
  const [selectedId, setSelectedId] = useState(null);
  const { fitView } = useReactFlow();
  const didMount = useRef(false);

  const rawNodes = useMemo(() => (Array.isArray(graph?.nodes) ? graph.nodes : []), [graph]);
  const rawEdges = useMemo(() => (Array.isArray(graph?.edges) ? graph.edges : []), [graph]);

  const severityByClause = useMemo(() => {
    const out = {};
    (flags || []).forEach((f) => {
      const cur = out[f.clauseIndex];
      if (!cur || (SEVERITY_RANK[f.severity] ?? 9) < (SEVERITY_RANK[cur] ?? 9)) {
        if (f.severity in SEVERITY_RANK) out[f.clauseIndex] = f.severity;
      }
    });
    return out;
  }, [flags]);

  const structuralCount = rawNodes.filter((n) => STRUCTURAL_TYPES.has(n.type)).length;

  const { visibleNodes, visibleEdges } = useMemo(() => {
    const nodes = rawNodes.filter((n) => showStructural || !STRUCTURAL_TYPES.has(n.type));
    const ids = new Set(nodes.map((n) => n.id));
    const edges = rawEdges.filter((e) => ids.has(e.source) && ids.has(e.target));
    return { visibleNodes: nodes, visibleEdges: edges };
  }, [rawNodes, rawEdges, showStructural]);

  const positions = useMemo(
    () => layoutGraph(visibleNodes, visibleEdges),
    [visibleNodes, visibleEdges]
  );

  const amendedIds = useMemo(
    () => new Set(rawEdges.filter((e) => e.type === "AMENDED_BY").map((e) => e.source)),
    [rawEdges]
  );

  const focusSeeds = useMemo(() => {
    const seeds = [];
    if (focusedConflict) {
      [focusedConflict.clauseAIndex, focusedConflict.clauseBIndex].forEach((i) => {
        if (Number.isInteger(i)) seeds.push(`clause:${i}`);
      });
    } else if (Number.isInteger(focusedClauseIndex)) {
      seeds.push(`clause:${focusedClauseIndex}`);
    }
    return seeds.filter((id) => visibleNodes.some((n) => n.id === id));
  }, [focusedClauseIndex, focusedConflict, visibleNodes]);

  const highlighted = useMemo(
    () => (focusSeeds.length ? neighborhood(visibleEdges, focusSeeds, 2) : null),
    [focusSeeds, visibleEdges]
  );

  const nodes = useMemo(
    () =>
      visibleNodes.map((n) => {
        const dimmed = highlighted ? !highlighted.has(n.id) : false;
        const idx = clauseIndexOf(n.id);
        return {
          id: n.id,
          type: nodeTypes[n.type] ? n.type : "Unknown",
          position: positions[n.id] || { x: 0, y: 0 },
          data: {
            raw: n,
            selected: selectedId === n.id,
            amended: amendedIds.has(n.id),
            severity: idx != null ? severityByClause[idx] : null,
          },
          style: { opacity: dimmed ? 0.25 : 1, transition: "opacity 0.25s" },
        };
      }),
    [visibleNodes, positions, highlighted, selectedId, amendedIds, severityByClause]
  );

  const edges = useMemo(
    () =>
      visibleEdges.map((e) => {
        const style = EDGE_STYLES[e.type] || DEFAULT_EDGE_STYLE;
        const dimmed = highlighted ? !(highlighted.has(e.source) && highlighted.has(e.target)) : false;
        const label = edgeLabel(e);
        const strong = e.type === "CONFLICTS_WITH" || e.type === "AMENDED_BY";
        return {
          id: e.id,
          source: e.source,
          target: e.target,
          type: "smoothstep",
          animated: Boolean(style.animated) && !dimmed,
          label: label || undefined,
          labelStyle: {
            fill: style.color,
            fontWeight: strong ? 700 : 500,
            fontSize: 11,
            fontFamily: "var(--font-mono)",
          },
          labelBgStyle: { fill: "#ffffff", fillOpacity: 0.92 },
          labelBgPadding: [6, 3],
          labelBgBorderRadius: 4,
          style: {
            stroke: style.color,
            strokeWidth: style.width,
            strokeDasharray: style.dash,
            opacity: dimmed ? 0.2 : 1,
          },
          markerEnd: { type: MarkerType.ArrowClosed, color: style.color, width: 18, height: 18 },
        };
      }),
    [visibleEdges, highlighted]
  );

  const fitTo = useCallback(
    (ids) => {
      window.requestAnimationFrame(() => {
        fitView({
          nodes: ids && ids.length ? ids.map((id) => ({ id })) : undefined,
          padding: 0.25,
          duration: 600,
          maxZoom: 1.1,
        });
      });
    },
    [fitView]
  );

  // Fit smoothly whenever the focus or the visible node set changes.
  const highlightedKey = highlighted ? [...highlighted].sort().join("|") : "";
  useEffect(() => {
    if (!didMount.current) {
      didMount.current = true;
      return undefined;
    }
    const timer = window.setTimeout(() => fitTo(highlighted ? [...highlighted] : null), 60);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [highlightedKey, showStructural]);

  const selectedNode = rawNodes.find((n) => n.id === selectedId) || null;
  const selectedClauseIdx = selectedNode ? clauseIndexOf(selectedNode.id) : null;
  const selectedClause =
    selectedClauseIdx != null ? (clauses || []).find((c) => c.index === selectedClauseIdx) : null;

  const connected = useMemo(() => {
    if (!selectedId) return [];
    return rawEdges
      .filter((e) => e.source === selectedId || e.target === selectedId)
      .map((e) => {
        const otherId = e.source === selectedId ? e.target : e.source;
        const other = rawNodes.find((n) => n.id === otherId);
        return { type: e.type, dir: e.source === selectedId ? "→" : "←", label: other?.label || otherId };
      });
  }, [selectedId, rawEdges, rawNodes]);

  return (
    <div className="kg-panel">
      <div className="kg-toolbar no-print">
        <label className="kg-toggle">
          <input
            type="checkbox"
            checked={showStructural}
            onChange={(e) => setShowStructural(e.target.checked)}
          />
          <span>
            Show structural nodes (ClauseType / LifecycleStage)
            {structuralCount > 0 ? ` · ${structuralCount}` : ""}
          </span>
        </label>
        <span className="kg-counts">
          {visibleNodes.length} nodes · {visibleEdges.length} edges
        </span>
        <button
          type="button"
          className="secondary-btn sm"
          onClick={() => {
            setSelectedId(null);
            fitTo(highlighted ? [...highlighted] : null);
          }}
        >
          {highlighted ? "Reset Focus / Fit View" : "Fit View"}
        </button>
      </div>

      <div className="kg-legend no-print" aria-label="Graph legend">
        {LEGEND.map((item) => (
          <span className="kg-legend-item" key={item.label}>
            <span
              className={`kg-legend-swatch ${item.line ? `line-${item.line}` : ""}`}
              style={item.line ? { borderTopColor: item.color } : { background: item.color }}
            />
            {item.label}
          </span>
        ))}
      </div>

      <div className="kg-body">
        <div className="kg-canvas" style={{ height: 560, width: "100%" }}>
          <ReactFlow
            nodes={nodes}
            edges={edges}
            nodeTypes={nodeTypes}
            onNodeClick={(_, node) => setSelectedId(node.id)}
            onPaneClick={() => setSelectedId(null)}
            fitView
            fitViewOptions={{ padding: 0.2, maxZoom: 1 }}
            minZoom={0.1}
            maxZoom={1.8}
            nodesConnectable={false}
            proOptions={{ hideAttribution: true }}
          >
            <Background gap={22} color="#e2e8f0" />
            <Controls showInteractive={false} />
            <MiniMap
              pannable
              zoomable
              nodeColor={(n) => MINIMAP_COLORS[n.data?.raw?.type] || "#cbd5e1"}
            />
          </ReactFlow>
        </div>

        {selectedNode && (
          <aside className="kg-inspector no-print" aria-label="Node inspector">
            <div className="kg-inspector-head">
              <span className="kg-inspector-type">{selectedNode.type}</span>
              <button
                type="button"
                className="text-btn"
                onClick={() => setSelectedId(null)}
                aria-label="Close inspector"
              >
                Close
              </button>
            </div>
            <h4 className="kg-inspector-title">{selectedNode.label}</h4>
            {selectedNode.jurisdiction && (
              <div className="kg-inspector-row">
                <span>Jurisdiction</span>
                <strong>{selectedNode.jurisdiction.toUpperCase()}</strong>
              </div>
            )}
            {selectedClause?.text || selectedNode.attrs?.text ? (
              <p className="kg-inspector-text">{selectedClause?.text || selectedNode.attrs.text}</p>
            ) : null}
            {Object.entries(selectedNode.attrs || {})
              .filter(([k, v]) => k !== "text" && v != null && v !== "")
              .map(([k, v]) => (
                <div className="kg-inspector-row" key={k}>
                  <span>{k.replace(/_/g, " ")}</span>
                  <strong>{String(v)}</strong>
                </div>
              ))}
            {connected.length > 0 && (
              <div className="kg-inspector-links">
                <div className="kg-inspector-sub">Connections ({connected.length})</div>
                <ul>
                  {connected.slice(0, 12).map((c, i) => (
                    <li key={`${c.type}-${i}`}>
                      <code>{c.type}</code> {c.dir} {c.label}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {selectedClauseIdx != null && onJumpToClause && (
              <button
                type="button"
                className="primary-btn sm"
                onClick={() => onJumpToClause(selectedClauseIdx)}
              >
                Jump to Clause
              </button>
            )}
          </aside>
        )}
      </div>
    </div>
  );
}

export default function KnowledgeGraphPanel(props) {
  const hasNodes = Array.isArray(props.graph?.nodes) && props.graph.nodes.length > 0;
  if (!hasNodes) {
    return (
      <div className="empty-filter-box no-print">
        <div>
          <strong>No reasoning graph available</strong>
          <p>This report did not include a contract knowledge graph (older or minimal backend payload).</p>
        </div>
      </div>
    );
  }
  return (
    <ReactFlowProvider>
      <GraphCanvas {...props} />
    </ReactFlowProvider>
  );
}
