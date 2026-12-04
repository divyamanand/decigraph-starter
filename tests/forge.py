"""Helpers for tests that hand-edit decision files and hand-write journal events."""
from datetime import datetime, timezone

from decigraph.integrity import content_hash
from decigraph.service import Actor
from decigraph.service.journal import JournalEvent, JournalRepository, RecordChange, serialize_event


def write_event(repo, decision_id, *, after_hash, action="amend", actor=None, chain=True, schema="1.1",
                before_status="accepted", after_status="accepted", prev_hash="auto", when=None, extra_ids=()):
    """Write a journal event by hand (as a forger would) and return its path."""
    journal = JournalRepository(repo / ".decisions")
    event = JournalEvent(
        schema_version=schema,
        timestamp=when or datetime.now(timezone.utc),
        actor=actor or Actor.human("asha@example.com", name="Asha Rao"),
        action=action, decision_ids=[decision_id, *extra_ids],
        changes=[RecordChange(record_id=decision_id, kind="decision", change="updated",
                              before_status=before_status, after_status=after_status,
                              after_hash=after_hash)],
        prev_hash=(journal.previous_hash(decision_id) if prev_hash == "auto" else prev_hash) if chain else None,
    )
    path = journal.path_for(event)
    path.write_text(serialize_event(event), encoding="utf-8")
    return path


def hash_of(path):
    return content_hash(path.read_bytes())
