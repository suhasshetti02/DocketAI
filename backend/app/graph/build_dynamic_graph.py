"""
Phase B — dynamic per-contract knowledge graph, built at runtime (Section 4).
Requires inspectable JSON node-link graphs ({jurisdiction}.graph.json).
"""
import json
from collections import deque
from itertools import islice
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
    path = GRAPHS_DIR / f"{jurisdiction}.graph.json"
    if not path.exists():
        if (GRAPHS_DIR / f"{jurisdiction}.gpickle").exists():
            raise InvalidStaticGraphError("Legacy graph disabled. Rebuild reviewed JSON offline.")
        raise FileNotFoundError(
            f"No static graph for jurisdiction={jurisdiction}. "
            "Run scripts/build_static_graphs.py first (and complete the "
            "human review step in build_static_graph.py before that)."
        )

    mtime_ns = path.stat().st_mtime_ns
    cache_key = (str(GRAPHS_DIR.resolve()), jurisdiction, "json")
    cached = _STATIC_GRAPH_CACHE.get(cache_key)
    if cached is not None and cached[0] == mtime_ns:
        return cached[1].copy()

    try:
        with path.open("r", encoding="utf-8") as f:
            payload = json.load(f)
        loaded = nx.node_link_graph(payload, directed=True, multigraph=True)
    except (
        json.JSONDecodeError,
        KeyError,
        TypeError,
        ValueError,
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


_CLAUSE_NUMBER = re.compile(r"^(?:(?:clause|article|paragraph)\s+)?(\d+(?:\.\d+)*(?:\(\w+\))*)(?=[.)\s]|$)", re.I)
_LINKS = {"REFERENCES", "DEPENDS_ON", "SUBJECT_TO", "EXCEPTION_TO", "LIMITS", "SURVIVES"}


def related_clauses(graph, index, hops=3, limit=16):
    """Shortest outgoing paths through explicit clause links, never via common hubs."""
    start = f"clause:{index}"
    if start not in graph:
        return {}
    seen = {start}
    queue = deque([(start, [])])
    paths = {}
    while queue and len(paths) < min(32, limit):
        source, path = queue.popleft()
        if len(path) >= min(4, hops):
            continue
        for _, target, edge in islice(graph.out_edges(source, data=True), 64):
            if edge["type"] not in _LINKS or not target.startswith("clause:") or target in seen:
                continue
            seen.add(target)
            steps = path + [(edge["type"], target)]
            paths[int(target.split(":")[1])] = steps
            queue.append((target, steps))
            if len(paths) >= min(32, limit):
                break
    return paths


def _contract_links(graph, clauses, semantics):
    graph.add_node("contract", type="Contract", attrs={"title": "Current contract"})
    numbers = {}
    for c in clauses:
        match = _CLAUSE_NUMBER.match(c.text) or _CLAUSE_NUMBER.match(c.heading or "")
        if match:
            key = match[1].lower()
            numbers[key] = c.index if key not in numbers else None
    for c, sem in zip(clauses, semantics):
        src = f"clause:{c.index}"
        graph.add_edge("contract", src, type="CONTAINS", origin="explicit", clause_index=c.index)
        for ref in dict.fromkeys(sem.cross_references):
            match = _CLAUSE_NUMBER.match(ref)
            idx = numbers.get(match[1].lower()) if match else None
            if idx is None or idx == c.index or ref not in c.text:
                continue
            prefix = c.text[:c.text.index(ref)].lower().rstrip()
            kind = "REFERENCES"
            for phrase, relation in (("subject to", "SUBJECT_TO"), ("except for", "EXCEPTION_TO"),
                                     ("notwithstanding", "EXCEPTION_TO"), ("unless", "EXCEPTION_TO"),
                                     ("except", "EXCEPTION_TO"), ("depends on", "DEPENDS_ON"),
                                     ("only if", "DEPENDS_ON"), ("limits", "LIMITS"), ("survives", "SURVIVES")):
                if prefix.endswith(phrase):
                    kind = relation
                    break
            graph.add_edge(src, f"clause:{idx}", type=kind, origin="explicit",
                           clause_index=c.index, reason=ref)
        facts = [
            ("Amount", "HAS_AMOUNT", [a.get("text") for a in sem.amounts]),
            ("Deadline", "HAS_DEADLINE", sem.deadlines),
            ("Condition", "SUBJECT_TO", sem.conditions),
            ("Exception", "EXCEPTION_TO", sem.exceptions),
            ("DefinedTerm", "DEFINES", sem.defined_terms),
        ]
        for entity, rel, values in facts:
            for n, value in enumerate(dict.fromkeys(values)):
                if not value or value not in c.text:
                    continue
                node = f"{entity}:{c.index}:{n}"
                graph.add_node(node, type=entity, attrs={"title": value, "clause_index": c.index})
                u, v = (node, src) if entity == "Exception" else (src, node)
                graph.add_edge(u, v, type=rel, origin="explicit", clause_index=c.index, reason=value)
        for match in re.finditer(r"\bsurvives?\s+(?:the\s+)?(?:termination|expiry|expiration)\b", c.text, re.I):
            if re.search(r"\b(?:not|never)\s*$", c.text[:match.start()], re.I):
                continue
            graph.add_node("event:end", type="Event", attrs={"title": "Contract end"})
            graph.add_edge(src, "event:end", type="SURVIVES", origin="explicit",
                           clause_index=c.index, reason=match[0])


def build_contract_knowledge_graph(
    graph: nx.MultiDiGraph,
    classified_clauses: list,
    semantics_list: list,
    jurisdiction: str,
    flags: list[dict],
) -> nx.MultiDiGraph:
    """Materialize Party, Obligation, ContractParameter, DISADVANTAGES, and validated INVOKES edges."""
    _contract_links(graph, classified_clauses, semantics_list)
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
            kind = {"permitted": "PERMITS", "prohibited": "PROHIBITS"}.get(ob.modality, "OBLIGATES")
            graph.add_edge(clause_id, ob_id, type=kind, clause_index=sem.clause_index,
                           origin="inferred", reason=ob.quote_span or ob.action)
            if ob.beneficiary and ob.beneficiary != "unknown":
                recipient = f"party:{_slug(ob.beneficiary)}"
                graph.add_node(recipient, type="Party", attrs={"title": ob.beneficiary.replace("_", " ").title()})
                graph.add_edge(ob_id, recipient, type="BENEFITS", clause_index=sem.clause_index,
                               reason=ob.quote_span or ob.action, origin="inferred")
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
                graph.add_edge(ob_id, party_id, type=kind, clause_index=sem.clause_index, role="actor",
                               reason=ob.quote_span or ob.action, origin="inferred")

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
                graph.add_edge(clause_id, param_id, type="HAS_PARAMETER", jurisdiction="", reason=p_name)
                if p_name == "liability_cap" and p_val == "capped" and sem.liability_cap_text:
                    graph.add_edge(param_id, clause_id, type="LIMITS", origin="inferred",
                                   clause_index=sem.clause_index, reason=sem.liability_cap_text)

    invokes_edges: list[GraphEdge] = []
    seen_invokes: set[tuple[str, str]] = set()
    for num, f in enumerate(flags):
        clause_id = f"clause:{f['clause_index']}"
        sev = f.get("base_severity", f.get("severity"))
        if sev in {"high", "medium"}:
            risk = f"risk:{num}"
            graph.add_node(risk, type="RiskFinding", attrs={"title": f["title"], "severity": sev,
                                                           "clause_index": f["clause_index"]})
            graph.add_edge(clause_id, risk, type="HAS_RISK", origin="inferred",
                           reason=f["title"], clause_index=f["clause_index"])
            hit = f.get("citation") or {}
            excerpt = f.get("supporting_excerpt")
            if (hit.get("node_id") in graph and hit.get("jurisdiction") == jurisdiction
                    and f.get("evidence_status") in {"partial_support", "direct_support"}
                    and excerpt and excerpt in hit.get("text", "")):
                graph.add_edge(risk, hit["node_id"], type="SUPPORTED_BY", origin="inferred",
                               reason=f["evidence_status"] + " · " + excerpt, clause_index=f["clause_index"])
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
    dynamic_types = {"Contract", "Amount", "Deadline", "Condition", "Exception", "Event", "DefinedTerm", "RiskFinding", "Clause", "Party", "Obligation", "ContractParameter", "LifecycleStage", "ClauseType"}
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
                    if k in {"clause_index", "act_short", "section_id", "severity", "actor", "beneficiary", "action", "modality", "name", "value", "lifecycle_stage", "clause_type"}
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
                "origin": edata.get("origin", "inferred"),
                "clauseIndex": edata.get("clause_index", int(src[7:]) if src.startswith("clause:") else None),
                "reason": edata.get("reason") or edata.get("title") or edata.get("evidence_status")
                          or edata.get("type", "").replace("_", " ").lower() + " rule",
            }
            for meta_key in ("conflict_id", "conflict_type", "severity", "title", "value_a", "value_b"):
                if meta_key in edata and edata[meta_key] is not None:
                    edge_obj[meta_key] = edata[meta_key]
            edges_out.append(edge_obj)

    return {"nodes": nodes_out, "edges": edges_out, "comparisonCounts": dict(graph.graph.get("comparisonCounts", {}))}


def commit_edges(graph: nx.MultiDiGraph, edges: list[GraphEdge], expected_jurisdiction: str | None = None) -> nx.MultiDiGraph:
    """Validate jurisdiction-sensitive edges before adding them to the runtime graph."""
    for edge in edges:
        expected = expected_jurisdiction or edge.jurisdiction
        if expected is not None:
            validate_edge_jurisdiction(graph, edge, expected_jurisdiction=expected)
        graph.add_edge(edge.source_id, edge.target_id, type=edge.type, jurisdiction=edge.jurisdiction, **edge.attrs)
    return graph
