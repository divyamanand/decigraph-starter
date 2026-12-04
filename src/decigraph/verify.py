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


def check_chain(base_events: list[HashedEvent], new_events: list[HashedEvent]) -> list[Issue]:
    """The new events must extend each decision's chain from the base side's last event, in order.

    Each event's ``prev_hash`` is the file hash of the previous event of its primary decision
    (``decision_ids[0]``; an event naming several decisions chains only under the first, a known gap).
    ``base_events`` is what was already there; for a whole-history check pass [] and all events.

    Issues: ``chain_broken`` (error) for an insert, a reorder, a missing link or a rewrite, and
    ``chain_forked`` (warning) when an event branches off the same earlier event as another one,
    which is what merging two branches that both added events to one decision looks like.
    Legacy (schema 1.0) events carry no chain; the event after one links to its file.
    """
    issues: list[Issue] = []
    base_by_primary: dict[str, list[HashedEvent]] = {}
    for item in ordered(base_events):
        if item.primary:
            base_by_primary.setdefault(item.primary, []).append(item)
    new_by_primary: dict[str, list[HashedEvent]] = {}
    for item in ordered(new_events):
        if item.primary:
            new_by_primary.setdefault(item.primary, []).append(item)
    for primary, group in new_by_primary.items():
        base = base_by_primary.get(primary, [])
        expected = base[-1].file_hash if base else None
        known = {item.file_hash for item in base}
        prevs = {item.event.prev_hash for item in base if item.event.prev_hash}
        for item in group:
            prev, name = item.event.prev_hash, item.event.event_id
            if item.legacy or prev == expected:
                pass
            elif prev is not None and prev in prevs and prev in known:
                issues.append(Issue(
                    "chain_forked", "warning",
                    f"Journal event {name} ({item.event.action}) branches off the same earlier event as another "
                    "event of this decision. That is normal after merging two branches that both changed it.",
                    (primary,)))
            else:
                detail = ("its prev_hash does not match the previous event of this decision" if prev
                          else "it claims to be the first event of this decision, but earlier events exist" if expected
                          else "it has no prev_hash")
                issues.append(Issue(
                    "chain_broken", "error",
                    f"Journal event {name} ({item.event.action}) breaks this decision's journal chain: {detail}. "
                    "An event was inserted, reordered, removed or hand-written.", (primary,)))
            if prev:
                prevs.add(prev)
            known.add(item.file_hash)
            expected = item.file_hash
    return issues
