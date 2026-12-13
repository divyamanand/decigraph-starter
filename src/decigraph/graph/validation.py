"""Structural and cycle validation for DeciGraph relationship graphs."""
from __future__ import annotations
from dataclasses import dataclass, field
from decigraph.graph.engine import closing_cycle_path, cyclic_components, relationship_projection
from decigraph.graph.models import Edge
from decigraph.graph.relationships import RELATIONSHIP_REGISTRY, RelationType, relationship_spec
from decigraph.schema import Decision

@dataclass(frozen=True)
class ValidationIssue:
    code: str
    severity: str
    message: str
    decision_ids: tuple[str, ...] = ()
    edge_id: str | None = None
    cycle_path: tuple[str, ...] = ()
    cycle_edge_ids: tuple[str, ...] = ()

@dataclass
class ValidationReport:
    issues: list[ValidationIssue] = field(default_factory=list)

    @property
    def errors(self) -> list[ValidationIssue]:
        return [issue for issue in self.issues if issue.severity == "error"]

    @property
    def warnings(self) -> list[ValidationIssue]:
        return [issue for issue in self.issues if issue.severity == "warning"]

    @property
    def is_valid(self) -> bool:
        return not self.errors

    def new_errors_since(self, previous: ValidationReport) -> list[ValidationIssue]:
        """Compare cyclic edge identities, not the choice of witness or component membership."""
        old_cyclic_edges = {(issue.code, edge_id) for issue in previous.errors for edge_id in issue.cycle_edge_ids}
        old_other_errors = {(issue.code, issue.decision_ids, issue.edge_id)
                            for issue in previous.errors if not issue.cycle_edge_ids}
        return [issue for issue in self.errors
                if (any((issue.code, edge_id) not in old_cyclic_edges for edge_id in issue.cycle_edge_ids)
                    if issue.cycle_edge_ids
                    else (issue.code, issue.decision_ids, issue.edge_id) not in old_other_errors)]


class GraphValidator:
    """Validate references, canonical IDs, lifecycle consistency and DAG rules."""

    def validate(self, decisions: list[Decision], edges: list[Edge], *, known_ids=None) -> ValidationReport:
        """``known_ids``: every decision id that exists, when ``decisions`` is only part of the graph."""
        report = ValidationReport()
        decision_by_id: dict[str, Decision] = {}
        for decision in decisions:
            if decision.id in decision_by_id:
                report.issues.append(ValidationIssue("duplicate_decision_id", "error", f"Duplicate decision ID {decision.id}", (decision.id,)))
            decision_by_id[decision.id] = decision

        seen_edge_ids: set[str] = set()
        seen_relationships: set[tuple[str, str, str]] = set()
        incoming_supersedes: set[str] = set()
        for edge in edges:
            if edge.edge_id in seen_edge_ids:
                report.issues.append(ValidationIssue("duplicate_edge_id", "error", f"Duplicate edge ID {edge.edge_id}", (edge.source_id, edge.target_id), edge.edge_id))
            seen_edge_ids.add(edge.edge_id)
            exists = decision_by_id if known_ids is None else known_ids
            if edge.source_id not in exists or edge.target_id not in exists:
                missing = [node for node in (edge.source_id, edge.target_id) if node not in exists]
                report.issues.append(ValidationIssue("dangling_edge", "error", f"Edge {edge.edge_id} references missing decision(s): {', '.join(missing)}", tuple(missing), edge.edge_id))
                continue
            spec = relationship_spec(edge.relation)
            left, right = edge.source_id, edge.target_id
            if spec.directionality == "undirected" and right < left:
                report.issues.append(ValidationIssue("noncanonical_undirected_edge", "error", f"Undirected edge {edge.edge_id} has noncanonical endpoint order", (left, right), edge.edge_id))
            key = (edge.relation.value, left, right)
            if key in seen_relationships:
                report.issues.append(ValidationIssue("duplicate_relationship", "error", f"Duplicate relationship {left} {edge.relation.value} {right}", (left, right), edge.edge_id))
            seen_relationships.add(key)
            if edge.relation == RelationType.SUPERSEDES:
                incoming_supersedes.add(edge.target_id)

        for decision in decisions:
            if (decision.status.value if hasattr(decision.status, "value") else str(decision.status)) == "superseded" and decision.id not in incoming_supersedes:
                report.issues.append(ValidationIssue("missing_superseding_edge", "error", f"Decision {decision.id} is marked superseded but has no incoming supersedes edge", (decision.id,)))

        # Agent-accepted decisions stay flagged until a human confirms them.
        for decision in decisions:
            approval = decision.approval
            if decision.status == "accepted" and approval is not None and approval.mode == "agent" and approval.confirmed_by is None:
                report.issues.append(ValidationIssue("unconfirmed_agent_decision", "warning", f"Decision '{decision.title}' was accepted by an agent and has not been confirmed by a human", (decision.id,)))

        # Run cycle checks separately for each relationship type whose registry
        # explicitly requires a DAG. Historical and dependency graphs are distinct.
        for relation, spec in RELATIONSHIP_REGISTRY.items():
            if not spec.must_be_acyclic:
                continue
            by_pair = {(edge.source_id, edge.target_id): edge.edge_id for edge in edges if edge.relation == relation}
            graph = relationship_projection(decision_by_id if known_ids is None else known_ids,
                                            by_pair, directed=True)
            for members, pairs, witness in cyclic_components(graph):
                report.issues.append(ValidationIssue(
                    code=f"{relation.value}_cycle",
                    severity="error",
                    message=f"A cycle exists in the {relation.value} relationship graph",
                    decision_ids=members,
                    cycle_path=witness,
                    cycle_edge_ids=tuple(sorted(by_pair[pair] for pair in pairs)),
                ))

        # Keep deterministic output for tests and CI logs.
        report.issues.sort(key=lambda item: (item.severity, item.code, item.edge_id or "", item.decision_ids))
        return report

    def would_create_cycle(self, existing_edges: list[Edge], candidate: Edge) -> list[str] | None:
        """Return the resulting cycle path if candidate would create one."""
        if not relationship_spec(candidate.relation).must_be_acyclic:
            return None
        graph = relationship_projection(
            (candidate.source_id, candidate.target_id),
            ((edge.source_id, edge.target_id) for edge in existing_edges if edge.relation == candidate.relation),
            directed=True,
        )
        return closing_cycle_path(graph, candidate.source_id, candidate.target_id)
