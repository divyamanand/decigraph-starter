"""Append-only journal of service actions: one small JSON file per event.

One file per event keeps the journal free of Git merge conflicts. Events record
what changed (who, what, when, before/after), not full copies of records.

Hash chain (schema 1.1). Every new event records ``after_hash`` for each record
file it wrote (the content hash of the exact bytes staged) and ``prev_hash``, the
content hash of the previous event file of the same decision, or None for the
first. "Same decision" means the event's primary decision, ``decision_ids[0]``;
an event that also names other decisions (link, supersede) is chained only under
its primary one. The chain is per decision, never global, so concurrent branches
add files without touching any shared head and still merge as a plain file union.

The chain is verifiable per branch tip: on one branch it is linear. After a merge
of two branches that both added events to the same decision, two events share one
``prev_hash`` (a fork); both still resolve to an existing event, and ordinary writes must refuse an unresolved fork rather than choose a parent by
file name. Verifiers must treat legitimate forks as normal, not as tampering. Events written before 1.1 carry no hashes and are
tolerated; the first 1.1 event after them links to the newest one.
"""
from __future__ import annotations

import json
import uuid
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Literal

from pydantic import Field, field_validator, model_validator

from decigraph.integrity import content_hash
from decigraph.schema import StrictModel
from decigraph.service.actors import Actor
from decigraph.service.errors import InvalidAction, RepositoryUnreadable
if TYPE_CHECKING:
    from decigraph.graph.causal_journal import CausalJournal

# Version written into new events. 1.1 adds the optional hash fields below, which
# the service fills in on every new event.
JOURNAL_SCHEMA_VERSION = "1.1"
# Versions this code can read. Anything else is rejected, never guessed at.
SUPPORTED_SCHEMA_VERSIONS = ("1.0", "1.1", "1.2", "1.3")

# 'sha256:<64 hex>', the format integrity.content_hash returns.
HashStr = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]


class VoteBinding(StrictModel):
    """The event actor's own vote, not a list of votes copied from the output record."""

    digest: HashStr
    at: datetime
    # Only a wording-only correction may carry an earlier vote forward. The exact
    # before/after text allows the verifier to re-run the correction classifier.
    before_text: dict | None = None
    after_text: dict | None = None

    @field_validator("at")
    @classmethod
    def aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("vote timestamp must include a timezone")
        return value


class RecordChange(StrictModel):
    record_id: str
    kind: Literal["decision", "edge"]
    change: Literal["created", "updated", "deleted"]
    # Revisions and statuses apply to decisions only; they stay None for edges.
    before_revision: int | None = None
    after_revision: int | None = None
    before_status: str | None = None
    after_status: str | None = None
    # Schema 1.1: content_hash of the record file as written by this event. None for
    # deletions and for events written before 1.1.
    after_hash: HashStr | None = None
    vote: VoteBinding | None = None


