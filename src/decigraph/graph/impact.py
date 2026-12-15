"""Read-only impact analysis over canonical decision and edge records."""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, asdict
from typing import TYPE_CHECKING, Literal

from decigraph.graph.engine import dependency_order, relationship_projection
from decigraph.graph.lifecycle import SupersessionPlan, plan_supersession
from decigraph.paths import may_overlap

if TYPE_CHECKING:
    import networkx as nx
    from decigraph.graph.models import Edge
    from decigraph.schema import Decision, Scope

Operation = Literal["change", "remove", "supersede"]
ACTIVE = frozenset({"accepted", "proposed"})


@dataclass(frozen=True)
class ImpactReport:
    subject_id: str
    operation: Operation
    replacement_id: str | None
    directly_affected: list[str]
    transitively_affected: list[str]
    upstream_dependencies: list[str]
    downstream_dependents: list[str]
    proposed_upstream_dependencies: list[str]
    proposed_downstream_dependents: list[str]
    dependency_next_hop: dict[str, str]
    upstream_previous_hop: dict[str, str]
    proposed_dependency_next_hop: dict[str, str]
    proposed_upstream_previous_hop: dict[str, str]
    relationship_context: dict[str, list[str]]
    scope_candidates: list[str]
    revalidation_required: list[str]
    invalidated_explicit_requirements: list[dict[str, str]]
    no_identified_impact: list[str]
    potentially_affected_paths: list[str]
    potentially_affected_components: list[str]
    simulation_issues: list[str]
    statuses: dict[str, str]
    proposed_status_changes: dict[str, str | None]
    supersession: SupersessionPlan | None
    simulation_blockers: list[str]
    simulation_cycle_targets: list[str]
    dependency_order_before: list[str] | None
    dependency_order_after: list[str] | None

    def to_json(self) -> dict:
        return asdict(self)

    def dependency_path(self, decision_id: str, *, upstream: bool = False,
                        proposed: bool = False) -> list[str] | None:
        """One shortest witness in declared depends_on direction; no quadratic path materialization."""
        if upstream:
            hops = self.proposed_upstream_previous_hop if proposed else self.upstream_previous_hop
        else:
            hops = self.proposed_dependency_next_hop if proposed else self.dependency_next_hop
        if decision_id == self.subject_id:
            return [decision_id] if not (proposed and self.operation == "remove") else None
        if decision_id not in hops:
            return None
        path = [decision_id]
        while path[-1] != self.subject_id:
            path.append(hops[path[-1]])
        return path[::-1] if upstream else path


    def simulation_cycle_path(self, target: str) -> list[str] | None:
        """Expand one blocked candidate's witness from the shared reverse BFS tree."""
        if target not in self.simulation_cycle_targets:
            return None
        return [self.subject_id, *self.dependency_path(target)]


def _witnesses(graph: nx.DiGraph, subject: str, *, reverse: bool = False) -> dict[str, str]:
    if subject not in graph:
        return {}
    import networkx as nx

    view = graph.reverse(copy=False) if reverse else graph
    return dict(sorted(nx.bfs_predecessors(view, subject, sort_neighbors=sorted)))


def _overlap(first: Scope, second: Scope) -> bool:
    return bool({item.lower() for item in first.components} & {item.lower() for item in second.components}) or any(
        may_overlap(left, right) for left in first.paths for right in second.paths
    )


