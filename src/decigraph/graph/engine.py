"""Deterministic in-memory graph projections and cycle diagnostics.

Canonical records remain outside NetworkX. Each projection represents a single
relationship type; the caller chooses the direction and supplies endpoints.
"""
from __future__ import annotations

from collections.abc import Iterable

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import networkx as nx


def relationship_projection(
    nodes: Iterable[str], pairs: Iterable[tuple[str, str]], *, directed: bool
) -> nx.Graph:
    import networkx as nx

    graph = nx.DiGraph() if directed else nx.Graph()
    graph.add_nodes_from(sorted(set(nodes)))
    graph.add_edges_from(sorted(pairs))
    return graph


def cycle_path(graph: nx.DiGraph) -> list[str] | None:
    """Return one deterministic, closed directed cycle witness, if present."""
    import networkx as nx

    try:
        edges = nx.find_cycle(graph)
    except nx.NetworkXNoCycle:
        return None
    nodes = [source for source, _ in edges]
    start = nodes.index(min(nodes))
    nodes = nodes[start:] + nodes[:start]
    return nodes + [nodes[0]]


def closing_cycle_path(graph: nx.DiGraph, source: str, target: str) -> list[str] | None:
    """Would adding source -> target close a cycle? Never mutate the graph."""
    import networkx as nx

    if source == target:
        return [source, source]
    try:
        path = nx.shortest_path(graph, source=target, target=source)
    except (nx.NetworkXNoPath, nx.NodeNotFound):
        return None
    return [source, *path]


def cyclic_components(graph: nx.DiGraph):
    """One deterministic witness and all cyclic edges per SCC, without enumerating simple cycles."""
    import networkx as nx

    components = sorted(tuple(sorted(c)) for c in nx.strongly_connected_components(graph)
                        if len(c) > 1 or graph.has_edge(next(iter(c)), next(iter(c))))
    for members in components:
        subgraph = graph.subgraph(members)
        pairs = tuple(sorted(subgraph.edges))
        edges = nx.find_cycle(subgraph, source=members[0])
        witness = tuple(source for source, _ in edges) + (edges[0][0],)
        yield members, pairs, witness


def record_projections(nodes, edges):
    """Per-relation projections of canonical edge records, with edge IDs as attributes."""
    from decigraph.graph.relationships import relationship_spec

    ordered = sorted(edges, key=lambda item: item.edge_id)
    if not ordered:
        return {}
    import networkx as nx

    node_ids = sorted(set(nodes))
    graphs = {}
    for edge in ordered:
        relation = edge.relation
        if relation not in graphs:
            graph = nx.DiGraph() if relationship_spec(relation).directionality == "directed" else nx.Graph()
            graph.add_nodes_from(node_ids)
            graphs[relation] = graph
        graphs[relation].add_edge(edge.source_id, edge.target_id, record=edge)
    return graphs


def incident_records(projections, node, *, relation=None):
    """Yield each canonical incident record once, including undirected edges."""
    for kind, graph in projections.items():
        if (relation is not None and kind != relation) or node not in graph:
            continue
        rows = graph.edges(node, data="record")
        if graph.is_directed():
            rows = list(rows) + list(graph.in_edges(node, data="record"))
        seen = set()
        for _, _, edge in rows:
            if edge.edge_id not in seen:
                seen.add(edge.edge_id)
                yield edge


def connected_groups(graph: nx.Graph) -> list[tuple[str, ...]]:
    """Stable connected components; weak components for an explicitly directed graph."""
    import networkx as nx

    groups = nx.weakly_connected_components(graph) if graph.is_directed() else nx.connected_components(graph)
    return sorted(tuple(sorted(group)) for group in groups)


def dependency_order(graph: nx.DiGraph, subject: str) -> list[str] | None:
    """Dependency-first order of the subject's upstream subgraph, or None for a cycle."""
    import networkx as nx

    if subject not in graph:
        return []
    subgraph = graph.subgraph(nx.descendants(graph, subject) | {subject})
    try:
        return list(nx.lexicographical_topological_sort(subgraph.reverse(copy=False)))
    except nx.NetworkXUnfeasible:
        return None
