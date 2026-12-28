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
import { extractSectionNumber, formatClauseRef, stripSectionNumber } from "../utils/clauseLabel";

/* ---------- Human-readable mappings (internal IDs preserved) ---------- */

const STRUCTURAL_TYPES = new Set(["ClauseType", "LifecycleStage"]);

const CONFLICT_LABELS = {
  PAYMENT_DEADLINE_CONFLICT: "Conflicting payment deadlines",
  NOTICE_PERIOD_CONFLICT: "Conflicting notice periods",
  LIABILITY_CAP_VS_UNCAPPED_INDEMNITY: "Liability cap vs uncapped indemnity",
  GOVERNING_LAW_OR_VENUE_CONFLICT: "Conflicting governing law or venue",
  TERM_OR_RENEWAL_CONFLICT: "Conflicting term or renewal",
  CONFIDENTIALITY_OR_DEPOSIT_CONFLICT: "Conflicting confidentiality or deposit",
};

const RELATION_LABELS = {
  CONFLICTS_WITH: "Conflicts with",
  AMENDED_BY: "Amended by",
  DISADVANTAGES: "Disadvantages",
  INVOKES: "Invokes",
  SUPPORTED_BY: "Supported by",
  HAS_RISK: "Has risk",
  OBLIGATES: "Obligates",
  PERMITS: "Permits",
  PROHIBITS: "Prohibits",
  HAS_PARAMETER: "Has parameter",
  HAS_DEADLINE: "Has deadline",
  HAS_AMOUNT: "Has amount",
  CONTAINS: "Contains",
  BELONGS_TO_TYPE: "Clause type",
  HAS_STAGE: "Lifecycle stage",
  REQUIRES: "Requires",
  EXCEPTION_TO: "Exception to",
};

const TYPE_LABELS = {
  Contract: "Contract",
  Clause: "Clause",
  Party: "Party",
  Obligation: "Obligation",
  ContractParameter: "Parameter",
  Deadline: "Deadline",
  Amount: "Amount",
  RiskFinding: "Risk Finding",
  StatuteSection: "Statute",
  Exception: "Exception",
  ClauseType: "Clause Type",
  LifecycleStage: "Stage",
};

const NODE_SIZE = {
  Contract: { w: 186, h: 58 },
  Clause: { w: 236, h: 80 },
  Party: { w: 158, h: 46 },
  Obligation: { w: 244, h: 76 },
  ContractParameter: { w: 196, h: 48 },
  Deadline: { w: 174, h: 48 },
  Amount: { w: 174, h: 48 },
  RiskFinding: { w: 264, h: 78 },
  StatuteSection: { w: 240, h: 82 },
  Exception: { w: 204, h: 60 },
  ClauseType: { w: 170, h: 44 },
  LifecycleStage: { w: 164, h: 44 },
};
const DEFAULT_SIZE = { w: 184, h: 48 };

const EDGE_STYLES = {
  CONFLICTS_WITH: { color: "var(--risk-high-strong)", width: 2.4, dash: "7 5" },
  AMENDED_BY: { color: "var(--risk-med-strong)", width: 1.9 },
  DISADVANTAGES: { color: "var(--risk-high-strong)", width: 1.6 },
  HAS_RISK: { color: "var(--risk-high-strong)", width: 1.6 },
  SUPPORTED_BY: { color: "var(--risk-med-strong)", width: 1.5 },
  INVOKES: { color: "var(--accent-primary)", width: 1.6 },
  OBLIGATES: { color: "var(--kg-edge)", width: 1.2 },
  PERMITS: { color: "var(--ok-strong)", width: 1.2 },
  HAS_PARAMETER: { color: "var(--ok-strong)", width: 1.2 },
  HAS_DEADLINE: { color: "var(--ok-strong)", width: 1.2 },
  HAS_AMOUNT: { color: "var(--ok-strong)", width: 1.2 },
  CONTAINS: { color: "var(--kg-edge-muted)", width: 1.1 },
};
const DEFAULT_EDGE_STYLE = { color: "var(--kg-edge)", width: 1.15 };

const MINIMAP_COLORS = {
  Contract: "var(--ink-primary)",
  Clause: "var(--accent-primary)",
  Party: "var(--ok-strong)",
  Obligation: "var(--ink-secondary)",
  ContractParameter: "var(--ok-strong)",
  Deadline: "var(--ok-strong)",
  Amount: "var(--ok-strong)",
  RiskFinding: "var(--risk-high-strong)",
  StatuteSection: "var(--risk-med-strong)",
  ClauseType: "var(--border-strong)",
  LifecycleStage: "var(--border-strong)",
};

const SEVERITY_RANK = { high: 0, medium: 1, uncertain: 2, low: 3 };
const SEVERITY_DOT = {
  high: "var(--risk-high-strong)",
  medium: "var(--risk-med-strong)",
  uncertain: "var(--accent-primary)",
  low: "var(--ink-muted)",
};

