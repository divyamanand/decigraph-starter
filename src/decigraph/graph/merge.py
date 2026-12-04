"""Merge-level graph validation and conservative semantic review findings."""
from __future__ import annotations
from dataclasses import dataclass, field
from decigraph.graph.models import Edge
from decigraph.graph.relationships import RelationType
from decigraph.graph.validation import GraphValidator, ValidationIssue, ValidationReport
from decigraph.schema import Decision

@dataclass
class MergeAnalysis:
    validation: ValidationReport
    findings: list[ValidationIssue] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        return self.validation.is_valid

class MergeAnalyzer:
    def __init__(self, validator: GraphValidator | None = None) -> None:
        self.validator = validator or GraphValidator()

    def analyze(self, decisions: list[Decision], edges: list[Edge], *,
                overlaps: bool | set[str] | frozenset[str] = True) -> MergeAnalysis:
        """Validate, then look for explicit conflicts and overlapping scopes.

        ``overlaps`` limits the ``accepted_scope_overlap`` findings (the only part that can grow with the
        square of the number of decisions): True for all of them, False for none, or a set of decision ids
        to get only the pairs that involve one of those decisions.
        """
        validation = self.validator.validate(decisions, edges)
        by_id = {decision.id: decision for decision in decisions}
        findings: list[ValidationIssue] = []

        # Explicit conflict edges between accepted decisions require human review.
        for edge in edges:
            if edge.relation != RelationType.CONFLICTS_WITH:
                continue
            left, right = by_id.get(edge.source_id), by_id.get(edge.target_id)
            if left and right and (left.status.value if hasattr(left.status, "value") else str(left.status)) == "accepted" and (right.status.value if hasattr(right.status, "value") else str(right.status)) == "accepted":
                findings.append(ValidationIssue(
                    "accepted_decisions_conflict", "warning",
                    f"Accepted decisions '{left.title}' and '{right.title}' are explicitly marked as conflicting",
                    (left.id, right.id), edge.edge_id,
                ))

        # Overlapping scope is a review signal, not proof of contradiction.
        accepted = sorted((d for d in decisions if (d.status.value if hasattr(d.status, "value") else str(d.status)) == "accepted"), key=lambda d: d.id)
        wanted = None if overlaps is True else (frozenset() if overlaps is False else frozenset(overlaps))
        for left_index, right_index in self._candidate_pairs(accepted, wanted):
            left, right = accepted[left_index], accepted[right_index]
            shared_components = sorted(set(left.scope.components) & set(right.scope.components))
            shared_paths = sorted(self._overlapping_paths(left.scope.paths, right.scope.paths))
            if shared_components or shared_paths:
                details = []
                if shared_components: details.append("components: " + ", ".join(shared_components))
                if shared_paths: details.append("paths: " + ", ".join(shared_paths))
                findings.append(ValidationIssue(
                    "accepted_scope_overlap", "warning",
                    f"Accepted decisions '{left.title}' and '{right.title}' overlap in " + "; ".join(details) + ". Review for possible inconsistency; overlap alone is not proof of conflict.",
                    (left.id, right.id),
                ))
        findings.sort(key=lambda item: (item.code, item.decision_ids))
        return MergeAnalysis(validation=validation, findings=findings)

    @staticmethod
    def _candidate_pairs(accepted: list[Decision], wanted: frozenset[str] | None):
        """Index pairs (i < j) that can possibly overlap: they share a component, or one path equals or sits under the other.

        A superset of the overlapping pairs found by comparing every pair, produced from indexes instead of N*N
        comparisons. ``wanted`` keeps only pairs involving one of those decision ids (None: all pairs).
        """
        if wanted is not None and not wanted:
            return []
        by_component: dict[str, list[int]] = {}
        by_path: dict[str, list[int]] = {}          # path (trailing "/" removed) -> decisions
        under: dict[str, list[int]] = {}            # folder -> decisions with a path strictly below it
        for index, decision in enumerate(accepted):
            for component in set(decision.scope.components):
                by_component.setdefault(component, []).append(index)
            for path in {p.rstrip("/") for p in decision.scope.paths}:
                by_path.setdefault(path, []).append(index)
                for cut, char in enumerate(path):
                    if char == "/":
                        under.setdefault(path[:cut], []).append(index)
        pairs: set[tuple[int, int]] = set()
        def add(group: list[int], others: list[int]) -> None:
            for one in group:
                for two in others:
                    if one != two:
                        pairs.add((one, two) if one < two else (two, one))
        keep = None if wanted is None else {i for i, d in enumerate(accepted) if d.id in wanted}
        def add_limited(group: list[int], others: list[int]) -> None:
            if keep is None:
                add(group, others)
            else:
                add([i for i in group if i in keep], others)
                add(group, [i for i in others if i in keep])
        for group in by_component.values():
            add_limited(group, group)
        for path, group in by_path.items():
            add_limited(group, group)
            add_limited(group, under.get(path, []))
        return sorted(pairs)

    @staticmethod
    def _overlapping_paths(left_paths: list[str], right_paths: list[str]) -> set[str]:
        overlaps: set[str] = set()
        for left in left_paths:
            a = left.rstrip("/")
            for right in right_paths:
                b = right.rstrip("/")
                if a == b:
                    overlaps.add(a)
                elif a.startswith(b + "/"):
                    overlaps.add(b)
                elif b.startswith(a + "/"):
                    overlaps.add(a)
        return overlaps
