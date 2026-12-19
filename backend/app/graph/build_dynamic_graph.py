"""
Phase B — dynamic per-contract knowledge graph, built at runtime (Section 4).
Prefers inspectable JSON node-link graphs ({jurisdiction}.graph.json) and
falls back safely to legacy {jurisdiction}.gpickle when JSON is absent.
"""
import json
import pickle
import re

import networkx as nx

from app.classification.lifecycle_tagger import tag_lifecycle_stage
from app.config import GRAPHS_DIR
from app.graph.schema import GraphEdge
from app.graph.validation import audit_graph_for_leaks, validate_edge_jurisdiction


class InvalidStaticGraphError(RuntimeError):
    """A stored graph cannot safely be used for retrieval."""


_STATIC_GRAPH_CACHE: dict[tuple[str, str, str], tuple[int, nx.MultiDiGraph]] = {}


def _slug(val: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(val or "").strip().lower()).strip("_") or "unknown"


def load_static_subgraph(jurisdiction: str) -> nx.MultiDiGraph:
    json_path = GRAPHS_DIR / f"{jurisdiction}.graph.json"
    pickle_path = GRAPHS_DIR / f"{jurisdiction}.gpickle"

    if json_path.exists():
        path = json_path
        fmt = "json"
    elif pickle_path.exists():
        path = pickle_path
        fmt = "pickle"
    else:
        raise FileNotFoundError(
            f"No static graph for jurisdiction={jurisdiction}. "
            "Run scripts/build_static_graphs.py first (and complete the "
            "human review step in build_static_graph.py before that)."
        )

    mtime_ns = path.stat().st_mtime_ns
    cache_key = (str(GRAPHS_DIR.resolve()), jurisdiction, fmt)
    cached = _STATIC_GRAPH_CACHE.get(cache_key)
    if cached is not None and cached[0] == mtime_ns:
        return cached[1].copy()

    try:
        if fmt == "json":
            with path.open("r", encoding="utf-8") as f:
                payload = json.load(f)
            loaded = nx.node_link_graph(payload, directed=True, multigraph=True)
        else:
            with path.open("rb") as f:
                loaded = pickle.load(f)
    except (
        json.JSONDecodeError,
        KeyError,
        TypeError,
        ValueError,
        pickle.PickleError,
        EOFError,
        AttributeError,
        ImportError,
    ) as exc:
        raise InvalidStaticGraphError(jurisdiction) from exc

    if not isinstance(loaded, nx.MultiDiGraph) or not loaded or audit_graph_for_leaks(loaded, jurisdiction):
        raise InvalidStaticGraphError(jurisdiction)
    _STATIC_GRAPH_CACHE[cache_key] = (mtime_ns, loaded)
    return loaded.copy()


def merge_contract_clauses(graph: nx.MultiDiGraph, classified_clauses: list) -> nx.MultiDiGraph:
    """Add one Clause node per classified clause with BELONGS_TO_TYPE and HAS_STAGE edges."""
    for clause in classified_clauses:
        clause_id = f"clause:{clause.index}"
        clause_type_id = f"clause_type:{_slug(clause.clause_type)}"
        stage = tag_lifecycle_stage(clause.clause_type, clause.text)
        stage_id = f"stage:{_slug(stage)}"

        graph.add_node(
            clause_id,
            id=clause_id,
            type="Clause",
            jurisdiction="",
            attrs={
                "heading": getattr(clause, "heading", None),
                "text": (clause.text or "")[:400],
                "clause_type": clause.clause_type,
                "lifecycle_stage": stage,
            },
        )
        graph.add_node(
            clause_type_id,
            id=clause_type_id,
            type="ClauseType",
            jurisdiction="",
            attrs={"title": clause.clause_type},
        )
        graph.add_node(
            stage_id,
            id=stage_id,
            type="LifecycleStage",
            jurisdiction="",
            attrs={"title": stage.title()},
        )
        graph.add_edge(
            clause_id,
            clause_type_id,
            type="BELONGS_TO_TYPE",
            jurisdiction="",
            clause_type=clause.clause_type,
        )
        graph.add_edge(
            clause_id,
            stage_id,
            type="HAS_STAGE",
            jurisdiction="",
            stage=stage,
        )
    return graph


