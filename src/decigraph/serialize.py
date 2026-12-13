"""Plain-data (JSON-ready) views of decisions, events and traces."""
from __future__ import annotations

from typing import Any

from decigraph.graph.validation import ValidationIssue
from decigraph.schema import Decision
from decigraph.service.journal import JournalEvent
from decigraph.service.results import ActionResult, Participant, RelatedDecision
from decigraph.trace import UNCOMMITTED, FileTrace, Segment


def brief(decision: Decision) -> dict[str, Any]:
    approval = decision.approval
    return {
        "id": decision.id,
        "short_id": decision.short_id,
        "title": decision.title,
        "status": decision.status,
        "revision": decision.revision,
        "summary": decision.summary,
        "paths": list(decision.scope.paths),
        "components": list(decision.scope.components),
        "tags": list(decision.scope.tags),
        "proposed_by": decision.proposed_by,
        "decided_by": decision.decided_by,
        "decided_at": decision.decided_at.isoformat() if decision.decided_at else None,
        "approvals": len(decision.approvals),
        "needs_human_confirmation": bool(
            decision.status == "accepted" and approval and approval.mode == "agent" and not approval.confirmed_by),
        "updated_at": decision.updated_at.isoformat(),
    }


def full(decision: Decision) -> dict[str, Any]:
    data = decision.model_dump(mode="json")
    data["short_id"] = decision.short_id
    return data


def issue(item: ValidationIssue) -> dict[str, Any]:
    return {"code": item.code, "severity": item.severity, "message": item.message,
            "decision_ids": list(item.decision_ids), "edge_id": item.edge_id,
            "cycle_path": list(item.cycle_path), **({"cycle_edge_ids": list(item.cycle_edge_ids)} if item.cycle_edge_ids else {})}


def event(item: JournalEvent) -> dict[str, Any]:
    return {
        "event_id": item.event_id,
        "at": item.timestamp.isoformat(),
        "action": item.action,
        "actor": item.actor.label(),
        "actor_kind": item.actor.kind,
        "actor_name": item.actor.name,
        "on_behalf_of": item.actor.on_behalf_of,
        "note": item.note,
        "decision_ids": list(item.decision_ids),
        "changes": [change.model_dump(mode="json") for change in item.changes],
    }


def participant(item: Participant) -> dict[str, Any]:
    return {"label": item.label, "kind": item.kind, "id": item.id, "name": item.name,
            "roles": list(item.roles), "first_at": item.first_at.isoformat(),
            "last_at": item.last_at.isoformat(), "actions": item.actions}


def related(item: RelatedDecision) -> dict[str, Any]:
    return {"relation": item.relation, "label": item.label, "direction": item.direction,
            "note": item.edge.note, "decision": brief(item.decision)}


def result(item: ActionResult) -> dict[str, Any]:
    return {
        "action": item.action,
        "changed": item.event is not None,
        "decisions": [brief(decision) for decision in item.decisions],
        "edges": [{"edge_id": edge.edge_id, "source_id": edge.source_id, "relation": edge.relation.value,
                   "target_id": edge.target_id} for edge in item.edges],
        "removed_edges": list(item.removed_edges),
        "warnings": [issue(warning) for warning in item.warnings],
    }


def segment(item: Segment, trace: FileTrace) -> dict[str, Any]:
    return {
        "start": item.start, "end": item.end,
        "commit": None if item.commit == UNCOMMITTED else item.commit,
        "author": item.author, "email": item.email, "date": item.date, "summary": item.summary,
        "decisions": [brief(trace.decisions[identifier]) for identifier in item.decision_ids],
        "unresolved": list(item.unresolved),
    }


def file_trace(trace: FileTrace) -> dict[str, Any]:
    return {
        "path": trace.path,
        "tracked": trace.tracked,
        "file_decisions": [{**brief(item.decision), "matched": item.matched} for item in trace.file_decisions],
        "segments": [segment(item, trace) for item in trace.segments if item.decision_ids or item.unresolved],
    }


def line_trace(trace: FileTrace, line: int) -> dict[str, Any]:
    found = trace.at_line(line)
    return {
        "path": trace.path,
        "line": line,
        "tracked": trace.tracked,
        "commit": segment(found, trace) if found else None,
        "line_decisions": [brief(trace.decisions[identifier]) for identifier in found.decision_ids] if found else [],
        "file_decisions": [{**brief(item.decision), "matched": item.matched} for item in trace.file_decisions],
    }