function humanizeRelation(edge) {
  if (edge.type === "CONFLICTS_WITH") {
    const title = CONFLICT_LABELS[edge.conflict_type] || "Conflict";
    const vals = edge.value_a != null && edge.value_b != null ? ` (${edge.value_a} vs ${edge.value_b})` : "";
    return `${title}${vals}`;
  }
  return RELATION_LABELS[edge.type] || String(edge.type || "").replaceAll("_", " ").toLowerCase();
}

function humanizeObligationHeader(attrs) {
  const rawActor = String(attrs?.actor || "").trim();
  const actor =
    !rawActor || rawActor.toLowerCase() === "unknown"
      ? "Party unidentified"
      : rawActor.replaceAll("_", " ");
  const modality = String(attrs?.modality || "obligation").replaceAll("_", " ");
  return actor === "Party unidentified"
    ? `Obligation · ${actor}`
    : `${actor} · ${modality}`;
}

function clauseIndexOf(nodeId) {
  const m = /^clause:(\d+)$/.exec(String(nodeId));
  return m ? Number(m[1]) : null;
}

function formatNodeClauseLabel(raw, clauses) {
  const idx = clauseIndexOf(raw.id);
  const clauseObj = idx != null ? (clauses || []).find((c) => c.index === idx) : null;
  const heading = clauseObj?.heading || raw.attrs?.heading || raw.label || "";
  const sec = extractSectionNumber(heading);
  const title = stripSectionNumber(heading);
  return {
    kicker: sec ? `Section ${sec}` : idx != null ? `Segment ${idx + 1}` : "Clause",
    title: title || heading || raw.label,
  };
}

function nodeIcon(type) {
  switch (type) {
    case "Clause":
      return (
        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
          <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" /><polyline points="14 2 14 8 20 8" />
        </svg>
      );
    case "Party":
      return (
        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
          <circle cx="12" cy="8" r="4" /><path d="M5 20a7 7 0 0 1 14 0" />
        </svg>
      );
    case "StatuteSection":
      return (
        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
          <path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20" /><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z" />
        </svg>
      );
    case "RiskFinding":
      return (
        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
          <path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z" /><line x1="12" y1="9" x2="12" y2="13" /><line x1="12" y1="17" x2="12.01" y2="17" />
        </svg>
      );
    case "Amount":
    case "Deadline":
    case "ContractParameter":
      return (
        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
          <circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" />
        </svg>
      );
    default:
      return (
        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
          <circle cx="12" cy="12" r="4" />
        </svg>
      );
  }
}

/* ---------- Custom accessible nodes ---------- */

function Ports() {
  return (
    <>
      <Handle type="target" position={Position.Left} className="kg-handle" />
      <Handle type="source" position={Position.Right} className="kg-handle" />
    </>
  );
}

function ContractNode({ data }) {
  return (
    <div className={`kg-node kg-contract ${data.selected ? "is-selected" : ""}`}>
      <Ports />
      <div className="kg-node-kicker">Document</div>
      <div className="kg-node-title">{data.raw.label || "Current contract"}</div>
    </div>
  );
}

function ClauseNode({ data }) {
  const { raw, severity, hasConflict, display } = data;
  return (
    <div className={`kg-node kg-clause ${hasConflict ? "has-conflict" : ""} ${data.selected ? "is-selected" : ""}`}>
      <Ports />
      <div className="kg-node-top">
        <span className="kg-node-kicker kg-icon-row">{nodeIcon("Clause")} {display.kicker}</span>
        <span className="kg-pill-group">
          {severity && (
            <span
              className="kg-sev-pill"
              style={{ color: SEVERITY_DOT[severity], borderColor: SEVERITY_DOT[severity] }}
              title={`Individual clause severity: ${severity}`}
            >
              {severity === "high" ? "High" : severity === "medium" ? "Med" : severity === "uncertain" ? "?" : "Low"}
            </span>
          )}
          {hasConflict && (
            <span className="kg-conflict-mini" title="Involved in a cross-clause contradiction">
              Conflict
            </span>
          )}
        </span>
      </div>
      <div className="kg-node-title">{display.title}</div>
      {raw.attrs?.clause_type && <div className="kg-node-sub">{raw.attrs.clause_type}</div>}
    </div>
  );
}

function PartyNode({ data }) {
  return (
    <div className={`kg-node kg-party ${data.selected ? "is-selected" : ""}`}>
      <Ports />
      <span className="kg-icon-row">{nodeIcon("Party")} <span>{data.raw.label}</span></span>
    </div>
  );
}

function ObligationNode({ data }) {
  const a = data.raw.attrs || {};
  return (
    <div className={`kg-node kg-obligation ${data.selected ? "is-selected" : ""}`}>
      <Ports />
      <div className="kg-node-kicker">{humanizeObligationHeader(a)}</div>
      <div className="kg-node-title">{(a.action || data.raw.label || "").replaceAll("_", " ")}</div>
    </div>
  );
}

