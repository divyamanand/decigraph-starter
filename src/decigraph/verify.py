"""Integrity checks on decision files against the journal. Pure functions: no Git, no disk.

Journal schema 1.1 records, for every decision file an event wrote, the content hash of
that file (``after_hash``). The newest event that wrote a decision must name the hash the
file has now; anything else means the file was edited by hand or the journal was altered.

Events written before schema 1.1 ("legacy", schema_version 1.0) carry no hashes. They are
never failures: they are skipped and counted as unverified.
"""
from __future__ import annotations

from dataclasses import dataclass

from decigraph.service.journal import JournalEvent, RecordChange


@dataclass(frozen=True)
class Issue:
    code: str
    level: str  # "error" or "warning"
    message: str
    decision_ids: tuple[str, ...] = ()
    path: str | None = None


@dataclass(frozen=True)
class HashedEvent:
    """A journal event together with the content hash of its own file."""
    event: JournalEvent
    file_hash: str

    @property
    def primary(self) -> str | None:
        return self.event.decision_ids[0] if self.event.decision_ids else None

    @property
    def legacy(self) -> bool:
        return self.event.schema_version == "1.0"


def ordered(events: list[HashedEvent]) -> list[HashedEvent]:
    """Oldest first, the order of the event file names (UTC timestamp, then event id)."""
    return sorted(events, key=lambda item: (item.event.timestamp, item.event.event_id))


def decision_change(event: JournalEvent, decision_id: str) -> RecordChange | None:
    return next((c for c in event.changes if c.kind == "decision" and c.record_id == decision_id), None)


def events_changing(events: list[HashedEvent], decision_id: str) -> list[HashedEvent]:
    """Events that wrote this decision's file, oldest first."""
    return [item for item in ordered(events) if decision_change(item.event, decision_id) is not None]


def recorded_hash(events: list[HashedEvent], decision_id: str) -> str | None:
    """The after_hash of the newest event that wrote the decision and recorded one (legacy events have none)."""
    for item in reversed(events_changing(events, decision_id)):
        change = decision_change(item.event, decision_id)
        if change is not None and change.after_hash:
            return change.after_hash
    return None


def check_record(events: list[HashedEvent], decision_id: str, current_hash: str | None) -> str:
    """Compare a decision file with the events that wrote it.

    Returns 'unjournaled' (no event wrote it), 'unverified' (only legacy events, no hash to
    compare), 'ok' or 'mismatch'.
    """
    if not events_changing(events, decision_id):
        return "unjournaled"
    expected = recorded_hash(events, decision_id)
    if expected is None:
        return "unverified"
    return "ok" if expected == current_hash else "mismatch"
