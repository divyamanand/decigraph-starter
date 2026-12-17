"""Derived journal topology, separate from decision relationships and integrity policy.

Hash resolution and merge-note interpretation remain with the verifier. These
projections never make a journal record or a claimed merge trustworthy.
"""
from __future__ import annotations

from functools import cached_property


class ChainTopology:
    """Index-based child -> predecessor graph, retaining the verifier's hash lookup."""

    def __init__(self, group, position):
        self.parents = {index: position[item.event.prev_hash] for index, item in enumerate(group)
                        if item.event.prev_hash and item.event.prev_hash in position}
        self.size = len(group)
        # Strictly decreasing indices prove acyclicity without constructing a graph.
        self.forward = any(parent >= child for child, parent in self.parents.items())

    @cached_property
    def graph(self):
        import networkx as nx

        graph = nx.DiGraph()
        graph.add_nodes_from(range(self.size))
        graph.add_edges_from(self.parents.items())
        return graph

    @cached_property
    def cyclic_nodes(self):
        if not self.forward:
            return set()
        import networkx as nx

        return {node for component in nx.strongly_connected_components(self.graph)
                if len(component) > 1 or self.graph.has_edge(next(iter(component)), next(iter(component)))
                for node in component}

    def earlier_reaching(self, index):
        if not self.forward:
            return set()
        import networkx as nx

        return nx.ancestors(self.graph, index)


class HashLineage:
    """Functional predecessor graph; the caller supplies the exact hash-to-record map."""

    def __init__(self, by_hash, *, stream=None):
        self.by_hash = by_hash
        self.stream = stream

    def parent(self, item):
        return item.event.content_parent(self.stream)

    @cached_property
    def graph(self):
        import networkx as nx

        graph = nx.DiGraph()
        graph.add_nodes_from(self.by_hash)
        graph.add_edges_from((key, self.parent(item)) for key, item in self.by_hash.items()
                             if self.parent(item) in self.by_hash)
        return graph

    def from_record(self, start):
        """Nearest-first records, stopping at cycles or missing links.

        Handle malformed duplicate hashes without replacing the supplied starting
        record with another event that happens to have the same file hash.
        """
        if start is None:
            return
        yield start
        parent = self.parent(start) or ""
        if parent not in self.by_hash or parent == start.file_hash:
            return
        import networkx as nx

        graph = self.graph
        if start.file_hash in graph:
            graph = nx.subgraph_view(graph, filter_node=lambda key: key != start.file_hash)
        for key in nx.dfs_preorder_nodes(graph, source=parent):
            yield self.by_hash[key]

    def nearest_values(self, values):
        """Resolve inherited values with one reverse multi-source BFS per snapshot."""
        if not values:
            return {}
        import networkx as nx

        found = dict(values)
        for layer in nx.bfs_layers(self.graph.reverse(copy=False), sorted(values)):
            for key in layer:
                if key not in found:
                    found[key] = found[self.parent(self.by_hash[key])]
        return found

    def reaches(self, start, goal):
        return any(item.file_hash == goal for item in self.from_record(start))


def kept_event_ids(group, kept, by_hash, merge_parents, *, stream=None):
    """Ancestry of retained versions, including the verifier's resolved merge parents.

    Duplicate event identities are invalid journal input. Do not use ambiguous
    identities as proof that a content change was retained; integrity reporting
    independently flags duplicate records.
    """
    identifiers = [item.event.event_id for item in group]
    if len(set(identifiers)) != len(identifiers) or len(by_hash) != len(group):
        return set()
    import networkx as nx

    graph = nx.DiGraph()
    graph.add_nodes_from(identifiers)
    for item in group:
        source = item.event.event_id
        parent = by_hash.get(item.event.content_parent(stream) or "")
        if parent is not None:
            graph.add_edge(source, parent.event.event_id)
        graph.add_edges_from((source, target) for target in merge_parents.get(source, ()))
    root = object()
    graph.add_edges_from((root, item.event.event_id) for item in kept)
    return nx.descendants(graph, root)