function ParamNode({ data }) {
  const a = data.raw.attrs || {};
  const label = a.name != null && a.value != null
    ? `${String(a.name).replaceAll("_", " ")}: ${a.value}`
    : data.raw.label;
  return (
    <div className={`kg-node kg-param ${data.selected ? "is-selected" : ""}`}>
      <Ports />
      <span className="kg-icon-row">{nodeIcon(data.raw.type)} <span>{label}</span></span>
    </div>
  );
}

function RiskNode({ data }) {
  return (
    <div className={`kg-node kg-risk ${data.selected ? "is-selected" : ""}`}>
      <Ports />
      <div className="kg-node-kicker kg-icon-row">{nodeIcon("RiskFinding")} Risk Finding</div>
      <div className="kg-node-title">{data.raw.label}</div>
    </div>
  );
}

function StatuteNode({ data }) {
  const { raw, amended } = data;
  const a = raw.attrs || {};
  return (
    <div className={`kg-node kg-statute ${data.selected ? "is-selected" : ""}`}>
      <Ports />
      <div className="kg-node-top">
        <span className="kg-node-kicker kg-icon-row">
          {nodeIcon("StatuteSection")} {raw.jurisdiction ? raw.jurisdiction.toUpperCase() : "Statute"}
        </span>
        {amended && <span className="kg-amended">Amended</span>}
      </div>
      <div className="kg-node-title kg-serif">{raw.label}</div>
      {(a.act_short || a.section_id) && (
        <div className="kg-node-sub">{[a.act_short, a.section_id].filter(Boolean).join(" · ")}</div>
      )}
    </div>
  );
}

function GenericNode({ data }) {
  return (
    <div className={`kg-node kg-structural ${data.selected ? "is-selected" : ""}`}>
      <Ports />
      <span className="kg-node-kicker">{TYPE_LABELS[data.raw.type] || data.raw.type}</span>
      <span className="kg-node-title">{data.raw.label}</span>
    </div>
  );
}

const nodeTypes = {
  Contract: ContractNode,
  Clause: ClauseNode,
  Party: PartyNode,
  Obligation: ObligationNode,
  ContractParameter: ParamNode,
  Deadline: ParamNode,
  Amount: ParamNode,
  RiskFinding: RiskNode,
  StatuteSection: StatuteNode,
  Exception: GenericNode,
  ClauseType: GenericNode,
  LifecycleStage: GenericNode,
  Unknown: GenericNode,
};

/* ---------- Layout & graph helpers ---------- */

