"""Integrity checks on decision files against the journal. Pure functions: no Git, no disk.

Journal schema 1.1 records, for every decision file an event wrote, the content hash of
that file (``after_hash``). The newest event that wrote a decision must name the hash the
file has now; anything else means the file was edited by hand or the journal was altered.

Events written before schema 1.1 ("legacy", schema_version 1.0) carry no hashes. They are
never failures: they are skipped and counted as unverified.
"""
from __future__ import annotations

from dataclasses import dataclass, field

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


def changes_index(events: list[HashedEvent]) -> dict[str, list[HashedEvent]]:
    """decision id -> the events that wrote its file, oldest first: ``events_changing`` for every decision in one pass."""
    index: dict[str, list[HashedEvent]] = {}
    for item in ordered(events):
        for decision_id in dict.fromkeys(c.record_id for c in item.event.changes if c.kind == "decision"):
            index.setdefault(decision_id, []).append(item)
    return index


def recorded_hash(events: list[HashedEvent], decision_id: str, index: dict[str, list[HashedEvent]] | None = None) -> str | None:
    """The after_hash of the newest event that wrote the decision and recorded one (legacy events have none)."""
    writers = index.get(decision_id, []) if index is not None else events_changing(events, decision_id)
    for item in reversed(writers):
        change = decision_change(item.event, decision_id)
        if change is not None and change.after_hash:
            return change.after_hash
    return None


def check_record(events: list[HashedEvent], decision_id: str, current_hash: str | None,
                 index: dict[str, list[HashedEvent]] | None = None) -> str:
    """Compare a decision file with the events that wrote it.

    Returns 'unjournaled' (no event wrote it), 'unverified' (only legacy events, no hash to
    compare), 'ok' or 'mismatch'.
    """
    if not (index.get(decision_id) if index is not None else events_changing(events, decision_id)):
        return "unjournaled"
    expected = recorded_hash(events, decision_id, index)
    if expected is None:
        return "unverified"
    return "ok" if expected == current_hash else "mismatch"