class JournalEvent(StrictModel):
    schema_version: str = JOURNAL_SCHEMA_VERSION
    event_id: Annotated[str, Field(pattern=r"^evt_[0-9a-f]{32}$")] = Field(default_factory=lambda: f"evt_{uuid.uuid4().hex}")
    timestamp: datetime
    actor: Actor
    action: str
    decision_ids: list[str] = Field(default_factory=list)
    edge_ids: list[str] = Field(default_factory=list)
    changes: list[RecordChange] = Field(default_factory=list)
    note: str = ""
    # Schema 1.1: content_hash of the previous event of the same decision (the
    # "primary" decision, decision_ids[0]), or None for the first one and for
    # events written before 1.1. The chain is per decision, so two branches
    # never write to a shared head and merge as a plain file union.
    prev_hash: HashStr | None = None
    # Schema 1.2 resolution: exact incomparable event tips joined by repair.
    # prev_hash remains the selected content predecessor (not the full ancestry).
    join_parents: tuple[HashStr, ...] | None = None
    # Schema 1.3 binds a single transaction to every affected decision stream.
    stream_parents: dict[str, tuple[HashStr, ...]] | None = None

    @model_validator(mode="after")
    def validate_join(self):
        if self.schema_version == "1.3":
            if (self.join_parents is not None or self.stream_parents is None
                    or len(self.decision_ids) < 2 or len(set(self.decision_ids)) != len(self.decision_ids)
                    or set(self.stream_parents) != set(self.decision_ids)
                    or any(len(parents) > 1 for parents in self.stream_parents.values())
                    or self.action in {"merge", "relink"}):
                raise ValueError("a schema 1.3 transaction must bind exactly its affected streams")
            created = {c.record_id for c in self.changes if c.kind == "decision" and c.change == "created"}
            changed = {c.record_id for c in self.changes if c.kind == "decision"}
            if not changed <= self.stream_parents.keys():
                raise ValueError("a schema 1.3 transaction omitted a changed record")
            if any((not parents) != (identifier in created)
                   for identifier, parents in self.stream_parents.items()):
                raise ValueError("only a newly created decision may have an empty stream predecessor")
            primary = self.stream_parents[self.decision_ids[0]]
            if self.prev_hash != (primary[0] if primary else None):
                raise ValueError("primary predecessor disagrees with stream binding")
            return self
        if self.stream_parents is not None:
            raise ValueError("stream_parents requires journal schema 1.3")
        if self.schema_version != "1.2":
            if self.join_parents is not None:
                raise ValueError("join_parents requires journal schema 1.2")
            return self
        if (self.action not in {"merge", "relink"} or len(self.decision_ids) != 1
                or self.join_parents is None or len(self.join_parents) < 2
                or tuple(sorted(set(self.join_parents))) != self.join_parents
                or self.prev_hash not in self.join_parents):
            raise ValueError("a schema 1.2 resolution must name distinct sorted parents and its selected predecessor")
        return self

    def causal_parents(self) -> tuple[str, ...]:
        """Full causal ancestry; prev_hash alone describes the selected content lineage."""
        return self.join_parents if self.join_parents is not None else ((self.prev_hash,) if self.prev_hash else ())

    def stream_bindings(self) -> dict[str, tuple[str, ...]]:
        if self.stream_parents is not None:
            return self.stream_parents
        return {self.decision_ids[0]: self.causal_parents()} if self.decision_ids else {}

    def parents_for(self, decision_id: str) -> tuple[str, ...]:
        return self.stream_bindings().get(decision_id, ())

    def content_parent(self, decision_id: str | None = None) -> str | None:
        if decision_id is None or self.decision_ids[:1] == [decision_id]:
            return self.prev_hash
        parents = self.parents_for(decision_id)
        return parents[0] if parents else None

    @field_validator("timestamp")
    @classmethod
    def require_timezone_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("timestamp must include a timezone")
        return value

    @field_validator("schema_version")
    @classmethod
    def validate_schema_version(cls, value: str) -> str:
        if value not in SUPPORTED_SCHEMA_VERSIONS:
            raise ValueError(
                f"unsupported journal schema version: {value} (this version reads {', '.join(SUPPORTED_SCHEMA_VERSIONS)})")
        return value


