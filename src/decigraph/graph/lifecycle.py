"""Domain-only supersession simulation; no fabricated approvals or record writes."""
from __future__ import annotations

from dataclasses import dataclass

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import networkx as nx


@dataclass(frozen=True)
class SupersessionPlan:
    blockers: tuple[str, ...]
    notes: tuple[str, ...]
    status_changes: dict[str, str]
    relationship: dict[str, str] | None
    approval_required: bool
    dependency_revalidations: list[dict]
    replacement_upstream: list[str]
    replacement_downstream: list[str]


def plan_supersession(subject: str, replacement: str, statuses: dict[str, str],
                      dependencies: nx.DiGraph, supersession: nx.DiGraph) -> SupersessionPlan:
    """Project a lifecycle transition conditional on governance; never auto-rewire dependencies."""
    import networkx as nx

    blockers = []
    notes = ["Supersession retains historical records and existing dependency edges; migration requires review."]
    if statuses[subject] != "accepted":
        blockers.append("Only an accepted decision can be superseded.")
    if statuses[replacement] not in ("accepted", "proposed"):
        blockers.append("Replacement must be accepted or a proposal eligible for future approval.")
    approval_required = statuses[replacement] == "proposed"
    if approval_required:
        notes.append("Replacement acceptance is hypothetical and requires the applicable approvals; none are granted here.")
    if nx.has_path(supersession, subject, replacement):
        blockers.append("Supersession would create a cycle: " + " -> ".join(
            [replacement, *nx.shortest_path(supersession, subject, replacement)]))
    replacement_upstream = set(nx.descendants(dependencies, replacement))
    replacement_downstream = set(nx.ancestors(dependencies, replacement))
    if subject in replacement_upstream:
        notes.append("Replacement depends on the decision being superseded, directly or transitively; revalidate that dependency.")
    reviews = []
    for consumer in sorted(dependencies.predecessors(subject)):
        if consumer == subject or statuses[consumer] not in ("accepted", "proposed"):
            continue
        reviews.append({"decision_id": consumer, "old_target": subject, "candidate_target": replacement,
                        "automatic_rewire": False,
                        "rewire_would_cycle": consumer == replacement or consumer in replacement_upstream})
    changes = {} if blockers else {subject: "superseded", **({replacement: "accepted"} if approval_required else {})}
    relationship = None if blockers else {"source_id": replacement, "relation": "supersedes", "target_id": subject}
    return SupersessionPlan(tuple(blockers), tuple(notes), changes, relationship, approval_required, reviews,
                            sorted(replacement_upstream), sorted(replacement_downstream))
