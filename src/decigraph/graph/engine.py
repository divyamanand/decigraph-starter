"""Deterministic in-memory graph projections and cycle diagnostics.

Canonical records remain outside NetworkX. Each projection represents a single
relationship type; the caller chooses the direction and supplies endpoints.
"""
from __future__ import annotations

from collections.abc import Iterable

import networkx as nx


def relationship_projection(
    nodes: Iterable[str], pairs: Iterable[tuple[str, str]], *, directed: bool
) -> nx.Graph:
    graph = nx.DiGraph() if directed else nx.Graph()
    graph.add_nodes_from(sorted(set(nodes)))
    graph.add_edges_from(sorted(pairs))
    return graph


def cycle_path(graph: nx.DiGraph) -> list[str] | None:
    """Return one deterministic, closed directed cycle witness, if present."""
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
    if source == target:
        return [source, source]
    try:
        path = nx.shortest_path(graph, source=target, target=source)
    except (nx.NetworkXNoPath, nx.NodeNotFound):
        return None
    return [source, *path]