def serialize_event(event: JournalEvent) -> str:
    data = event.model_dump(mode="json")
    if event.join_parents is None:
        del data["join_parents"]
    if event.stream_parents is None:
        del data["stream_parents"]
    # Preserve the canonical bytes of existing non-vote events.
    for change in data["changes"]:
        if change["vote"] is None:
            del change["vote"]
    return json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def read_causal_snapshot(journal_dir: Path, *,
                         parsed_out: dict[str, JournalEvent] | None = None) -> tuple[CausalJournal, dict[str, Path]]:
    """Read authoritative event bytes, never a persistent cache, for head discovery.

    The existing schema has one primary stream per event. The topology supports
    additional streams and parents; their serialized representation and merge
    proof integration are separate steps. Invalid files cannot be skipped when
    authorizing a new predecessor.
    """
    from decigraph.graph.causal_journal import CausalEvent, CausalHistoryError, CausalJournal
    try:
        paths = sorted(path for path in journal_dir.iterdir() if path.name.endswith(".json"))
    except OSError as error:
        raise RepositoryUnreadable([journal_dir]) from error
    nodes: list[CausalEvent] = []
    by_hash: dict[str, Path] = {}
    parsed: dict[str, JournalEvent] = {}
    unreadable: dict[Path, str] = {}
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8")
            event = JournalEvent.model_validate_json(text)
        except Exception as error:
            unreadable[path] = str(error)
            continue
        digest = content_hash(text)
        parents = event.stream_bindings()
        nodes.append(CausalEvent(digest, event.event_id, parents))
        by_hash[digest] = path
        parsed[digest] = event
    if unreadable:
        raise RepositoryUnreadable(list(unreadable), unreadable)
    try:
        graph = CausalJournal(nodes)
    except CausalHistoryError as error:
        raise InvalidAction(f"Cannot extend journal: {error}") from error
    # A structurally valid join is not automatically an authorized resolution.
    # Recheck its record evidence before it can become a write predecessor.
    if any(event.join_parents is not None for event in parsed.values()):
        from decigraph import verify, quorum, review
        from decigraph.approval_evidence import snapshot_lookup
        from decigraph.merge_evidence import MergeEvidence
        from decigraph.service.policy import DecisionPolicy
        from decigraph.graph.journal import HashLineage

        hashed = [verify.HashedEvent(event, digest) for digest, event in parsed.items()]
        explicit = {event.event_id for event in parsed.values() if event.join_parents is not None}
        issues = verify.check_relinks(hashed, only=explicit)
        base = journal_dir.parent
        root, directory = base.parent, base.name
        policy = DecisionPolicy.load(base)
        if any(event.action == verify.MERGE and event.event_id in explicit for event in parsed.values()):
            state = review.worktree_state(root, directory)
            evidence = MergeEvidence(snapshot_lookup(root, directory, states=(state,)),
                                     policy.required_approvals,
                                     historical_policy=lambda: quorum.policy_history(root, directory))
            issues.extend(verify.check_merges(hashed, only=explicit, evidence=evidence))
        if issues:
            raise InvalidAction("Cannot extend journal: " + "; ".join(issue.message for issue in issues))
        for event in parsed.values():
            if event.join_parents is None or event.action != verify.RELINK:
                continue
            primary = event.decision_ids[0]
            lineage = HashLineage({item.file_hash: item for item in hashed}, stream=primary)
            statuses = {verify._nearest_write(lineage, lineage.by_hash[parent], primary).after_status
                        for parent in event.join_parents}
            if len(statuses) > 1:
                # A resolution between different lifecycle outcomes is a
                # governance action. Historical policy is read from Git.
                policy_at = quorum.policy_history(root, directory)(event.timestamp)
                (policy_at or policy).check("approve", event.actor)
    if parsed_out is not None:
        parsed_out.update(parsed)
    return graph, by_hash


def unique_causal_head(graph: CausalJournal, decision_id: str) -> str | None:
    from decigraph.graph.causal_journal import CausalHistoryError
    try:
        return graph.unique_head(decision_id)
    except CausalHistoryError as error:
        raise InvalidAction(f"Cannot extend journal: {error}") from error


def authoritative_record_entries(journal_dir: Path, snapshot=None) -> dict[str, list[str]]:
    """Unique maximal writer per decision, using the same authority in cache and scan modes.

    An incomparable pair of writers is ambiguous even when one has a later
    filename. Do not grant a record-hash or rejection exemption on that basis.
    """
    parsed: dict[str, JournalEvent] = {}
    graph, paths = snapshot if snapshot is not None else read_causal_snapshot(journal_dir, parsed_out=parsed)
    writers: dict[str, dict[str, str]] = {}
    for digest, path in paths.items():
        event = parsed.get(digest)
        if event is None:
            # A caller-supplied snapshot must still be matched to current bytes.
            try:
                text = path.read_text(encoding="utf-8")
                if content_hash(text) != digest:
                    raise ValueError("event changed during causal snapshot")
                event = JournalEvent.model_validate_json(text)
            except Exception as error:
                raise RepositoryUnreadable([path], {path: str(error)}) from error
        for change in event.changes:
            if change.kind == "decision" and change.after_hash:
                writers.setdefault(change.record_id, {})[digest] = change.after_hash
    entries = {}
    for identifier, by_hash in writers.items():
        heads = graph.maximal_hashes(by_hash)
        if len(heads) == 1:
            head = next(iter(heads))
            entries[identifier] = [paths[head].name, by_hash[head]]
    return entries


