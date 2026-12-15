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
``prev_hash`` (a fork); both still resolve to an existing event, and the next
write chains to the newest of them by file name. Verifiers must treat such forks
as normal, not as tampering. Events written before 1.1 carry no hashes and are
tolerated; the first 1.1 event after them links to the newest one.
"""
from __future__ import annotations

import json
import uuid
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, field_validator

from decigraph.integrity import content_hash
from decigraph.schema import StrictModel
from decigraph.service.actors import Actor
from decigraph.service.errors import RepositoryUnreadable

# Version written into new events. 1.1 adds the optional hash fields below, which
# the service fills in on every new event.
JOURNAL_SCHEMA_VERSION = "1.1"
# Versions this code can read. Anything else is rejected, never guessed at.
SUPPORTED_SCHEMA_VERSIONS = ("1.0", "1.1")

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
    # Preserve the canonical bytes of existing non-vote events.
    for change in data["changes"]:
        if change["vote"] is None:
            del change["vote"]
    return json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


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
        events: list[JournalEvent] = []
        unreadable: list[Path] = []
        for path in self._event_paths():
            try:
                events.append(JournalEvent.model_validate(json.loads(path.read_text(encoding="utf-8"))))
            except Exception:
                unreadable.append(path)
        if unreadable:
            raise RepositoryUnreadable(unreadable)
        return events

    def previous_hash(self, decision_id: str) -> str | None:
        """Hash of the newest existing event whose primary decision is ``decision_id``.

        Files are ordered by name (UTC timestamp, then event id), the same order as
        ``list_all``. Unparseable files are skipped here: writing must not be blocked
        by a damaged old event, and the verifier reports it separately. Persistent
        I/O errors raise RepositoryUnreadable to prevent a false chain root. Returns None
        when the decision has no event yet.

        Fast path: the per-record head index (``decigraph.journal_index``) names the newest event file; that
        one file is read and hashed before use. Anything that does not add up falls back to the scan below.
        """
        from decigraph import journal_index
        index = journal_index.for_directory(self.storage_dir)
        if index is not None:
            try:
                trusted, found = index.previous_hash(decision_id)
            except OSError:
                trusted, found = False, None
            if trusted:
                return found
        return self.scan_previous_hash(decision_id)

    def previous_hashes(self, decision_ids: Iterable[str]) -> dict[str, str | None]:
        """``previous_hash`` of many decisions with one look at the journal folder (H62: bulk accept was quadratic)."""
        from decigraph import journal_index
        wanted = list(dict.fromkeys(decision_ids))
        index = journal_index.for_directory(self.storage_dir)
        found: dict[str, str | None] = {}
        if index is not None:
            try:
                index.refresh()
                for identifier in wanted:
                    trusted, value = index.previous_hash(identifier, refresh=False)
                    if trusted:
                        found[identifier] = value
            except OSError:
                found = {}
        return {identifier: found[identifier] if identifier in found else self.scan_previous_hash(identifier)
                for identifier in wanted}

    def mismatched(self, hashes: dict[str, str]) -> list[str]:
        """Decision ids (of ``hashes``: id -> content hash of its file now) that differ from the newest recorded hash."""
        from decigraph import journal_index
        index = journal_index.for_directory(self.storage_dir)
        if index is not None:
            try:
                return index.mismatched(hashes)
            except OSError:
                pass
        newest: dict[str, str] = {}                        # newest event (by file name) that wrote each decision
        for path in self._event_paths():
            try:
                changes = json.loads(path.read_text(encoding="utf-8")).get("changes") or []
                for change in changes:
                    if change.get("kind") == "decision" and change.get("after_hash"):
                        newest[change["record_id"]] = change["after_hash"]
            except Exception:
                continue
        return [item for item, current in hashes.items() if item in newest and newest[item] != current]

    def scan_previous_hash(self, decision_id: str) -> str | None:
        """``previous_hash`` by reading every event file, newest first (the reference answer)."""
        for path in reversed(self._event_paths()):
            try:
                text = path.read_text(encoding="utf-8")
                ids = json.loads(text).get("decision_ids")
            except OSError as error:
                raise RepositoryUnreadable([path]) from error
            except Exception:
                continue
            if isinstance(ids, list) and ids and ids[0] == decision_id:
                return content_hash(text)
        return None