def extract_dynamic_edges(
    contract_text: str,
    jurisdiction: str,
    semantics_list: list | None = None,
    graph: nx.MultiDiGraph | None = None,
) -> list[GraphEdge]:
    """Extract typed dynamic edges from ClauseSemantics objects when supplied."""
    edges: list[GraphEdge] = []
    if not semantics_list:
        return edges

    for sem in semantics_list:
        clause_id = f"clause:{sem.clause_index}"
        for i, ob in enumerate(getattr(sem, "obligations", []) or []):
            ob_id = f"obligation:{sem.clause_index}:{i}"
            edges.append(
                GraphEdge(
                    source_id=clause_id,
                    target_id=ob_id,
                    type="OBLIGATES",
                    jurisdiction=None,
                    attrs={"action": ob.action, "actor": ob.actor, "modality": ob.modality},
                )
            )
            if ob.actor and ob.actor != "unknown":
                party_id = f"party:{_slug(ob.actor)}"
                edges.append(
                    GraphEdge(
                        source_id=ob_id,
                        target_id=party_id,
                        type="DISADVANTAGES" if ob.is_negated else "OBLIGATES",
                        jurisdiction=None,
                        attrs={"role": "actor"},
                    )
                )

        param_pairs = [
            ("notice_days", sem.notice_days),
            ("payment_days", sem.payment_days),
            ("term_months", sem.term_months),
            ("liability_cap", sem.liability_cap if sem.liability_cap != "not_applicable" else None),
            ("auto_renew", sem.auto_renews if sem.auto_renews is not None else None),
        ]
        for p_name, p_val in param_pairs:
            if p_val is not None:
                param_id = f"param:{p_name}:{_slug(str(p_val))}"
                edges.append(
                    GraphEdge(
                        source_id=clause_id,
                        target_id=param_id,
                        type="HAS_PARAMETER",
                        jurisdiction=None,
                        attrs={"parameter": p_name, "value": p_val},
                    )
                )
    return edges


def build_contract_knowledge_graph(
    graph: nx.MultiDiGraph,
    classified_clauses: list,
    semantics_list: list,
    jurisdiction: str,
    flags: list[dict],
) -> nx.MultiDiGraph:
    """Materialize Party, Obligation, ContractParameter, DISADVANTAGES, and validated INVOKES edges."""
    for sem in semantics_list:
        clause_id = f"clause:{sem.clause_index}"
        for i, ob in enumerate(getattr(sem, "obligations", []) or []):
            ob_id = f"obligation:{sem.clause_index}:{i}"
            graph.add_node(
                ob_id,
                id=ob_id,
                type="Obligation",
                jurisdiction="",
                attrs={
                    "title": f"{ob.action} ({ob.modality})",
                    "action": ob.action,
                    "actor": ob.actor,
                    "beneficiary": ob.beneficiary,
                    "modality": ob.modality,
                    "is_negated": ob.is_negated,
                    "is_mutual": ob.is_mutual,
                },
            )
            graph.add_edge(clause_id, ob_id, type="OBLIGATES", jurisdiction="")
            if ob.actor and ob.actor != "unknown":
                party_id = f"party:{_slug(ob.actor)}"
                if party_id not in graph:
                    graph.add_node(
                        party_id,
                        id=party_id,
                        type="Party",
                        jurisdiction="",
                        attrs={"title": ob.actor.replace("_", " ").title()},
                    )
                graph.add_edge(ob_id, party_id, type="OBLIGATES", jurisdiction="", role="actor")

        param_pairs = [
            ("notice_days", sem.notice_days),
            ("payment_days", sem.payment_days),
            ("term_months", sem.term_months),
            ("liability_cap", sem.liability_cap if sem.liability_cap != "not_applicable" else None),
            ("auto_renew", sem.auto_renews if sem.auto_renews is not None else None),
        ]
        for p_name, p_val in param_pairs:
            if p_val is not None:
                param_id = f"param:{p_name}:{_slug(str(p_val))}"
                if param_id not in graph:
                    graph.add_node(
                        param_id,
                        id=param_id,
                        type="ContractParameter",
                        jurisdiction="",
                        attrs={
                            "title": f"{p_name.replace('_', ' ').title()}: {p_val}",
                            "name": p_name,
                            "value": p_val,
                        },
                    )
                graph.add_edge(clause_id, param_id, type="HAS_PARAMETER", jurisdiction="")

    invokes_edges: list[GraphEdge] = []
    seen_invokes: set[tuple[str, str]] = set()
    for f in flags:
        clause_id = f"clause:{f['clause_index']}"
        sev = f.get("severity")
        if sev in {"high", "medium"}:
            disadv = f.get("disadvantaged_party")
            if disadv and disadv not in {"neither party", "uncertain"}:
                party_id = f"party:{_slug(disadv)}"
                if party_id not in graph:
                    graph.add_node(
                        party_id,
                        id=party_id,
                        type="Party",
                        jurisdiction="",
                        attrs={"title": disadv.title()},
                    )
                graph.add_edge(clause_id, party_id, type="DISADVANTAGES", jurisdiction="", severity=sev)

        ev_status = f.get("evidence_status")
        cit = f.get("citation") or {}
        target_id = cit.get("node_id")
        if ev_status in {"direct_support", "partial_support"} and target_id and target_id in graph:
            key = (clause_id, target_id)
            if key not in seen_invokes:
                seen_invokes.add(key)
                invokes_edges.append(
                    GraphEdge(
                        source_id=clause_id,
                        target_id=target_id,
                        type="INVOKES",
                        jurisdiction=jurisdiction,
                        attrs={"evidence_status": ev_status, "severity": sev},
                    )
                )

    if invokes_edges:
        graph = commit_edges(graph, invokes_edges, expected_jurisdiction=jurisdiction)
    return graph


