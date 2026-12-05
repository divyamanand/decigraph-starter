"""Typed return values of the Decision Service."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from decigraph.graph.models import Edge
from decigraph.graph.validation import ValidationIssue
from decigraph.schema import Decision
from decigraph.service.journal import JournalEvent


@dataclass(frozen=True)
class ActionResult:
    """What one write action did. ``event`` is None only when nothing had to change."""

    action: str
    decisions: list[Decision]
    edges: list[Edge]
    removed_edges: list[str]
    event: JournalEvent | None
    warnings: list[ValidationIssue]


@dataclass(frozen=True)
class RelatedDecision:
    """A neighbouring decision, seen from the decision that was asked about."""

    decision: Decision
    edge: Edge
    relation: str
    direction: str  # "outgoing", "incoming" or "undirected"
    label: str      # relation name, or its reverse-query label for incoming edges


@dataclass(frozen=True)
class Participant:
    """Someone who took part in a decision, with every role they played."""

    label: str
    kind: str
    id: str
    name: str | None
    roles: tuple[str, ...]
    first_at: datetime
    last_at: datetime
    actions: int


@dataclass(frozen=True)
class ApplicableDecision:
    """A decision whose scope covers a path, with the pattern that matched."""

    decision: Decision
    matched: str


@dataclass(frozen=True)
class SkippedDecision:
    """A decision a bulk action left alone, and why (the rest of the batch still went through)."""

    reference: str
    title: str
    reason: str
    partners: tuple[dict, ...] = ()      # the decisions it clashes with: {"id", "short_id", "title", "status"} (a bulk accept's conflict hold)


@dataclass(frozen=True)
class BulkSignOff:
    """What a bulk accept/approve did: ``decisions`` were written (one journal event each), ``skipped`` were not."""

    action: str
    decisions: list[Decision]
    skipped: list[SkippedDecision]
    event: JournalEvent | None
    warnings: list[ValidationIssue]
