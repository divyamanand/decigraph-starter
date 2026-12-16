"""F1: event timestamps and random identities must not select causal parents.

The write sequence, not any production sort or graph helper, is the oracle.
These tests are deliberately committed before the production fix.
"""
from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace
from uuid import UUID

import pytest

from decigraph import Decision, DecisionService, review
from decigraph.integrity import file_hash
from decigraph.journal_index import for_directory
from decigraph.service import Actor
from decigraph.service import journal as journal_module

T0 = datetime(2026, 11, 18, 10, 0, tzinfo=timezone.utc)
DECISION = "dec_" + "a" * 32
AUTHOR = Actor.human("author@example.com")
APPROVER = Actor.human("reviewer@example.com")


def make_service(root, monkeypatch, times):
    clocks = iter(times)
    numbers = iter((3, 1, 2))
    # Replace only the journal module's UUID provider, not uuid.uuid4 globally.
    monkeypatch.setattr(journal_module, "uuid", SimpleNamespace(
        uuid4=lambda: UUID(int=next(numbers))))
    return DecisionService(root, clock=lambda: next(clocks))


def propose(svc):
    return svc.propose(Decision(id=DECISION, title="Storage",
                                summary="Use durable storage"), actor=AUTHOR).event


@pytest.mark.parametrize("disable_cache", ["0", "1"])
@pytest.mark.parametrize("offsets", [(0, 0, 0), (0, -600, -1200)])
def test_serialized_service_writes_follow_actual_predecessor(git_repo, monkeypatch,
                                                            disable_cache, offsets):
    monkeypatch.setenv("DECIGRAPH_NO_CACHE", disable_cache)
    svc = make_service(git_repo, monkeypatch, [T0 + timedelta(seconds=n) for n in offsets])
    first = propose(svc)
    second = svc.accept(DECISION, actor=APPROVER).event
    third = svc.comment(DECISION, actor=AUTHOR, text="Document acceptance").event
    assert [e.event_id for e in (first, second, third)] == [
        f"evt_{n:032x}" for n in (3, 1, 2)]
    assert [e.timestamp for e in (first, second, third)] == [
        T0 + timedelta(seconds=n) for n in offsets]
    expected = [None, file_hash(svc.journal.path_for(first)),
                file_hash(svc.journal.path_for(second))]
    observed = [e.prev_hash for e in (first, second, third)]
    verdict = review.verify_worktree(git_repo)
    assert observed == expected, (
        f"expected={expected}; observed={observed}; "
        f"verification={[(i.code, i.level) for i in verdict.issues]}")
    assert verdict.ok, verdict.issues
    expected_head = file_hash(svc.journal.path_for(third))
    assert svc.journal.previous_hash(DECISION) == expected_head
    assert svc.journal.scan_previous_hash(DECISION) == expected_head
    assert svc.journal.previous_hashes([DECISION]) == {DECISION: expected_head}


@pytest.mark.parametrize("poison", ["ancestor", "missing"])
def test_cache_cannot_authorize_wrong_head(git_repo, monkeypatch, poison):
    monkeypatch.delenv("DECIGRAPH_NO_CACHE", raising=False)
    svc = make_service(git_repo, monkeypatch, [T0, T0 + timedelta(seconds=1),
                                               T0 + timedelta(seconds=2)])
    first = propose(svc)
    second = svc.accept(DECISION, actor=APPROVER).event
    expected = file_hash(svc.journal.path_for(second))
    assert svc.journal.previous_hash(DECISION) == expected
    index = for_directory(svc.journal.storage_dir)
    assert index is not None
    data = json.loads(index.file.read_text(encoding="utf-8"))
    if poison == "ancestor":
        data["heads"][DECISION] = svc.journal.path_for(first).name
    else:
        del data["heads"][DECISION]
    index.file.write_text(json.dumps(data), encoding="utf-8")
    third = svc.comment(DECISION, actor=AUTHOR, text="After cached history").event
    assert third.prev_hash == expected
    assert review.verify_worktree(git_repo).ok


@pytest.mark.parametrize("disable_cache", ["0", "1"])
def test_record_hash_lookup_uses_causal_writer(git_repo, monkeypatch, disable_cache):
    monkeypatch.setenv("DECIGRAPH_NO_CACHE", disable_cache)
    svc = make_service(git_repo, monkeypatch, [T0, T0 - timedelta(minutes=10)])
    first = propose(svc)
    second = svc.accept(DECISION, actor=APPROVER).event
    old = next(c.after_hash for c in first.changes if c.record_id == DECISION)
    current = next(c.after_hash for c in second.changes if c.record_id == DECISION)
    assert old != current
    assert svc.journal.mismatched({DECISION: current}) == []
    assert svc.journal.mismatched({DECISION: old}) == [DECISION]
    assert [event.event_id for event in svc.journal.list_all()] == [first.event_id, second.event_id]
