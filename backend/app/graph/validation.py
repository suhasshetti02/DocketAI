"""
Jurisdiction-isolation validation (Section 4). This is the single most
important safety mechanism in the whole graph layer: it's what makes the
acceptance criterion "zero cross-jurisdiction citations" (Section 9)
actually enforceable in code rather than hoped for.

Do not weaken, bypass, or "temporarily disable" this check, even during
debugging — a silently-disabled guard here is exactly how a wrong-country
statute ends up cited to a real user.
"""
import networkx as nx

from app.graph.schema import GraphEdge, JURISDICTION_SENSITIVE_EDGES


class JurisdictionIsolationError(ValueError):
    pass


def validate_edge_jurisdiction(
    graph: nx.MultiDiGraph, edge: GraphEdge, expected_jurisdiction: str
) -> None:
    if edge.type not in JURISDICTION_SENSITIVE_EDGES:
        return

    if edge.jurisdiction != expected_jurisdiction:
        raise JurisdictionIsolationError(
            f"Rejected {edge.type} edge: edge jurisdiction "
            f"'{edge.jurisdiction}' does not match contract jurisdiction "
            f"'{expected_jurisdiction}'."
        )

    if graph is not None:
        for node_id in (edge.source_id, edge.target_id):
            if node_id in graph.nodes:
                node_jur = (graph.nodes[node_id].get("jurisdiction") or "").strip()
                if node_jur and node_jur != expected_jurisdiction:
                    raise JurisdictionIsolationError(
                        f"Rejected {edge.type} edge: node '{node_id}' belongs to jurisdiction "
                        f"'{node_jur}', expected '{expected_jurisdiction}'."
                    )


def audit_graph_for_leaks(graph: nx.MultiDiGraph, expected_jurisdiction: str) -> list[str]:
    """Sweep all StatuteSection nodes and jurisdiction-sensitive edges for cross-border leaks."""
    if graph is None:
        return ["Graph is None."]

    issues: list[str] = []
    for node_id, data in graph.nodes(data=True):
        node_jur = (data.get("jurisdiction") or "").strip()
        if data.get("type") == "StatuteSection" and node_jur != expected_jurisdiction:
            issues.append(
                f"StatuteSection '{node_id}' has jurisdiction '{node_jur}' != '{expected_jurisdiction}'."
            )
        elif node_jur and node_jur != expected_jurisdiction:
            issues.append(
                f"Node '{node_id}' has mismatched jurisdiction '{node_jur}' != '{expected_jurisdiction}'."
            )

    for src, dst, data in graph.edges(data=True):
        edge_type = data.get("type")
        if edge_type not in JURISDICTION_SENSITIVE_EDGES:
            continue
        edge_jur = (data.get("jurisdiction") or "").strip()
        if edge_jur and edge_jur != expected_jurisdiction:
            issues.append(
                f"Edge ({src} -> {dst}, {edge_type}) has jurisdiction '{edge_jur}' != '{expected_jurisdiction}'."
            )
    return issues