function layoutGraph(nodes, edges, rankdir = "LR") {
  const g = new graphlib.Graph();
  g.setGraph({ rankdir, ranksep: rankdir === "LR" ? 96 : 64, nodesep: 30, marginx: 24, marginy: 24 });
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

function neighborhood(edges, seedIds, hops = 1) {
  const seen = new Set(seedIds);
  let frontier = [...seedIds];
  for (let d = 0; d < hops; d += 1) {
    const next = [];
    edges.forEach((e) => {
      if (frontier.includes(e.source) && !seen.has(e.target)) {
        seen.add(e.target);
        next.push(e.target);
      }
      if (frontier.includes(e.target) && !seen.has(e.source)) {
        seen.add(e.source);
        next.push(e.source);
      }
    });
    frontier = next;
  }
  return seen;
}

/* ---------- Inner interactive canvas ---------- */

function paramCanonicalKey(node) {
  const a = node?.attrs || {};
  const text = (a.name != null && a.value != null ? `${a.name} ${a.value}` : node?.label || "")
    .toLowerCase()
    .replaceAll("_", " ");
  const num = text.match(/(\d+(?:,\d+)*(?:\.\d+)?)\s*(days?|months?|years?|weeks?)?/);
  if (!num) return text.trim();
  const unit = num[2]
    ? num[2].replace(/s$/, "")
    : /\bdays?\b/.test(text)
    ? "day"
    : /\bmonths?\b/.test(text)
    ? "month"
    : /\byears?\b/.test(text)
    ? "year"
    : /\bweeks?\b/.test(text)
    ? "week"
    : "";
  return `${num[1].replace(/,/g, "")}_${unit}`;
}

function GraphCanvas({
  graph,
  clauses = [],
  flags = [],
  conflicts = [],
  focusedClauseIndex,
  focusedConflict,
  onJumpToClause,
  onOpenRedline,
}) {
  const [mode, setMode] = useState("overview"); // "overview" | "clause" | "conflict" | "full"
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("");
  const [showStructural, setShowStructural] = useState(false);
  const [selectedId, setSelectedId] = useState(null);
  const [hoveredEdgeId, setHoveredEdgeId] = useState(null);
  const [explorerClauseId, setExplorerClauseId] = useState("");
  const [branches, setBranches] = useState({
    Party: true,
    Obligation: true,
    Param: true,
    RiskFinding: true,
    StatuteSection: true,
  });
  const [fullscreen, setFullscreen] = useState(false);
  const { fitView } = useReactFlow();
  const canvasRef = useRef(null);
  const didMount = useRef(false);

  const rawNodes = useMemo(() => (Array.isArray(graph?.nodes) ? graph.nodes : []), [graph]);
  const rawEdges = useMemo(() => (Array.isArray(graph?.edges) ? graph.edges : []), [graph]);
  const nodeById = useMemo(() => new Map(rawNodes.map((n) => [n.id, n])), [rawNodes]);

  const conflictClauseIds = useMemo(() => {
    const ids = new Set();
    rawEdges.forEach((e) => {
      if (e.type === "CONFLICTS_WITH") {
        ids.add(e.source);
        ids.add(e.target);
      }
    });
    (conflicts || []).forEach((c) => {
      if (Number.isInteger(c.clauseAIndex)) ids.add(`clause:${c.clauseAIndex}`);
      if (Number.isInteger(c.clauseBIndex)) ids.add(`clause:${c.clauseBIndex}`);
    });
    return ids;
  }, [rawEdges, conflicts]);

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

  const clauseNodes = useMemo(
    () =>
      rawNodes
        .filter((n) => n.type === "Clause")
        .sort((a, b) => (clauseIndexOf(a.id) ?? 0) - (clauseIndexOf(b.id) ?? 0)),
    [rawNodes]
  );

  // Sync external focus requests (from Findings / Contradictions "Trace in Graph")
  useEffect(() => {
    if (focusedConflict) {
      setMode("conflict");
      setSelectedId(`clause:${focusedConflict.clauseAIndex}`);
    } else if (Number.isInteger(focusedClauseIndex)) {
      const id = `clause:${focusedClauseIndex}`;
      setMode("clause");
      setExplorerClauseId(id);
      setSelectedId(id);
    }
  }, [focusedConflict, focusedClauseIndex]);

  useEffect(() => {
    if (!explorerClauseId && clauseNodes.length) {
      const high = clauseNodes.find((n) => severityByClause[clauseIndexOf(n.id)] === "high");
      setExplorerClauseId((high || clauseNodes[0]).id);
    }
  }, [clauseNodes, explorerClauseId, severityByClause]);

  const branchAllowed = useCallback(
    (node) => {
      if (!node) return false;
      if (node.type === "Party") return branches.Party;
      if (node.type === "Obligation") return branches.Obligation;
      if (["ContractParameter", "Deadline", "Amount"].includes(node.type)) return branches.Param;
      if (node.type === "RiskFinding") return branches.RiskFinding;
      if (node.type === "StatuteSection") return branches.StatuteSection;
      return true;
    },
    [branches]
  );

  const { visibleNodes, visibleEdges, hiddenCount } = useMemo(() => {
    const q = query.trim().toLowerCase();
    const allowStruct = (id) => showStructural || !STRUCTURAL_TYPES.has(nodeById.get(id)?.type);

    // Search overrides mode cleanly
    if (q || category) {
      const matches = rawNodes.filter((n) => {
        if (!allowStruct(n.id)) return false;
        if (category && n.type !== category) return false;
        if (!q) return true;
        const disp = n.type === "Clause" ? formatNodeClauseLabel(n, clauses) : null;
        const hay = [n.label, n.type, disp?.kicker, disp?.title, n.attrs?.clause_type, n.attrs?.act_short]
          .filter(Boolean)
          .join(" ")
          .toLowerCase();
        return hay.includes(q);
      });
      const baseIds = new Set(matches.slice(0, 20).map((n) => n.id));
      const nbrs = neighborhood(rawEdges.filter((e) => allowStruct(e.source) && allowStruct(e.target)), [...baseIds], 1);
      const vn = rawNodes.filter((n) => nbrs.has(n.id));
      const ve = rawEdges.filter((e) => nbrs.has(e.source) && nbrs.has(e.target)).slice(0, 90);
      return { visibleNodes: vn, visibleEdges: ve, hiddenCount: Math.max(0, rawNodes.length - vn.length) };
    }

    if (mode === "conflict") {
      const conflictEdges = rawEdges.filter((e) => e.type === "CONFLICTS_WITH");
      const conflictIds = new Set(conflictEdges.flatMap((e) => [e.source, e.target]));
      if (!conflictIds.size) {
        return { visibleNodes: [], visibleEdges: [], hiddenCount: rawNodes.length };
      }
      const keepIds = new Set(conflictIds);
      // Visually consolidate equivalent duplicate deadline/parameter nodes per clause
      // (e.g. "payment days: 30" and "within 30 days") without mutating raw graph data.
      const seenPerClause = new Map();
      rawEdges.forEach((e) => {
        if (!conflictIds.has(e.source)) return;
        const t = nodeById.get(e.target);
        if (!t || !["ContractParameter", "Deadline", "Amount", "RiskFinding"].includes(t.type)) return;
        if (t.type === "RiskFinding") {
          keepIds.add(t.id);
          return;
        }
        const key = `${e.source}::${paramCanonicalKey(t)}`;
        const prev = seenPerClause.get(key);
        if (!prev) {
          seenPerClause.set(key, t);
          keepIds.add(t.id);
        } else if (prev.type !== "ContractParameter" && t.type === "ContractParameter") {
          keepIds.delete(prev.id);
          seenPerClause.set(key, t);
          keepIds.add(t.id);
        }
      });
      const vn = rawNodes.filter((n) => keepIds.has(n.id));
      const ve = rawEdges.filter((e) => keepIds.has(e.source) && keepIds.has(e.target));
      return { visibleNodes: vn, visibleEdges: ve, hiddenCount: Math.max(0, rawNodes.length - vn.length) };
    }

    if (mode === "clause") {
      const seed = explorerClauseId && nodeById.has(explorerClauseId) ? explorerClauseId : clauseNodes[0]?.id;
      if (!seed) return { visibleNodes: [], visibleEdges: [], hiddenCount: 0 };
      const keep = new Set([seed]);
      rawEdges.forEach((e) => {
        if (e.source === seed || e.target === seed) {
          const otherId = e.source === seed ? e.target : e.source;
          const other = nodeById.get(otherId);
          if (other && allowStruct(otherId) && branchAllowed(other)) keep.add(otherId);
        }
      });
      const vn = rawNodes.filter((n) => keep.has(n.id));
      const ve = rawEdges.filter((e) => keep.has(e.source) && keep.has(e.target));
      return { visibleNodes: vn, visibleEdges: ve, hiddenCount: Math.max(0, rawNodes.length - vn.length) };
    }

    if (mode === "overview") {
      const keep = new Set();
      rawNodes.filter((n) => n.type === "Contract").forEach((n) => keep.add(n.id));
      const conflictIds = rawEdges.filter((e) => e.type === "CONFLICTS_WITH").flatMap((e) => [e.source, e.target]);
      const elevatedIds = clauseNodes
        .filter((n) => ["high", "medium"].includes(severityByClause[clauseIndexOf(n.id)]))
        .map((n) => n.id);
      const priorityClauses = [...new Set([...conflictIds, ...elevatedIds])];
      // Balanced contract fallback: show up to 8 representative clauses
      const chosenClauses = priorityClauses.length
        ? priorityClauses.slice(0, 10)
        : clauseNodes.slice(0, 8).map((n) => n.id);
      chosenClauses.forEach((id) => keep.add(id));
      // Add direct RiskFinding & StatuteSection nodes linked to chosen clauses (cap ~16 total)
      rawEdges.forEach((e) => {
        if (keep.size >= 16) return;
        if (chosenClauses.includes(e.source)) {
          const target = nodeById.get(e.target);
          if (target && ["RiskFinding", "StatuteSection"].includes(target.type)) {
            keep.add(target.id);
          }
        }
      });
      const vn = rawNodes.filter((n) => keep.has(n.id));
      const ve = rawEdges.filter((e) => keep.has(e.source) && keep.has(e.target));
      return { visibleNodes: vn, visibleEdges: ve, hiddenCount: Math.max(0, rawNodes.length - vn.length) };
    }

    // Full Graph (advanced view)
    const eligibleEdges = rawEdges.filter((e) => allowStruct(e.source) && allowStruct(e.target));
    const vn = rawNodes.filter((n) => allowStruct(n.id)).slice(0, 64);
    const keepIds = new Set(vn.map((n) => n.id));
    const ve = eligibleEdges.filter((e) => keepIds.has(e.source) && keepIds.has(e.target)).slice(0, 120);
    return { visibleNodes: vn, visibleEdges: ve, hiddenCount: Math.max(0, rawNodes.length - vn.length) };
  }, [mode, query, category, showStructural, rawNodes, rawEdges, nodeById, clauses, clauseNodes, explorerClauseId, branchAllowed, severityByClause]);

  const positions = useMemo(
    () => layoutGraph(visibleNodes, visibleEdges, mode === "conflict" ? "LR" : "LR"),
    [visibleNodes, visibleEdges, mode]
  );

  const amendedIds = useMemo(
    () => new Set(rawEdges.filter((e) => e.type === "AMENDED_BY").map((e) => e.source)),
    [rawEdges]
  );

  const highlighted = useMemo(
    () => (selectedId && visibleNodes.some((n) => n.id === selectedId) ? neighborhood(visibleEdges, [selectedId], 1) : null),
    [selectedId, visibleEdges, visibleNodes]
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
            hasConflict: n.type === "Clause" && conflictClauseIds.has(n.id),
            display: n.type === "Clause" ? formatNodeClauseLabel(n, clauses) : null,
          },
          style: { opacity: dimmed ? 0.28 : 1, transition: "opacity 0.18s ease" },
        };
      }),
    [visibleNodes, positions, highlighted, selectedId, amendedIds, severityByClause, conflictClauseIds, clauses]
  );

  const edges = useMemo(
    () =>
      visibleEdges.map((e) => {
        const style = EDGE_STYLES[e.type] || DEFAULT_EDGE_STYLE;
        const isConflict = e.type === "CONFLICTS_WITH";
        const isSelectedEdge = selectedId && (e.source === selectedId || e.target === selectedId);
        const isHovered = hoveredEdgeId === e.id;
        const dimmed = highlighted ? !(highlighted.has(e.source) && highlighted.has(e.target)) : false;
        // Hide nonessential edge labels by default; reveal cleanly on hover or selection
        // (Conflict Explorer displays full conflict titles & values in the comparison cards below.)
        const showLabel = isHovered || isSelectedEdge;
        return {
          id: e.id,
          source: e.source,
          target: e.target,
          type: "smoothstep",
          animated: isConflict && mode === "conflict",
          label: showLabel ? humanizeRelation(e) : undefined,
          labelStyle: {
            fill: style.color,
            fontWeight: isConflict ? 600 : 500,
            fontSize: 11,
            fontFamily: "var(--font-sans)",
          },
          labelBgStyle: { fill: "var(--bg-surface)", fillOpacity: 0.96 },
          labelBgPadding: [6, 3],
          labelBgBorderRadius: 4,
          style: {
            stroke: style.color,
            strokeWidth: isHovered || isSelectedEdge ? (style.width || 1.2) + 1.1 : style.width,
            strokeDasharray: style.dash,
            opacity: dimmed ? 0.16 : 1,
          },
          markerEnd: { type: MarkerType.ArrowClosed, color: style.color, width: 14, height: 14 },
        };
      }),
    [visibleEdges, highlighted, selectedId, hoveredEdgeId, mode]
  );

  const fitTo = useCallback(
    (ids) => {
      window.requestAnimationFrame(() => {
        fitView({
          nodes: ids && ids.length ? ids.map((id) => ({ id })) : undefined,
          padding: mode === "clause" ? 0.22 : 0.18,
          duration: 160,
          minZoom: mode === "full" ? 0.35 : 0.48,
          maxZoom: 1.05,
        });
      });
    },
    [fitView, mode]
  );

  // Recalculate viewport whenever canvas resizes (e.g., inspector opens/closes or window resizes)
  useEffect(() => {
    const el = canvasRef.current;
    if (!el || typeof ResizeObserver === "undefined") return undefined;
    let raf = 0;
    const ro = new ResizeObserver(() => {
      window.cancelAnimationFrame(raf);
      raf = window.requestAnimationFrame(() => fitTo(null));
    });
    ro.observe(el);
    return () => {
      window.cancelAnimationFrame(raf);
      ro.disconnect();
    };
  }, [fitTo]);

  useEffect(() => {
    if (!didMount.current) {
      didMount.current = true;
      return undefined;
    }
    const t = window.setTimeout(() => fitTo(null), 60);
    return () => window.clearTimeout(t);
  }, [mode, explorerClauseId, showStructural, query, category, branches, selectedId, fitTo]);

  const selectedNode = rawNodes.find((n) => n.id === selectedId) || null;
  const selectedClauseIdx = selectedNode ? clauseIndexOf(selectedNode.id) ?? selectedNode.attrs?.clause_index : null;
  const selectedClause = Number.isInteger(selectedClauseIdx)
    ? (clauses || []).find((c) => c.index === selectedClauseIdx)
    : null;
  const selectedFlag = Number.isInteger(selectedClauseIdx)
    ? (flags || []).find((f) => f.clauseIndex === selectedClauseIdx && ["high", "medium"].includes(f.baseSeverity ?? f.severity))
    : null;

  const connected = useMemo(() => {
    if (!selectedId) return [];
    return rawEdges
      .filter((e) => e.source === selectedId || e.target === selectedId)
      .map((e) => {
        const otherId = e.source === selectedId ? e.target : e.source;
        const other = nodeById.get(otherId);
        const disp = other?.type === "Clause" ? formatNodeClauseLabel(other, clauses) : null;
        return {
          ...e,
          otherId,
          dir: e.source === selectedId ? "→" : "←",
          relLabel: humanizeRelation(e),
          targetLabel: disp ? `${disp.kicker} · ${disp.title}` : other?.label || otherId,
          otherType: TYPE_LABELS[other?.type] || other?.type || "",
        };
      });
  }, [selectedId, rawEdges, nodeById, clauses]);

  const categories = useMemo(() => [...new Set(rawNodes.map((n) => n.type))].sort(), [rawNodes]);

  return (
    <div className={`kg-panel kg-v2 ${fullscreen ? "kg-fullscreen" : ""}`}>
      {/* Mode bar & search */}
      <div className="kg-toolbar no-print">
        <div className="kg-mode-seg" role="tablist" aria-label="Knowledge graph mode">
          {[
            { id: "overview", label: "Overview" },
            { id: "clause", label: "Clause Explorer" },
            { id: "conflict", label: `Conflicts${conflicts.length ? ` (${conflicts.length})` : ""}` },
            { id: "full", label: "Full Graph" },
          ].map((m) => (
            <button
              key={m.id}
              type="button"
              role="tab"
              aria-selected={mode === m.id}
              className={`kg-mode-btn ${mode === m.id ? "active" : ""}`}
              onClick={() => { setQuery(""); setCategory(""); setSelectedId(null); setMode(m.id); }}
            >
              {m.label}
            </button>
          ))}
        </div>

        <input
          type="search"
          aria-label="Search graph"
          placeholder="Search graph…"
          value={query}
          onChange={(e) => { setSelectedId(null); setQuery(e.target.value); }}
        />

        {mode === "clause" && clauseNodes.length > 0 && (
          <select
            aria-label="Select clause to explore"
            value={explorerClauseId}
            onChange={(e) => { setExplorerClauseId(e.target.value); setSelectedId(e.target.value); }}
          >
            {clauseNodes.map((n) => {
              const d = formatNodeClauseLabel(n, clauses);
              return <option key={n.id} value={n.id}>{d.kicker} · {d.title}</option>;
            })}
          </select>
        )}

        {mode === "full" && (
          <>
            <select aria-label="Node category" value={category} onChange={(e) => { setSelectedId(null); setCategory(e.target.value); }}>
              <option value="">All types</option>
              {categories.map((t) => <option key={t} value={t}>{TYPE_LABELS[t] || t}</option>)}
            </select>
            <label className="kg-toggle">
              <input type="checkbox" checked={showStructural} onChange={(e) => setShowStructural(e.target.checked)} />
              <span>Structure</span>
            </label>
          </>
        )}

        <div className="kg-toolbar-right">
          <span className="kg-counts">
            {visibleNodes.length}/{rawNodes.length} nodes
          </span>
          <button type="button" className="secondary-btn sm" onClick={() => { setSelectedId(null); fitTo(null); }}>
            {selectedId ? "Reset Focus" : "Fit"}
          </button>
          <button type="button" className="secondary-btn sm" onClick={() => setFullscreen((v) => !v)} aria-pressed={fullscreen}>
            {fullscreen ? "Exit" : "Fullscreen"}
          </button>
        </div>
      </div>

      {/* Clause Explorer Branch Toggles */}
      {mode === "clause" && (
        <div className="kg-branch-bar no-print" aria-label="Toggle relationship branches">
          <span className="kg-branch-label">Show branches:</span>
          {[
            ["Party", "Parties"],
            ["Obligation", "Obligations"],
            ["Param", "Amounts & deadlines"],
            ["RiskFinding", "Risks"],
            ["StatuteSection", "Statutes"],
          ].map(([key, label]) => (
            <label className="kg-branch-chip" key={key}>
              <input
                type="checkbox"
                checked={branches[key]}
                onChange={(e) => setBranches((b) => ({ ...b, [key]: e.target.checked }))}
              />
              <span>{label}</span>
            </label>
          ))}
        </div>
      )}

      {/* Subtle Category Legend */}
      <div className="kg-legend no-print" aria-label="Graph legend">
        <span className="kg-legend-item"><span className="kg-dot" style={{ background: "var(--accent-primary)" }} />Clause</span>
        <span className="kg-legend-item"><span className="kg-dot" style={{ background: "var(--ok-strong)" }} />Party</span>
        <span className="kg-legend-item"><span className="kg-dot" style={{ background: "var(--ink-secondary)" }} />Obligation</span>
        <span className="kg-legend-item"><span className="kg-dot" style={{ background: "var(--border-strong)" }} />Value / Deadline</span>
        <span className="kg-legend-item"><span className="kg-dot" style={{ background: "var(--risk-med-strong)" }} />Statute</span>
        <span className="kg-legend-item"><span className="kg-dot" style={{ background: "var(--risk-high-strong)" }} />Risk</span>
        <span className="kg-legend-item"><span className="kg-dash-swatch" />Conflict</span>
        {mode === "overview" && hiddenCount > 0 && (
          <button type="button" className="kg-expand-link" onClick={() => setMode("full")}>
            +{hiddenCount} more nodes in Full Graph →
          </button>
        )}
      </div>

      {/* Empty state for Conflict mode on balanced contracts */}
      {mode === "conflict" && visibleNodes.length === 0 ? (
        <div className="kg-empty-state" role="status">
          <strong>No cross-clause conflicts detected</strong>
          <p>This agreement does not contain conflicting obligations or deadlines in the current analysis.</p>
          <button type="button" className="secondary-btn sm" onClick={() => setMode("overview")}>
            Return to Overview
          </button>
        </div>
      ) : (
        <div className="kg-body">
          <div
            ref={canvasRef}
            className="kg-canvas kg-ivory-canvas"
            style={{ height: fullscreen ? "calc(100vh - 175px)" : 540 }}
            onKeyDownCapture={(e) => {
              const id = e.target.closest(".react-flow__node")?.dataset.id;
              if (id && e.key === "Enter") setSelectedId(id);
              if (e.key === "Escape") {
                if (selectedId) setSelectedId(null);
                else if (fullscreen) setFullscreen(false);
              }
            }}
          >
            <ReactFlow
              nodes={nodes}
              edges={edges}
              nodeTypes={nodeTypes}
              onNodeClick={(_, node) => setSelectedId(node.id)}
              onNodeDoubleClick={(_, node) => {
                if (node.type === "Clause") {
                  setExplorerClauseId(node.id);
                  setMode("clause");
                  setSelectedId(node.id);
                }
              }}
              onEdgeMouseEnter={(_, edge) => setHoveredEdgeId(edge.id)}
              onEdgeMouseLeave={() => setHoveredEdgeId(null)}
              onPaneClick={() => setSelectedId(null)}
              fitView
              fitViewOptions={{ padding: 0.16, minZoom: mode === "full" ? 0.35 : 0.55, maxZoom: 1.05 }}
              minZoom={0.25}
              maxZoom={1.6}
              nodesConnectable={false}
              proOptions={{ hideAttribution: true }}
            >
              <Background gap={22} size={1.1} color="var(--kg-dot)" />
              <Controls showInteractive={false} />
              {mode !== "clause" && !selectedNode && (
                <MiniMap pannable zoomable nodeColor={(n) => MINIMAP_COLORS[n.data?.raw?.type] || "var(--border-strong)"} />
              )}
            </ReactFlow>
          </div>

          {selectedNode && (
            <aside className="kg-inspector no-print" aria-label="Node inspector">
              <div className="kg-inspector-head">
                <span className="kg-inspector-type">{TYPE_LABELS[selectedNode.type] || selectedNode.type}</span>
                <button type="button" className="text-btn" onClick={() => setSelectedId(null)} aria-label="Close inspector">
                  Close
                </button>
              </div>
              <h4 className="kg-inspector-title">
                {selectedNode.type === "Clause"
                  ? formatClauseRef({ heading: selectedClause?.heading || selectedNode.attrs?.heading || selectedNode.label, clauseIndex: selectedClauseIdx })
                  : selectedNode.label}
              </h4>

              {selectedClause?.text && (
                <p className="kg-inspector-text">{selectedClause.text}</p>
              )}

              {selectedFlag && (
                <div className="kg-inspector-risk">
                  <strong>{selectedFlag.title}</strong>
                  <p>{selectedFlag.explanation}</p>
                  {selectedFlag.citationLabel && (
                    <div className="kg-inspector-ev">
                      {selectedFlag.citationLabel} · {String(selectedFlag.evidenceStatus || "contextual").replaceAll("_", " ")}
                    </div>
                  )}
                </div>
              )}

              {connected.length > 0 && (
                <div className="kg-inspector-links">
                  <div className="kg-inspector-sub">Connected ({connected.length})</div>
                  <ul>
                    {connected.slice(0, 14).map((c, i) => (
                      <li key={`${c.id}-${i}`}>
                        <button type="button" className="kg-conn-btn" onClick={() => setSelectedId(c.otherId)}>
                          <span className="kg-conn-rel">{c.relLabel} {c.dir}</span>
                          <span className="kg-conn-target">{c.targetLabel}</span>
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              <div className="kg-inspector-actions">
                {Number.isInteger(selectedClauseIdx) && onJumpToClause && (
                  <button type="button" className="primary-btn sm" onClick={() => onJumpToClause(selectedClauseIdx)}>
                    Open in Contract
                  </button>
                )}
                {Number.isInteger(selectedClauseIdx) && selectedFlag && onOpenRedline && (
                  <button type="button" className="secondary-btn sm" onClick={() => onOpenRedline(selectedClauseIdx)}>
                    Review Risk / Redline
                  </button>
                )}
              </div>
            </aside>
          )}
        </div>
      )}

      {/* Conflict Explorer comparison cards */}
      {mode === "conflict" && conflicts.length > 0 && (
        <div className="kg-conflict-cards no-print">
          {conflicts.map((c, i) => (
            <div className="kg-conflict-item" key={c.id || i}>
              <div className="kg-conflict-item-head">
                <strong>{c.title || CONFLICT_LABELS[c.conflictType] || "Conflict"}</strong>
                {c.valueA != null && c.valueB != null && (
                  <span className="kg-conflict-vals">{c.valueA} vs {c.valueB}</span>
                )}
              </div>
              {c.reasoningClassification && (
                <div className="kg-inspector-ev" style={{ marginTop: 2, marginBottom: 4 }}>
                  {String(c.reasoningClassification).replaceAll("_", " ")}
                  {c.reasoningTrace?.[0]?.reason ? ` — ${c.reasoningTrace[0].reason}` : ""}
                </div>
              )}
              {c.suggestedResolution && <p>{c.suggestedResolution}</p>}
              <div className="kg-conflict-btns">
                {Number.isInteger(c.clauseAIndex) && onJumpToClause && (
                  <button type="button" className="text-btn" onClick={() => onJumpToClause(c.clauseAIndex)}>
                    Open {formatClauseRef({ heading: clauses.find((cl) => cl.index === c.clauseAIndex)?.heading, clauseIndex: c.clauseAIndex, short: true })} ↗
                  </button>
                )}
                {Number.isInteger(c.clauseBIndex) && onJumpToClause && (
                  <button type="button" className="text-btn" onClick={() => onJumpToClause(c.clauseBIndex)}>
                    Open {formatClauseRef({ heading: clauses.find((cl) => cl.index === c.clauseBIndex)?.heading, clauseIndex: c.clauseBIndex, short: true })} ↗
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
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
          <p>This report did not include a contract knowledge graph.</p>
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