def check_chain(base_events: list[HashedEvent], new_events: list[HashedEvent]) -> list[Issue]:
    """The new events must extend each decision's chain from the base side's last event, in order.

    Each event's ``prev_hash`` is the file hash of the previous event of its primary decision
    (``decision_ids[0]``; an event naming several decisions chains only under the first, a known gap).
    ``base_events`` is what was already there; for a whole-history check pass [] and all events.

    Issues: ``chain_broken`` (error) for an insert, a reorder, a missing link or a rewrite, and
    ``chain_forked`` (info) when an event branches off the same earlier event as another one,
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
        # A fork that a later ``relink`` event joined (decigraph repair) is settled: it is not reported again.
        relinked_at = max((item.event.timestamp for item in group if item.event.action == RELINK), default=None)
        base = base_by_primary.get(primary, [])
        expected = base[-1].file_hash if base else None
        known = {item.file_hash for item in base}
        prevs = {item.event.prev_hash for item in base if item.event.prev_hash}
        for item in group:
            prev, name = item.event.prev_hash, item.event.event_id
            if item.legacy or prev == expected:
                pass
            elif prev is not None and prev in prevs and prev in known:
                if relinked_at is None or relinked_at <= item.event.timestamp:
                    issues.append(Issue(
                        "chain_forked", "info",
                        f"Journal event {name} ({item.event.action}) branches off the same earlier event as another "
                        "event of this decision. That is normal after merging two branches that both changed it; "
                        "`decigraph repair` re-links it if the merged file no longer matches the newest event, "
                        "and `decigraph repair --acknowledge` records that the merge is settled.",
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


RELINK = "relink"


def check_relinks(events: list[HashedEvent], only: set[str] | None = None) -> list[Issue]:
    """A ``relink`` event (written by ``decigraph repair``) is only valid on a decision whose chain really forked.

    It must name, as its recorded file hash, the file one of the forked branches wrote: the decision needs at least
    two "leaf" events (ordinary events no other ordinary event follows) that wrote different files, and the relink's
    hash must be one of them. Anything else is ``relink_unjustified`` (error): a relink cannot bless a hand edit.
    ``only`` limits the check to those event ids (the new events of a review).
    """
    by_primary: dict[str, list[HashedEvent]] = {}
    for item in ordered(events):
        if item.primary:
            by_primary.setdefault(item.primary, []).append(item)
    issues: list[Issue] = []
    for primary, group in by_primary.items():
        relinks = [item for item in group if item.event.action == RELINK
                   and (only is None or item.event.event_id in only)]
        if not relinks:
            continue
        ordinary = [item for item in group if item.event.action != RELINK]
        followed = {item.event.prev_hash for item in ordinary if item.event.prev_hash}
        leaf_hashes = set()
        for item in ordinary:
            change = decision_change(item.event, primary)
            if item.file_hash not in followed and change is not None and change.after_hash:
                leaf_hashes.add(change.after_hash)
        for item in relinks:
            change = decision_change(item.event, primary)
            target = change.after_hash if change is not None else None
            if len(leaf_hashes) < 2:
                why = "the decision's journal chain never forked, so there was nothing to re-link"
            elif target not in leaf_hashes:
                why = "the file it records is not the file any of the forked branches wrote"
            else:
                continue
            issues.append(Issue(
                "relink_unjustified", "error",
                f"Journal event {item.event.event_id} (relink) is not justified: {why}. "
                "A relink only chooses between versions the branches wrote; it cannot approve a hand edit.",
                (primary,)))
    return issues


@dataclass
class VerifyResult:
    issues: list[Issue] = field(default_factory=list)
    events: int = 0
    events_unverified: int = 0
    records: int = 0
    records_verified: int = 0
    records_unverified: int = 0

    @property
    def errors(self) -> list[Issue]:
        return [issue for issue in self.issues if issue.level == "error"]

    @property
    def ok(self) -> bool:
        return not self.errors

    def summary(self) -> str:
        errors = len(self.errors)
        warnings = sum(1 for issue in self.issues if issue.level == "warning")
        notes = len(self.issues) - errors - warnings
        return (f"verify: {'ok' if self.ok else 'FAILED'}: {self.records_verified} of {self.records} decisions "
                f"verified, {self.records_unverified} unverified; {self.events} journal events "
                f"({self.events_unverified} legacy, unverified); {errors} error{'s' * (errors != 1)}, "
                f"{warnings} warning{'s' * (warnings != 1)}" + (f", {notes} info" if notes else ""))

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "events": self.events, "events_unverified": self.events_unverified,
            "records": self.records, "records_verified": self.records_verified,
            "records_unverified": self.records_unverified,
            "issues": [{"code": i.code, "level": i.level, "message": i.message,
                        "decision_ids": list(i.decision_ids), "path": i.path} for i in self.issues],
        }


def verify_history(events: list[HashedEvent], decision_hashes: dict[str, str],
                   titles: dict[str, str] | None = None, unreadable: list[str] | None = None) -> VerifyResult:
    """Check a whole working tree: every decision against its newest hashed event, and every chain from the start.

    Legacy events are counted as unverified, never as failures. Fails (errors) on: a decision file whose hash
    differs from the newest event that wrote it (``hash_mismatch``), a decision named by the journal whose file is
    gone (``decision_missing``), a broken chain (``chain_broken``) and files that cannot be read.
    """
    titles = titles or {}
    result = VerifyResult(events=len(events), events_unverified=sum(1 for item in events if item.legacy))
    for path in unreadable or []:
        result.issues.append(Issue("unreadable_record", "error",
                                   f"{path} cannot be read, so it cannot be verified.", path=path))
    for issue in check_chain([], events):
        title = titles.get(issue.decision_ids[0], issue.decision_ids[0])
        result.issues.append(Issue(issue.code, issue.level, f"'{title}': {issue.message}", issue.decision_ids))
    for issue in check_relinks(events):
        title = titles.get(issue.decision_ids[0], issue.decision_ids[0])
        result.issues.append(Issue(issue.code, issue.level, f"'{title}': {issue.message}", issue.decision_ids))
    index = changes_index(events)
    for decision_id, current in sorted(decision_hashes.items()):
        result.records += 1
        title = titles.get(decision_id, decision_id)
        status = check_record(events, decision_id, current, index)
        if status == "ok":
            result.records_verified += 1
            continue
        if status == "mismatch":
            result.issues.append(Issue(
                "hash_mismatch", "error",
                f"'{title}' does not match its journal: the file differs from what the newest event recorded. "
                "It was edited by hand, or the journal was altered.", (decision_id,)))
            continue
        result.records_unverified += 1
        if status == "unjournaled":
            result.issues.append(Issue(
                "unjournaled_record", "error",
                f"'{title}' has no journal event. Every decision file must be backed by at least one journal event; "
                "its events were deleted or it was written by hand.", (decision_id,)))
    named = {change.record_id for item in events for change in item.event.changes if change.kind == "decision"}
    for decision_id in sorted(named - set(decision_hashes)):
        if recorded_hash(events, decision_id, index):
            result.issues.append(Issue(
                "decision_missing", "error",
                f"Decision {decision_id} is in the journal but its file is gone.", (decision_id,)))
    return result


def approval_issues(decisions: dict) -> list[Issue]:
    """Approvals are bound to a hash of the text they approved: a mismatch means the text changed after approval."""
    issues = []
    for identifier, decision in sorted(decisions.items()):
        digest = decision.text_digest()
        for signoff in decision.approvals:
            if signoff.content_hash is not None and signoff.content_hash != digest:
                issues.append(Issue(
                    "approval_hash_mismatch", "error",
                    f"'{decision.title}': the approval by {signoff.by} was given for different text than the "
                    "decision now has (text edited after approval).", (identifier,)))
    return issues
