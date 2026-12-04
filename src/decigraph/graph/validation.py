"""Structural and cycle validation for DeciGraph relationship graphs."""
from __future__ import annotations
from dataclasses import dataclass, field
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
            cycle = self._find_directed_cycle(decisions, edges, relation)
            if cycle:
                report.issues.append(ValidationIssue(
                    code=f"{relation.value}_cycle",
                    severity="error",
                    message=f"A cycle exists in the {relation.value} relationship graph",
                    decision_ids=tuple(cycle[:-1]),
                    cycle_path=tuple(cycle),
                ))

        # Keep deterministic output for tests and CI logs.
        report.issues.sort(key=lambda item: (item.severity, item.code, item.edge_id or "", item.decision_ids))
        return report

    @staticmethod
    def _find_directed_cycle(decisions: list[Decision], edges: list[Edge], relation: RelationType) -> list[str] | None:
        adjacency: dict[str, list[str]] = {decision.id: [] for decision in decisions}
        for edge in edges:
            if edge.relation == relation:
                adjacency.setdefault(edge.source_id, []).append(edge.target_id)
        for values in adjacency.values():
            values.sort()

        # Iterative DFS avoids recursion-depth failures on large repositories.
        state: dict[str, int] = {}  # 0/unseen, 1/active, 2/finished
        parent: dict[str, str] = {}
        for start in sorted(adjacency):
            if state.get(start, 0):
                continue
            state[start] = 1
            stack: list[tuple[str, int]] = [(start, 0)]
            while stack:
                node, index = stack[-1]
                neighbors = adjacency.get(node, [])
                if index >= len(neighbors):
                    state[node] = 2
                    stack.pop()
                    continue
                neighbor = neighbors[index]
                stack[-1] = (node, index + 1)
                neighbor_state = state.get(neighbor, 0)
                if neighbor_state == 0:
                    parent[neighbor] = node
                    state[neighbor] = 1
                    stack.append((neighbor, 0))
                elif neighbor_state == 1:
                    # Reconstruct active ancestor -> ... -> node -> ancestor.
                    reverse_path = [node]
                    while reverse_path[-1] != neighbor:
                        reverse_path.append(parent[reverse_path[-1]])
                    path = list(reversed(reverse_path))
                    path.append(neighbor)
                    return path
        return None

    def would_create_cycle(self, existing_edges: list[Edge], candidate: Edge) -> list[str] | None:
        """Return the resulting cycle path if candidate would create one."""
        spec = relationship_spec(candidate.relation)
        if not spec.must_be_acyclic:
            return None
        # Adding source -> target closes a cycle exactly when target reaches source.
        adjacency: dict[str, list[str]] = {}
        for edge in existing_edges:
            if edge.relation == candidate.relation:
                adjacency.setdefault(edge.source_id, []).append(edge.target_id)
        stack = [(candidate.target_id, [candidate.target_id])]
        visited: set[str] = set()
        while stack:
            node, path = stack.pop()
            if node == candidate.source_id:
                return [candidate.source_id] + path
            if node in visited:
                continue
            visited.add(node)
            for neighbor in sorted(adjacency.get(node, []), reverse=True):
                if neighbor not in visited:
                    stack.append((neighbor, path + [neighbor]))
        if candidate.source_id == candidate.target_id:
            return [candidate.source_id, candidate.source_id]
        return None