def analyze_impact(decisions: Iterable[Decision], edges: Iterable[Edge], subject_id: str, *,
                   operation: Operation = "change", replacement_id: str | None = None,
                   proposed_scope: Scope | None = None,
                   proposed_dependencies: Iterable[str] | None = None) -> ImpactReport:
    """Simulate one subject change. Reachability identifies review candidates, never contradictions."""
    if operation not in ("change", "remove", "supersede"):
        raise ValueError(f"Unknown impact operation: {operation}")
    if (operation == "supersede") != (replacement_id is not None):
        raise ValueError("A replacement is required only for supersede")
    if operation != "change" and (proposed_scope is not None or proposed_dependencies is not None):
        raise ValueError("Proposed scope and dependencies are only supported for change")
    records = list(decisions)
    by_id = {decision.id: decision for decision in records}
    if len(by_id) != len(records):
        raise ValueError("Duplicate decision IDs; validate the graph before impact analysis")
    if subject_id not in by_id:
        raise ValueError(f"Unknown decision: {subject_id}")
    if replacement_id is not None and (replacement_id not in by_id or replacement_id == subject_id):
        raise ValueError("Replacement must be a different existing decision")
    relations: dict[str, list[Edge]] = {}
    seen = set()
    for edge in edges:
        if edge.source_id not in by_id or edge.target_id not in by_id:
            raise ValueError(f"Dangling edge {edge.edge_id}; validate the graph before impact analysis")
        if edge.edge_id in seen:
            raise ValueError(f"Duplicate edge {edge.edge_id}; validate the graph before impact analysis")
        seen.add(edge.edge_id)
        relation = getattr(edge.relation, "value", edge.relation)
        relations.setdefault(relation, []).append(edge)

    dependency_edges = relations.get("depends_on", [])
    graph = relationship_projection(by_id, ((e.source_id, e.target_id) for e in dependency_edges), directed=True)
    downstream = _witnesses(graph, subject_id, reverse=True)
    upstream = _witnesses(graph, subject_id)
    proposed = graph.copy()
    issues = []
    blockers = []
    cycle_targets = []
    plan = None
    proposed_status_changes: dict[str, str | None] = {}
    if operation == "remove":
        proposed.remove_node(subject_id)
        proposed_status_changes[subject_id] = None
        issues.append("Removal is a hypothetical deletion, not authorization to remove a decision record.")
    elif operation == "supersede":
        supersession = relationship_projection(by_id, ((e.source_id, e.target_id)
                                             for e in relations.get("supersedes", [])), directed=True)
        plan = plan_supersession(subject_id, replacement_id,
                                 {identifier: record.status for identifier, record in by_id.items()},
                                 graph, supersession)
        proposed_status_changes.update(plan.status_changes)
        blockers.extend(plan.blockers)
        issues.extend(plan.blockers)
        issues.extend(plan.notes)
    elif proposed_dependencies is not None:
        wanted = set(proposed_dependencies)
        if subject_id in wanted or not wanted <= by_id.keys():
            raise ValueError("Proposed dependencies must be existing decisions other than the subject")
        prior = set(graph.successors(subject_id))
        proposed.remove_edges_from((subject_id, target) for target in prior - wanted)
        for target in sorted(wanted - prior):
            if by_id[target].status not in ACTIVE:
                issues.append(f"Proposed dependency {target} is {by_id[target].status}; revalidate this requirement.")
            # Only outgoing edges of the subject change. A path ending at the
            # subject for the first time cannot use those edges. Reuse its BFS.
            if target in downstream:
                cycle_targets.append(target)
                message = f"Proposed dependency would create a cycle: {subject_id} -> {target}; expand its witness on demand."
                blockers.append(message)
                issues.append(message)
            proposed.add_edge(subject_id, target)

    next_downstream = _witnesses(proposed, subject_id, reverse=True)
    next_upstream = _witnesses(proposed, subject_id)
    direct = set(graph.predecessors(subject_id))
    if subject_id in proposed:
        direct.update(proposed.predecessors(subject_id))
    direct.discard(subject_id)
    downstream_ids = set(downstream) | set(next_downstream)
    affected = direct | downstream_ids
    context: dict[str, list[str]] = {}
    for relation in ("conflicts_with", "related_to", "supersedes"):
        neighbors = {e.target_id if e.source_id == subject_id else e.source_id
                     for e in relations.get(relation, []) if subject_id in (e.source_id, e.target_id)}
        neighbors.discard(subject_id)
        if relation == "supersedes" and replacement_id:
            neighbors.add(replacement_id)
        context[relation] = sorted(neighbors)
    scopes = [by_id[subject_id].scope]
    if proposed_scope is not None:
        scopes.append(proposed_scope)
    if replacement_id is not None:
        scopes.append(by_id[replacement_id].scope)
    scope_candidates = {identifier for identifier, record in by_id.items() if identifier != subject_id
                        and record.status in ACTIVE and any(_overlap(scope, record.scope) for scope in scopes)}
    revalidation = affected | set(context["conflicts_with"]) | scope_candidates
    replacement_context = set()
    if replacement_id:
        revalidation.add(replacement_id)
    if plan:
        replacement_context.update(plan.replacement_upstream)
        replacement_context.update(plan.replacement_downstream)
        revalidation.update(plan.replacement_downstream)
        # Conditional acceptance changes the replacement's lifecycle as well.
        # Conflict endpoints are review candidates, never dependency roots.
        if replacement_id in plan.status_changes:
            # As in PR impact, acceptance rechecks existing direct prerequisites.
            for target in sorted(graph.successors(replacement_id)):
                status = by_id[target].status
                if status not in ACTIVE:
                    issues.append(f"Replacement dependency {target} is {status}; revalidate this requirement.")
            replacement_conflicts = {e.target_id if e.source_id == replacement_id else e.source_id
                                     for e in relations.get("conflicts_with", [])
                                     if replacement_id in (e.source_id, e.target_id)}
            context["replacement_conflicts_with"] = sorted(replacement_conflicts)
            revalidation.update(replacement_conflicts)
    revalidation = {identifier for identifier in revalidation if identifier != subject_id and by_id[identifier].status in ACTIVE}
    invalidated = [{"decision_id": edge.source_id, "edge_id": edge.edge_id,
                    "requirement": "depends_on", "missing_target": subject_id}
                   for edge in dependency_edges if operation == "remove" and edge.target_id == subject_id
                   and edge.source_id != subject_id and by_id[edge.source_id].status in ACTIVE]
    invalidated.sort(key=lambda item: (item["decision_id"], item["edge_id"]))
    identified = affected | set(upstream) | set(next_upstream) | set().union(*context.values()) | scope_candidates | replacement_context | revalidation | {subject_id}
    impact_scopes = scopes + [by_id[identifier].scope for identifier in affected | revalidation]
    return ImpactReport(
        subject_id=subject_id, operation=operation, replacement_id=replacement_id,
        directly_affected=sorted(direct), transitively_affected=sorted(affected - direct),
        upstream_dependencies=sorted(upstream), downstream_dependents=sorted(downstream),
        proposed_upstream_dependencies=sorted(next_upstream), proposed_downstream_dependents=sorted(next_downstream),
        dependency_next_hop=downstream, upstream_previous_hop=upstream,
        proposed_dependency_next_hop=next_downstream, proposed_upstream_previous_hop=next_upstream,
        relationship_context=context, scope_candidates=sorted(scope_candidates),
        revalidation_required=sorted(revalidation), invalidated_explicit_requirements=invalidated,
        no_identified_impact=sorted(set(by_id) - identified),
        potentially_affected_paths=sorted({p for scope in impact_scopes for p in scope.paths}),
        potentially_affected_components=sorted({c for scope in impact_scopes for c in scope.components}),
        simulation_issues=issues,
        proposed_status_changes=proposed_status_changes,
        supersession=plan,
        simulation_blockers=blockers, simulation_cycle_targets=cycle_targets,
        dependency_order_before=dependency_order(graph, subject_id),
        dependency_order_after=dependency_order(proposed, subject_id),
        statuses={identifier: getattr(by_id[identifier].status, "value", by_id[identifier].status)
                  for identifier in sorted(identified)},
    )
