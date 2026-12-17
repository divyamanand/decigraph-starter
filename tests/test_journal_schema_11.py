"""Journal schema 1.1: optional after_hash / prev_hash; 1.0 still readable."""
import json
from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from decigraph.integrity import content_hash
from decigraph.service.actors import Actor
from decigraph.service.errors import RepositoryUnreadable
from decigraph.service.journal import JournalEvent, JournalRepository, RecordChange, serialize_event

T0 = datetime(2026, 11, 18, 9, 30, tzinfo=timezone.utc)
DEC = "dec_" + "a" * 32


def make(version="1.1", **extra):
    change = RecordChange(record_id=DEC, kind="decision", change="created", after_revision=1,
                          after_status="proposed", after_hash=extra.pop("after_hash", None))
    return JournalEvent(schema_version=version, timestamp=T0, actor=Actor.agent("claude-code"),
                        action="propose", decision_ids=[DEC], changes=[change], **extra)


def test_1_0_events_still_load(tmp_path):
    repo = JournalRepository(tmp_path)
    raw = json.loads(serialize_event(make("1.0")))
    raw.pop("prev_hash")
    for change in raw["changes"]:
        change.pop("after_hash")
    (repo.storage_dir / "20261118T093000000000Z_x.json").write_text(json.dumps(raw), encoding="utf-8")
    [loaded] = repo.list_all()
    assert loaded.schema_version == "1.0"
    assert loaded.prev_hash is None and loaded.changes[0].after_hash is None


def test_1_1_round_trips(tmp_path):
    first, second_hash = content_hash("a"), content_hash("b")
    event = make(after_hash=second_hash, prev_hash=first)
    repo = JournalRepository(tmp_path)
    repo.path_for(event).write_text(serialize_event(event), encoding="utf-8")
    [loaded] = repo.list_all()
    assert loaded == event
    assert loaded.prev_hash == first and loaded.changes[0].after_hash == second_hash


@pytest.mark.parametrize("version", ["2.0", "1.4", "0.9", "1", "banana", ""])
def test_unknown_version_rejected_clearly(version, tmp_path):
    with pytest.raises(ValidationError, match="unsupported journal schema version"):
        make(version)
    repo = JournalRepository(tmp_path)
    raw = json.loads(serialize_event(make("1.1")))
    raw["schema_version"] = version
    (repo.storage_dir / "20261118T093000000000Z_x.json").write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(RepositoryUnreadable):
        repo.list_all()


@pytest.mark.parametrize("bad", ["abc", "sha256:xyz", "sha256:" + "A" * 64, "md5:" + "a" * 32])
def test_malformed_hashes_rejected(bad):
    with pytest.raises(ValidationError):
        make(prev_hash=bad)
    with pytest.raises(ValidationError):
        make(after_hash=bad)


def test_resolution_schema_requires_explicit_join():
    with pytest.raises(ValidationError, match="resolution must name"):
        make("1.2")


def test_multi_record_schema_requires_stream_bindings():
    with pytest.raises(ValidationError, match="bind exactly"):
        make("1.3")