def advisory_record_entries(journal_dir: Path) -> dict[str, list[str]]:
    """Lightweight read-only comparison for ordinary linear histories.

    This projection has no write or governance authority. It accepts only a
    simple, fully connected chain per primary stream, and delegates all other
    topologies to the authoritative graph/evidence implementation.
    """
    try:
        paths = sorted(path for path in journal_dir.iterdir() if path.name.endswith(".json"))
    except OSError as error:
        raise RepositoryUnreadable([journal_dir]) from error
    records: dict[str, tuple[JournalEvent, Path]] = {}
    identities: set[str] = set()
    roots: dict[str, str] = {}
    children: dict[str, str] = {}
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8")
            event = JournalEvent.model_validate_json(text)
        except Exception as error:
            raise RepositoryUnreadable([path], {path: str(error)}) from error
        digest = content_hash(text)
        if (event.schema_version != "1.1" or not event.decision_ids
                or event.event_id in identities or digest in records
                or any(change.kind == "decision" and change.record_id != event.decision_ids[0]
                       for change in event.changes)):
            return authoritative_record_entries(journal_dir)
        primary = event.decision_ids[0]
        identities.add(event.event_id)
        records[digest] = event, path
        if event.prev_hash is None:
            if primary in roots:
                return authoritative_record_entries(journal_dir)
            roots[primary] = digest
        else:
            if event.prev_hash in children:
                return authoritative_record_entries(journal_dir)
            children[event.prev_hash] = digest
    entries: dict[str, list[str]] = {}
    seen: set[str] = set()
    for primary, root in roots.items():
        current = root
        while current is not None:
            if current in seen or current not in records:
                return authoritative_record_entries(journal_dir)
            event, path = records[current]
            if event.decision_ids[0] != primary:
                return authoritative_record_entries(journal_dir)
            seen.add(current)
            for change in event.changes:
                if change.kind == "decision" and change.after_hash:
                    entries[primary] = [path.name, change.after_hash]
            current = children.get(current)
    if len(seen) != len(records):
        return authoritative_record_entries(journal_dir)
    return entries


class JournalRepository:
    """Reads journal events and names their files; writing goes through the unit of work."""

    def __init__(self, base_dir: str | Path) -> None:
        self.storage_dir = Path(base_dir) / "journal"
        self.storage_dir.mkdir(parents=True, exist_ok=True)

    def path_for(self, event: JournalEvent) -> Path:
        stamp = event.timestamp.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        return self.storage_dir / f"{stamp}_{event.event_id.removeprefix('evt_')}.json"

    def _event_paths(self) -> list[Path]:
        # Path.glob can suppress directory I/O errors, which would start a new chain.
        try:
            return sorted(path for path in self.storage_dir.iterdir() if path.name.endswith(".json"))
        except OSError as error:
            raise RepositoryUnreadable([self.storage_dir]) from error

    def list_all(self) -> list[JournalEvent]:
        """All events, oldest first. Raises RepositoryUnreadable naming every bad file."""
        from decigraph.verify import HashedEvent, ordered
        events: list[HashedEvent] = []
        unreadable: list[Path] = []
        for path in self._event_paths():
            try:
                text = path.read_text(encoding="utf-8")
                events.append(HashedEvent(JournalEvent.model_validate_json(text), content_hash(text)))
            except Exception:
                unreadable.append(path)
        if unreadable:
            raise RepositoryUnreadable(unreadable)
        return [item.event for item in ordered(events)]

    def previous_hash(self, decision_id: str) -> str | None:
        """Return a unique causal head, independently of the event's date or ID."""
        from decigraph import journal_index
        index = journal_index.for_directory(self.storage_dir)
        if index is not None:
            try:
                trusted, found = index.previous_hash(decision_id)
            except (OSError, RepositoryUnreadable):
                trusted, found = False, None
            if trusted:
                return found
        return self.scan_previous_hash(decision_id)

    def previous_hashes(self, decision_ids: Iterable[str]) -> dict[str, str | None]:
        """Resolve all requested heads from a single authoritative snapshot."""
        from decigraph import journal_index
        wanted = list(dict.fromkeys(decision_ids))
        if not wanted:
            return {}
        index = journal_index.for_directory(self.storage_dir)
        if index is not None:
            try:
                index.refresh_causal()
                return {identifier: index.previous_hash(identifier, refresh=False)[1]
                        for identifier in wanted}
            except (OSError, RepositoryUnreadable):
                pass
        graph, _ = read_causal_snapshot(self.storage_dir)
        return {identifier: unique_causal_head(graph, identifier) for identifier in wanted}

    def mismatched(self, hashes: dict[str, str]) -> list[str]:
        """Decision ids (of ``hashes``: id -> content hash of its file now) that differ from the newest recorded hash."""
        from decigraph import journal_index
        index = journal_index.for_directory(self.storage_dir)
        if index is not None:
            try:
                return index.mismatched(hashes)
            except OSError:
                pass
        entries = advisory_record_entries(self.storage_dir)
        return [item for item, current in hashes.items() if item in entries and entries[item][1] != current]

    def scan_previous_hash(self, decision_id: str) -> str | None:
        """Resolve the head from the graph reconstructed from authoritative event files."""
        graph, _ = read_causal_snapshot(self.storage_dir)
        return unique_causal_head(graph, decision_id)
