"""Causal journal topology derived solely from explicit event-hash references.

This layer validates topology, not the truth of a merge's content or an
actor's authorization. Callers must independently verify those proofs before
treating a join as a trusted event. It does not read clocks, paths or caches.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

import networkx as nx


class CausalHistoryError(ValueError):
    """A history is malformed or cannot supply an unambiguous predecessor."""


@dataclass(frozen=True)
class CausalEvent:
    file_hash: str
    event_id: str
    # Every affected decision stream has its own explicit predecessor set.
    parents: Mapping[str, tuple[str, ...]]


class CausalJournal:
    """Validated parent -> child DAG with one rooted projection per stream."""

    def __init__(self, events: Iterable[CausalEvent]) -> None:
        by_hash: dict[str, CausalEvent] = {}
        event_ids: set[str] = set()
        self._streams: dict[str, nx.DiGraph] = {}
        self._graph = nx.DiGraph()
        for event in events:
            if event.file_hash in by_hash or event.event_id in event_ids:
                raise CausalHistoryError(f"duplicate journal identity: {event.event_id} ({event.file_hash})")
            by_hash[event.file_hash] = event
            event_ids.add(event.event_id)
            self._graph.add_node(event.file_hash)
            for stream in event.parents:
                self._streams.setdefault(stream, nx.DiGraph()).add_node(event.file_hash)

        for key, event in by_hash.items():
            for stream, parents in event.parents.items():
                if len(set(parents)) != len(parents):
                    raise CausalHistoryError(f"{event.event_id}: duplicate parent in stream {stream}")
                for parent in parents:
                    if parent not in by_hash:
                        raise CausalHistoryError(f"{event.event_id}: missing predecessor {parent} in stream {stream}")
                    if stream not in by_hash[parent].parents:
                        raise CausalHistoryError(f"{event.event_id}: predecessor {parent} is outside stream {stream}")
                    self._streams[stream].add_edge(parent, key)
                    self._graph.add_edge(parent, key)

        # A cycle may span several streams even when each stream alone is acyclic.
        if not nx.is_directed_acyclic_graph(self._graph):
            cycle = nx.find_cycle(self._graph)
            raise CausalHistoryError("causal journal cycle: " + " -> ".join([cycle[0][0], *(b for _, b in cycle)]))
        for stream, graph in self._streams.items():
            # A join must connect incomparable branches, not disguise two
            # events on the same chain as independent parent contributions.
            for node in graph:
                parents = list(graph.predecessors(node))
                if len(parents) > 1 and any(
                        nx.has_path(graph, left, right) or nx.has_path(graph, right, left)
                        for index, left in enumerate(parents) for right in parents[index + 1:]):
                    raise CausalHistoryError(f"non-independent join parents for {node} in stream {stream}")
            roots = [node for node, degree in graph.in_degree() if degree == 0]
            if len(roots) != 1:
                raise CausalHistoryError(f"stream {stream} must have exactly one root; found {sorted(roots)}")

    def streams(self) -> tuple[str, ...]:
        return tuple(sorted(self._streams))

    def heads(self, stream: str) -> set[str]:
        """All maximal events in this stream, not merely the newest timestamp."""
        graph = self._streams.get(stream)
        return set() if graph is None else {node for node, degree in graph.out_degree() if degree == 0}

    def unique_head(self, stream: str) -> str | None:
        """Return the unique head or fail closed on an unresolved fork."""
        heads = self.heads(stream)
        if len(heads) > 1:
            raise CausalHistoryError(f"ambiguous journal heads for {stream}: {sorted(heads)}; resolve the fork")
        return next(iter(heads), None)

    def ancestors(self, stream: str, event_hash: str) -> set[str]:
        graph = self._streams.get(stream)
        if graph is None or event_hash not in graph:
            raise CausalHistoryError(f"event {event_hash} not in stream {stream}")
        return nx.ancestors(graph, event_hash)

    def maximal_hashes(self, candidates: Iterable[str]) -> set[str]:
        """Causally maximal members of a set; never choose among siblings."""
        pending = set(candidates)
        if not pending <= self._graph.nodes:
            raise CausalHistoryError("unknown candidate event hash")
        if len(pending) <= 1:
            return pending
        # Reverse topological propagation identifies every candidate with a
        # candidate descendant, without pairwise path searches.
        covered: set[str] = set()
        maximal: set[str] = set()
        for node in reversed(list(nx.topological_sort(self._graph))):
            if node in pending and node not in covered:
                maximal.add(node)
            if node in pending or node in covered:
                covered.update(self._graph.predecessors(node))
        return maximal

    def ordered_hashes(self, *, key=str) -> list[str]:
        """Deterministic causal presentation; incomparable events remain incomparable.

        Hash ordering is merely a display tie-break. It must never select a
        predecessor, settle a fork, determine the latest write or grant a vote.
        """
        return list(nx.lexicographical_topological_sort(self._graph, key=key))
