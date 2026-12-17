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
        self._members: dict[str, set[str]] = {}
        self._heads: dict[str, set[str]] = {}
        self._streams: dict[str, nx.DiGraph] = {}
        self._by_hash = by_hash
        self._graph = nx.DiGraph()
        for event in events:
            if event.file_hash in by_hash or event.event_id in event_ids:
                raise CausalHistoryError(f"duplicate journal identity: {event.event_id} ({event.file_hash})")
            # Lazy projections must use the validated snapshot, not a mutable
            # mapping retained by the caller.
            event = CausalEvent(event.file_hash, event.event_id,
                                {stream: tuple(parents) for stream, parents in event.parents.items()})
            by_hash[event.file_hash] = event
            event_ids.add(event.event_id)
            self._graph.add_node(event.file_hash)
            for stream in event.parents:
                self._members.setdefault(stream, set()).add(event.file_hash)

        roots: dict[str, list[str]] = {}
        consumed: dict[str, set[str]] = {}
        joins: list[tuple[str, str, tuple[str, ...]]] = []
        for key, event in by_hash.items():
            for stream, parents in event.parents.items():
                if not parents:
                    roots.setdefault(stream, []).append(key)
                elif len(parents) > 1:
                    joins.append((stream, key, parents))
                if len(set(parents)) != len(parents):
                    raise CausalHistoryError(f"{event.event_id}: duplicate parent in stream {stream}")
                for parent in parents:
                    if parent not in by_hash:
                        raise CausalHistoryError(f"{event.event_id}: missing predecessor {parent} in stream {stream}")
                    if stream not in by_hash[parent].parents:
                        raise CausalHistoryError(f"{event.event_id}: predecessor {parent} is outside stream {stream}")
                    consumed.setdefault(stream, set()).add(parent)
                    self._graph.add_edge(parent, key)

        # A cycle may span several streams even when each stream alone is acyclic.
        if not nx.is_directed_acyclic_graph(self._graph):
            cycle = nx.find_cycle(self._graph)
            raise CausalHistoryError("causal journal cycle: " + " -> ".join([cycle[0][0], *(b for _, b in cycle)]))
        for stream, members in self._members.items():
            stream_roots = roots.get(stream, [])
            if len(stream_roots) != 1:
                raise CausalHistoryError(f"stream {stream} must have exactly one root; found {sorted(stream_roots)}")
            self._heads[stream] = members - consumed.get(stream, set())
        # Only a stream with a join needs its individual graph at validation
        # time. The union still checks all cross-stream cycles.
        for stream, node, parents in joins:
            graph = self._stream_graph(stream)
            if any(nx.has_path(graph, left, right) or nx.has_path(graph, right, left)
                   for index, left in enumerate(parents) for right in parents[index + 1:]):
                raise CausalHistoryError(f"non-independent join parents for {node} in stream {stream}")

    def _stream_graph(self, stream: str) -> nx.DiGraph:
        if stream not in self._streams:
            graph = nx.DiGraph()
            members = self._members[stream]
            graph.add_nodes_from(members)
            graph.add_edges_from((parent, key) for key in members
                                 for parent in self._by_hash[key].parents[stream])
            self._streams[stream] = graph
        return self._streams[stream]

    def streams(self) -> tuple[str, ...]:
        return tuple(sorted(self._members))

    def heads(self, stream: str) -> set[str]:
        """All maximal events in this stream, not merely the newest timestamp."""
        return set(self._heads.get(stream, ()))

    def unique_head(self, stream: str) -> str | None:
        """Return the unique head or fail closed on an unresolved fork."""
        heads = self.heads(stream)
        if len(heads) > 1:
            raise CausalHistoryError(f"ambiguous journal heads for {stream}: {sorted(heads)}; resolve the fork")
        return next(iter(heads), None)

    def ancestors(self, stream: str, event_hash: str) -> set[str]:
        if event_hash not in self._members.get(stream, ()):
            raise CausalHistoryError(f"event {event_hash} not in stream {stream}")
        return nx.ancestors(self._stream_graph(stream), event_hash)

    def maximal_hashes(self, candidates: Iterable[str]) -> set[str]:
        """Causally maximal members of a set; never choose among siblings."""
        pending = set(candidates)
        if not pending <= self._graph.nodes:
            raise CausalHistoryError("unknown candidate event hash")
        if len(pending) <= 1:
            return pending
        # Multi-source predecessor walk: visit only ancestors of candidates,
        # once each. A candidate is non-maximal iff another candidate reaches it.
        covered: set[str] = set()
        stack = [parent for node in pending for parent in self._graph.predecessors(node)]
        while stack:
            node = stack.pop()
            if node not in covered:
                covered.add(node)
                stack.extend(self._graph.predecessors(node))
        return pending - covered

    def ordered_hashes(self, *, key=str) -> list[str]:
        """Deterministic causal presentation; incomparable events remain incomparable.

        Hash ordering is merely a display tie-break. It must never select a
        predecessor, settle a fork, determine the latest write or grant a vote.
        """
        return list(nx.lexicographical_topological_sort(self._graph, key=key))
