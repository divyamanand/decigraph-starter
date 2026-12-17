"""Repository-aware, read-only formal scenarios and graph review candidates."""
from __future__ import annotations

from decigraph.formal_model import DecisionFormalization
from decigraph.formal_repository import read_committed_snapshot, snapshot_from_decisions
from decigraph.formal_solver import CompileError
from decigraph.formal_worker import run_isolated
from decigraph.graph.impact import analyze_impact


def verify_repository(root, ref="HEAD", *, decision_id=None, timeout_ms=5000, directory=".decisions"):
    committed = read_committed_snapshot(root, ref, directory)
    result = run_isolated("verify", committed.snapshot.model_dump_json(),
                          decision_id=decision_id, timeout_ms=timeout_ms)
    return {**result, "provenance": committed.provenance()}


def simulate_repository(root, ref, subject_id, *, operation="change",
                        formalization=None, replacement_id=None,
                        timeout_ms=5000, max_checks=64, directory=".decisions"):
    """Compare whole accepted system against one explicitly hypothetical transition.

    Graph reachability provides review candidates, not a solver search filter.
    Neither acceptance nor deletion nor a supersession edge is written.
    The caller cannot grant hypothetical human approvals or trusted coverage.
    """
    if operation not in ("change", "accept", "remove", "supersede"):
        raise CompileError("unknown formal simulation operation")
    if (operation == "supersede") != (replacement_id is not None):
        raise CompileError("replacement_id is required only for supersede")
    if (operation == "change") != (formalization is not None):
        raise CompileError("formalization is required only for change")
    if formalization is not None:
        formalization = DecisionFormalization.model_validate(formalization)
    committed = read_committed_snapshot(root, ref, directory)
    by_id = {d.id: d for d in committed.decisions}
    if subject_id not in by_id:
        raise CompileError(f"unknown decision: {subject_id}")
    subject = by_id[subject_id]
    if operation == "accept" and subject.status != "proposed":
        raise CompileError("only a proposal can be hypothetically accepted")
    if operation != "accept" and subject.status != "accepted":
        raise CompileError("change, remove and supersede require an accepted subject")
    if replacement_id is not None and replacement_id not in by_id:
        raise CompileError(f"unknown replacement: {replacement_id}")

    impact = analyze_impact(committed.decisions, committed.edges, subject_id,
                            operation="change" if operation == "accept" else operation,
                            replacement_id=replacement_id)
    if impact.simulation_blockers:
        raise CompileError("graph simulation blocked: " + "; ".join(impact.simulation_blockers))
    if operation == "change":
        hypothetical = {subject_id: ("accepted", formalization)}
    elif operation == "accept":
        hypothetical = {subject_id: ("accepted", subject.formalization)}
    elif operation == "remove":
        hypothetical = {subject_id: ("deprecated", subject.formalization)}
    else:
        hypothetical = {identifier: (status, by_id[identifier].formalization)
                        for identifier, status in impact.proposed_status_changes.items()}
        if not hypothetical:
            raise CompileError("no valid supersession transition")
    proposed = snapshot_from_decisions(committed.decisions, hypothetical=hypothetical)
    result = run_isolated("simulate", committed.snapshot.model_dump_json(),
                          proposed_json=proposed.model_dump_json(),
                          timeout_ms=timeout_ms, max_checks=max_checks)
    conflict_ids = {identifier for key in ("new_conflicts", "existing_conflicts", "resolved_conflicts")
                    for core in result[key] for identifier in core["decision_ids"]}
    affected = set(impact.revalidation_required) | set(hypothetical) | conflict_ids
    scopes = [by_id[identifier].scope for identifier in affected]
    graph_report = impact.to_json()
    return {**result, "provenance": committed.provenance(), "graph_impact": graph_report,
            "scenario": {"operation": operation, "subject_id": subject_id,
                         "replacement_id": replacement_id,
                         "hypothetical_statuses": {k: v[0] for k, v in sorted(hypothetical.items())},
                         "authorization_granted": False, "approval_required": True,
                         "scope": "hypothetical formal and lifecycle effect only"},
            "affected_decision_ids": sorted(affected),
            "formal_conflict_decision_ids": sorted(conflict_ids),
            "potentially_affected_paths": sorted(set(impact.potentially_affected_paths) |
                                                 {p for scope in scopes for p in scope.paths}),
            "potentially_affected_components": sorted(set(impact.potentially_affected_components) |
                                                      {c for scope in scopes for c in scope.components}),
            "authoritative": False}