def commit_conflict_edges(graph: nx.MultiDiGraph, conflicts: list) -> nx.MultiDiGraph:
    """Add CONFLICTS_WITH edges between contradicting Clause nodes in the dynamic graph."""
    for conflict in conflicts or []:
        src = f"clause:{conflict.clause_a_index}"
        dst = f"clause:{conflict.clause_b_index}"
        if src in graph and dst in graph:
            graph.add_edge(
                src,
                dst,
                type="CONFLICTS_WITH",
                jurisdiction="",
                conflict_id=conflict.id,
                conflict_type=conflict.conflict_type,
                severity=conflict.severity,
                title=conflict.title,
                value_a=conflict.value_a,
                value_b=conflict.value_b,
            )
    return graph


def export_contract_graph_payload(graph: nx.MultiDiGraph) -> dict:
    """Export only the contract's dynamic subgraph + connected StatuteSection & AMENDED_BY nodes."""
    dynamic_types = {"Clause", "Party", "Obligation", "ContractParameter", "LifecycleStage", "ClauseType"}
    keep_nodes: set[str] = set()

    for nid, data in graph.nodes(data=True):
        if data.get("type") in dynamic_types and (
            not nid.startswith("clause_type:")
            or any(graph.nodes[u].get("type") == "Clause" for u, _ in graph.in_edges(nid))
        ):
            keep_nodes.add(nid)

    # Pull in StatuteSection nodes directly INVOKED by this contract's clauses, plus their AMENDED_BY targets
    statute_nodes: set[str] = set()
    for nid in list(keep_nodes):
        if graph.nodes[nid].get("type") == "Clause":
            for _, target, edata in graph.out_edges(nid, data=True):
                if edata.get("type") == "INVOKES" and graph.nodes.get(target, {}).get("type") == "StatuteSection":
                    statute_nodes.add(target)

    amended_targets: set[str] = set()
    for sn in statute_nodes:
        for _, target, edata in graph.out_edges(sn, data=True):
            if edata.get("type") == "AMENDED_BY" and target in graph:
                amended_targets.add(target)

    keep_nodes |= statute_nodes | amended_targets

    nodes_out: list[dict] = []
    for nid in sorted(keep_nodes):
        data = graph.nodes[nid]
        attrs = data.get("attrs", {}) or {}
        label = attrs.get("title") or attrs.get("heading") or nid
        nodes_out.append(
            {
                "id": nid,
                "type": data.get("type", "Unknown"),
                "label": str(label)[:80],
                "jurisdiction": data.get("jurisdiction") or "",
                "attrs": {
                    k: v
                    for k, v in attrs.items()
                    if k in {"act_short", "section_id", "severity", "action", "modality", "name", "value", "lifecycle_stage", "clause_type"}
                },
            }
        )

    edges_out: list[dict] = []
    for src, dst, key, edata in graph.edges(keys=True, data=True):
        if src in keep_nodes and dst in keep_nodes:
            edge_obj = {
                "id": f"{src}->{dst}:{edata.get('type', 'REL')}:{key}",
                "source": src,
                "target": dst,
                "type": edata.get("type", "RELATED"),
                "jurisdiction": edata.get("jurisdiction") or "",
                "reason": edata.get("reason") or "",
            }
            for meta_key in ("conflict_id", "conflict_type", "severity", "title", "value_a", "value_b"):
                if meta_key in edata and edata[meta_key] is not None:
                    edge_obj[meta_key] = edata[meta_key]
            edges_out.append(edge_obj)

    return {"nodes": nodes_out, "edges": edges_out}


def commit_edges(graph: nx.MultiDiGraph, edges: list[GraphEdge], expected_jurisdiction: str | None = None) -> nx.MultiDiGraph:
    """Validate jurisdiction-sensitive edges before adding them to the runtime graph."""
    for edge in edges:
        expected = expected_jurisdiction or edge.jurisdiction
        if expected is not None:
            validate_edge_jurisdiction(graph, edge, expected_jurisdiction=expected)
        graph.add_edge(edge.source_id, edge.target_id, type=edge.type, jurisdiction=edge.jurisdiction, **edge.attrs)
    return graph
