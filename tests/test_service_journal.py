from datetime import datetime, timedelta, timezone
import pytest
from pydantic import ValidationError
from decigraph.service.actors import Actor
from decigraph.service.errors import RepositoryUnreadable
from decigraph.service.journal import JournalEvent, JournalRepository, RecordChange, serialize_event

T0 = datetime(2026, 11, 18, 9, 30, 0, 123456, tzinfo=timezone.utc)

def event(ts=T0, action="propose"):
    return JournalEvent(timestamp=ts, actor=Actor.agent("claude-code"), action=action,
                        decision_ids=["dec_" + "a" * 32],
                        changes=[RecordChange(record_id="dec_" + "a" * 32, kind="decision", change="created", after_revision=1, after_status="proposed")])

def test_file_name_sorts_by_time_and_uses_event_id(tmp_path):
    repo, e = JournalRepository(tmp_path), event()
    assert repo.path_for(e).name == f"20261118T093000123456Z_{e.event_id[4:]}.json"
    assert repo.path_for(e).parent == tmp_path / "journal"

def test_file_name_uses_utc(tmp_path):
    ist = timezone(timedelta(hours=5, minutes=30))
    e = event(ts=T0.astimezone(ist))
    assert JournalRepository(tmp_path).path_for(e).name.startswith("20261118T093000123456Z_")

def test_round_trip_and_order(tmp_path):
    repo = JournalRepository(tmp_path)
    later, earlier = event(T0 + timedelta(seconds=1), "accept"), event(T0)
    for e in (later, earlier):
        repo.path_for(e).write_text(serialize_event(e), encoding="utf-8")
    (repo.storage_dir / ".uow.leftover.tmp").write_text("junk", encoding="utf-8")
    assert repo.list_all() == [earlier, later]

def test_naive_timestamp_rejected():
    with pytest.raises(ValidationError):
        event(ts=datetime(2026, 1, 1))

def test_unparseable_files_are_all_reported(tmp_path):
    repo = JournalRepository(tmp_path)
    bad1, bad2 = repo.storage_dir / "20260101T000000000000Z_x.json", repo.storage_dir / "20260102T000000000000Z_y.json"
    bad1.write_text("<<<<<<< HEAD", encoding="utf-8"); bad2.write_text("{}", encoding="utf-8")
    with pytest.raises(RepositoryUnreadable) as info:
        repo.list_all()
    assert set(info.value.paths) == {bad1, bad2}


@pytest.mark.parametrize("bulk", [False, True])
def test_transient_read_error_never_caches_missing_head(tmp_path, monkeypatch, bulk):
    from pathlib import Path
    from decigraph.integrity import file_hash

    repo = JournalRepository(tmp_path / ".decisions")
    first = event()
    path = repo.path_for(first)
    path.write_text(serialize_event(first), encoding="utf-8")
    expected = file_hash(path)
    decision_id = first.decision_ids[0]
    original = Path.read_text
    failures = 1

    def interrupted_read(self, *args, **kwargs):
        nonlocal failures
        if self == path and failures:
            failures -= 1
            raise OSError("interrupted journal read")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", interrupted_read)
    if bulk:
        assert repo.previous_hashes([decision_id]) == {decision_id: expected}
    else:
        assert repo.previous_hash(decision_id) == expected
    assert failures == 0
    assert repo.previous_hash(decision_id) == expected


@pytest.mark.parametrize("cache_disabled", ["0", "1"])
def test_persistent_io_error_cannot_start_another_chain(tmp_path, monkeypatch, cache_disabled):
    from pathlib import Path
    monkeypatch.setenv("DECIGRAPH_NO_CACHE", cache_disabled)
    repo = JournalRepository(tmp_path / ".decisions")
    first = event()
    path = repo.path_for(first)
    path.write_text(serialize_event(first), encoding="utf-8")
    original = Path.read_text

    def failed_read(self, *args, **kwargs):
        if self == path:
            raise OSError("unreadable journal")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", failed_read)
    with pytest.raises(RepositoryUnreadable) as error:
        repo.previous_hash(first.decision_ids[0])
    assert error.value.paths == [path]


@pytest.mark.parametrize("malformed", [
    '{"decision_ids": 1}',
    '{"decision_ids": {"bad": 1}}',
    '{"changes": 1}',
    '{"changes": [{"kind": "decision", "record_id": [], "after_hash": "x"}]}',
])
def test_malformed_metadata_blocks_head_lookup(tmp_path, malformed):
    from decigraph.integrity import file_hash

    repo = JournalRepository(tmp_path / ".decisions")
    first = event()
    path = repo.path_for(first)
    path.write_text(serialize_event(first), encoding="utf-8")
    (repo.storage_dir / "zzz.json").write_text(malformed, encoding="utf-8")
    with pytest.raises(RepositoryUnreadable):
        repo.previous_hash(first.decision_ids[0])
    with pytest.raises(RepositoryUnreadable):
        repo.scan_previous_hash(first.decision_ids[0])
    with pytest.raises(RepositoryUnreadable):
        repo.list_all()


def test_journal_directory_failure_is_not_empty_history(tmp_path):
    repo = JournalRepository(tmp_path / ".decisions")
    assert repo.list_all() == []
    assert repo.previous_hash("new") is None
    repo.storage_dir.rmdir()
    with pytest.raises(RepositoryUnreadable) as error:
        repo.list_all()
    assert error.value.paths == [repo.storage_dir]
    with pytest.raises(RepositoryUnreadable):
        repo.previous_hash("new")
