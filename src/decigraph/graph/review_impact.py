"""Compare decision impact across two Git snapshots in linear-size graph state."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from collections.abc import Mapping
from typing import TYPE_CHECKING

from decigraph.graph.engine import relationship_projection

if TYPE_CHECKING:
    from decigraph.graph.models import Edge
    from decigraph.schema import Decision

ACTIVE = frozenset({"proposed", "accepted"})
RETIRED = frozenset({"superseded", "deprecated", "rejected"})


@dataclass(frozen=True)
class ReviewImpact:
    changed_subjects: list[str]
    dependent_revalidation: list[str]
    conflict_revalidation: list[str]
    unavailable_dependencies: list[dict[str, str]]
    before_next_hop: dict[str, str | None]
    after_next_hop: dict[str, str | None]
    potentially_affected_paths: list[str]
    potentially_affected_components: list[str]

    def to_json(self) -> dict:
        return asdict(self)

    def path(self, identifier: str, *, after: bool) -> list[str] | None:
        hops = self.after_next_hop if after else self.before_next_hop
        if identifier not in hops:
            return None
        result = [identifier]
        while hops[result[-1]] is not None:
            result.append(hops[result[-1]])
        return result


def _forest(records: Mapping[str, Decision], edges: Mapping[str, Edge], roots: set[str]) -> dict[str, str | None]:
    """One deterministic shortest witness to any changed root, in a single BFS."""
    sources = roots & records.keys()
    if not sources:
        return {}
    # Only actual decision records participate; dangling edges are diagnosed by validation.
    pairs = [(e.target_id, e.source_id) for e in edges.values()
             if e.relation == "depends_on" and e.source_id in records and e.target_id in records]
    if not pairs:
        return dict.fromkeys(sorted(sources))
    import networkx as nx

    graph = relationship_projection((), pairs, directed=True)
    graph.add_nodes_from(sorted(sources))
    sentinel = object()
    graph.add_edges_from((sentinel, source) for source in sorted(sources))
    return dict(sorted((node, None if parent is sentinel else parent)
                       for node, parent in nx.bfs_predecessors(graph, sentinel, sort_neighbors=sorted)))


def review_impact(before: Mapping[str, Decision], before_edges: Mapping[str, Edge],
                  after: Mapping[str, Decision], after_edges: Mapping[str, Edge]) -> ReviewImpact:
    """Advisory graph delta; no authorization or semantic contradiction claims."""
    roots = set(before) ^ set(after)
    for identifier in before.keys() & after.keys():
        old, new = before[identifier], after[identifier]
        if (old.status, old.text_digest(), old.scope) != (new.status, new.text_digest(), new.scope):
            roots.add(identifier)
    conflicts = set()
    changed_edges = set(before_edges) ^ set(after_edges)
    for identifier in changed_edges:
        edge = after_edges.get(identifier) or before_edges[identifier]
        if edge.relation == "depends_on":
            roots.add(edge.source_id)
        elif edge.relation == "supersedes":
            roots.update((edge.source_id, edge.target_id))
        elif edge.relation == "conflicts_with":
            conflicts.update((edge.source_id, edge.target_id))
    # Existing explicit conflicts must be rechecked when either decision changes.
    # These are review candidates, not dependency-propagation roots.
    for edges in (before_edges, after_edges):
        for edge in edges.values():
            if edge.relation == "conflicts_with" and (edge.source_id in roots or edge.target_id in roots):
                conflicts.update((edge.source_id, edge.target_id))
    previous = _forest(before, before_edges, roots)
    current = _forest(after, after_edges, roots)
    live = {identifier for identifier, record in after.items() if record.status in ACTIVE}
    dependent = (set(previous) | set(current)) & live - roots
    unavailable = []
    for identifier, edge in sorted(after_edges.items()):
        if edge.relation != "depends_on" or edge.source_id not in live:
            continue
        newly_accepted = (after[edge.source_id].status == "accepted"
                          and (edge.source_id not in before or before[edge.source_id].status != "accepted"))
        if edge.target_id not in roots and identifier not in changed_edges and not newly_accepted:
            continue
        target = after.get(edge.target_id)
        if target is None or target.status in RETIRED:
            unavailable.append({"decision_id": edge.source_id, "target_id": edge.target_id, "edge_id": identifier,
                                "target_status": target.status if target is not None else "missing"})
            dependent.add(edge.source_id)
    affected = roots | dependent | (conflicts & live)
    scopes = [records[identifier].scope for records in (before, after)
              for identifier in affected & records.keys()]
    return ReviewImpact(sorted(roots), sorted(dependent), sorted(conflicts & live), unavailable, previous, current,
                        sorted({path for scope in scopes for path in scope.paths}),
                        sorted({component for scope in scopes for component in scope.components}))
