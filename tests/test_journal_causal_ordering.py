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


def test_verification_accepts_backwards_clocks_on_unresolved_fork():
    from decigraph.service.journal import JournalEvent
    from decigraph.verify import HashedEvent, check_chain

    hashes = ["sha256:" + char * 64 for char in "abc"]
    root = JournalEvent(timestamp=T0, actor=AUTHOR, action="comment", decision_ids=[DECISION])
    branches = [JournalEvent(timestamp=T0 - timedelta(hours=hours), actor=AUTHOR,
                             action="comment", decision_ids=[DECISION], prev_hash=hashes[0])
                for hours in (2, 1)]
    events = [HashedEvent(event, digest) for event, digest in zip([root, *branches], hashes)]
    issues = check_chain([], events)
    assert not any(issue.code == "chain_broken" for issue in issues)
    assert any(issue.code == "chain_forked" for issue in issues)
    assert any(issue.code == "chain_broken" for issue in check_chain([], events, enforce_clock=True))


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


@pytest.mark.parametrize("disable_cache", ["0", "1"])
@pytest.mark.parametrize("existing_replacement", [False, True])
def test_supersede_binds_both_decision_histories(git_repo, monkeypatch, disable_cache, existing_replacement):
    monkeypatch.setenv("DECIGRAPH_NO_CACHE", disable_cache)
    # Deliberately reset the clock at the multi-record transaction.
    svc = DecisionService(git_repo, clock=lambda: T0)
    old = svc.propose(Decision(title="Old storage", summary="S"), actor=AUTHOR).decisions[0]
    accepted = svc.accept(old.id, actor=APPROVER).event
    old_tip = file_hash(svc.journal.path_for(accepted))
    new = Decision(title="Replacement storage", summary="S")
    new_tip = None
    if existing_replacement:
        svc.propose(new, actor=AUTHOR)
        approved = svc.accept(new.id, actor=APPROVER).event
        new_tip = file_hash(svc.journal.path_for(approved))
    earlier = DecisionService(git_repo, clock=lambda: T0 - timedelta(hours=1))
    joined = earlier.supersede(old.id, new.id if existing_replacement else new, actor=APPROVER).event
    digest = file_hash(earlier.journal.path_for(joined))
    assert joined.stream_parents == {old.id: (old_tip,), new.id: (new_tip,) if new_tip else ()}
    assert earlier.journal.previous_hashes([old.id, new.id]) == {old.id: digest, new.id: digest}
    old_comment = earlier.comment(old.id, actor=AUTHOR, text="Retired").event
    new_comment = earlier.comment(new.id, actor=AUTHOR, text="Replacement").event
    assert old_comment.prev_hash == new_comment.prev_hash == digest
    assert review.verify_worktree(git_repo).ok


@pytest.mark.parametrize("fork_replacement", [False, True])
def test_supersede_refuses_fork_on_either_record_without_partial_write(git_repo, fork_replacement):
    from decigraph.service.errors import InvalidAction
    from decigraph.service.journal import JournalEvent, serialize_event

    svc = DecisionService(git_repo, clock=lambda: T0)
    old = svc.propose(Decision(title="Old storage", summary="S"), actor=AUTHOR).decisions[0]
    old_tip = svc.accept(old.id, actor=APPROVER).event
    new = svc.propose(Decision(title="Replacement", summary="S"), actor=AUTHOR).decisions[0]
    new_tip = svc.accept(new.id, actor=APPROVER).event
    identifier, tip = (new.id, new_tip) if fork_replacement else (old.id, old_tip)
    svc.comment(identifier, actor=AUTHOR, text="First branch")
    other = JournalEvent(timestamp=T0, actor=AUTHOR, action="comment",
                         decision_ids=[identifier], note="Other branch",
                         prev_hash=file_hash(svc.journal.path_for(tip)))
    svc.journal.path_for(other).write_text(serialize_event(other), encoding="utf-8")
    base = git_repo / ".decisions"
    def snapshot():
        return {p.relative_to(base): p.read_bytes()
                for directory in ("journal", "decisions", "graph/edges")
                for p in (base / directory).glob("*") if p.is_file()}
    before = snapshot()
    with pytest.raises(InvalidAction, match="ambiguous"):
        svc.supersede(old.id, new.id, actor=APPROVER)
    assert snapshot() == before


def test_supersede_wrong_stream_parent_is_not_valid_ancestry(git_repo):
    from decigraph.service.errors import InvalidAction
    from decigraph.service.journal import serialize_event

    svc = DecisionService(git_repo, clock=lambda: T0)
    old = svc.propose(Decision(title="Old storage", summary="S"), actor=AUTHOR).decisions[0]
    old_tip = svc.accept(old.id, actor=APPROVER).event
    new = svc.propose(Decision(title="Replacement", summary="S"), actor=AUTHOR).decisions[0]
    new_tip = svc.accept(new.id, actor=APPROVER).event
    joined = svc.supersede(old.id, new.id, actor=APPROVER).event
    # Both references resolve to real events, but the secondary parent belongs
    # to the wrong record. The verifier and the next write must reject it.
    primary = joined.decision_ids[0]
    secondary = next(identifier for identifier in joined.decision_ids if identifier != primary)
    changed = {**joined.stream_parents, secondary: joined.stream_parents[primary]}
    forged = joined.model_copy(update={"stream_parents": changed})
    svc.journal.path_for(joined).write_text(serialize_event(forged), encoding="utf-8")
    assert any(issue.code == "chain_broken" for issue in review.verify_worktree(git_repo).issues)
    with pytest.raises(InvalidAction, match="outside stream"):
        svc.journal.previous_hash(secondary)


def test_concurrent_processes_with_equal_clocks_preserve_one_chain(git_repo):
    import subprocess
    import sys
    from hashlib import sha256

    svc = DecisionService(git_repo, clock=lambda: T0)
    first = propose(svc)
    script = """
import sys
from datetime import datetime
from decigraph import DecisionService
from decigraph.service import Actor
svc = DecisionService(sys.argv[1], clock=lambda: datetime.fromisoformat(sys.argv[2]))
event = svc.comment(sys.argv[3], actor=Actor.human("author@example.com"), text=sys.argv[4]).event
print(event.event_id)
"""
    processes = []
    try:
        for i in range(4):
            processes.append(subprocess.Popen(
                [sys.executable, "-c", script, str(git_repo), T0.isoformat(), DECISION, f"Concurrent {i}"],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True))
        returned = set()
        for process in processes:
            out, err = process.communicate(timeout=90)
            assert process.returncode == 0, err
            returned.add(out.strip())
    finally:
        for process in processes:
            if process.poll() is None:
                process.kill()
                process.communicate()
    assert len(returned) == 4
    # Independent byte-level graph: each non-root consumes exactly one unique
    # parent; every successful writer is on the same walk from root to tip.
    rows = {}
    for path in svc.journal.storage_dir.glob("*.json"):
        raw = path.read_bytes()
        digest = "sha256:" + sha256(raw).hexdigest()
        rows[digest] = json.loads(raw)
    assert len(rows) == 5
    assert {row["event_id"] for row in rows.values()} == {first.event_id, *returned}
    parents = [row["prev_hash"] for row in rows.values() if row["prev_hash"]]
    assert len(parents) == len(set(parents)) == 4
    assert set(parents) <= rows.keys()
    [head] = set(rows) - set(parents)
    visited = set()
    tip = head
    while tip is not None:
        assert tip not in visited
        visited.add(tip)
        tip = rows[tip]["prev_hash"]
    assert visited == set(rows)
    assert svc.journal.previous_hash(DECISION) == head
    assert review.verify_worktree(git_repo).ok


def test_advisory_inventory_matches_authoritative_paths_after_backwards_write(git_repo, monkeypatch):
    monkeypatch.delenv("DECIGRAPH_NO_CACHE", raising=False)
    svc = DecisionService(git_repo, clock=lambda: T0)
    first = propose(svc)
    earlier = DecisionService(git_repo, clock=lambda: T0 - timedelta(hours=1))
    accepted = earlier.accept(DECISION, actor=APPROVER).event
    expected = file_hash(svc.journal.path_for(accepted))
    index = for_directory(svc.journal.storage_dir)
    index.refresh_causal()
    assert index.previous_hash(DECISION, refresh=False)[1] == expected
    raw = json.loads(index.file.read_text(encoding="utf-8"))
    assert set(raw["files"]) == {svc.journal.path_for(first).name, svc.journal.path_for(accepted).name}
    assert raw["heads"][DECISION] == svc.journal.path_for(accepted).name
    from decigraph.service.journal import advisory_record_entries, authoritative_record_entries
    assert advisory_record_entries(svc.journal.storage_dir) == authoritative_record_entries(svc.journal.storage_dir)


@pytest.mark.parametrize("bulk", [False, True])
def test_creation_refuses_reusing_an_existing_journal_identity(git_repo, bulk):
    from decigraph.service.errors import InvalidAction

    svc = DecisionService(git_repo, clock=lambda: T0)
    first = propose(svc)
    # A record may be accidentally deleted while its journal remains.
    # Recreating it as a fresh proposal must not reset its lifecycle.
    svc.decisions.path_for(DECISION).unlink()
    files = {p.name: p.read_bytes() for p in svc.journal.storage_dir.glob("*.json")}
    decision = Decision(id=DECISION, title="Storage again", summary="New proposal")
    with pytest.raises(InvalidAction, match="existing journal history"):
        if bulk:
            svc.propose_many([decision, Decision(title="Other", summary="S")], actor=AUTHOR)
        else:
            svc.propose(decision, actor=AUTHOR)
    assert not svc.decisions.path_for(DECISION).exists()
    assert {p.name: p.read_bytes() for p in svc.journal.storage_dir.glob("*.json")} == files
    assert svc.journal.previous_hash(DECISION) == file_hash(svc.journal.path_for(first))


def test_bulk_creation_checks_journal_before_staging_records(git_repo):
    from decigraph.service.errors import RepositoryUnreadable

    svc = DecisionService(git_repo, clock=lambda: T0)
    propose(svc)
    bad = svc.journal.storage_dir / "unreadable.json"
    bad.write_text("{", encoding="utf-8")
    records = list(svc.decisions.storage_dir.glob("*.md"))
    events = list(svc.journal.storage_dir.glob("*.json"))
    with pytest.raises(RepositoryUnreadable):
        svc.propose_many([Decision(title="New storage", summary="S")], actor=AUTHOR)
    assert sorted(svc.decisions.storage_dir.glob("*.md")) == sorted(records)
    assert sorted(svc.journal.storage_dir.glob("*.json")) == sorted(events)


def test_relationship_events_follow_both_existing_decision_histories(git_repo):
    svc = DecisionService(git_repo, clock=lambda: T0)
    left = propose(svc)
    right = Decision(id="dec_" + "b" * 32, title="API", summary="S")
    right_event = svc.propose(right, actor=AUTHOR).event
    initial = {DECISION: (file_hash(svc.journal.path_for(left)),),
               right.id: (file_hash(svc.journal.path_for(right_event)),)}
    earlier = DecisionService(git_repo, clock=lambda: T0 - timedelta(hours=1))
    linked = earlier.link(DECISION, "related_to", right.id, actor=AUTHOR).event
    assert linked.stream_parents == initial
    digest = file_hash(earlier.journal.path_for(linked))
    assert earlier.journal.previous_hashes(initial) == dict.fromkeys(initial, digest)
    unlinked = earlier.unlink(DECISION, "related_to", right.id, actor=AUTHOR).event
    assert unlinked.stream_parents == {identifier: (digest,) for identifier in initial}
    final = file_hash(earlier.journal.path_for(unlinked))
    assert earlier.comment(right.id, actor=AUTHOR, text="Link removed").event.prev_hash == final
    assert review.verify_worktree(git_repo).ok


def test_bulk_import_binds_relationships_after_fresh_endpoint_creation(git_repo):
    svc = DecisionService(git_repo, clock=lambda: T0)
    existing = propose(svc)
    old = Decision(id="dec_" + "b" * 32, title="Old API", summary="S")
    new = Decision(id="dec_" + "c" * 32, title="New API", summary="S")
    # Supply the replacement before the new target; staging must not
    # depend on the caller's order or on timestamps to establish ancestry.
    result = svc.propose_many([new, old], actor=AUTHOR,
                              supersedes=[(new.id, old.id), (old.id, DECISION)])
    assert [d.id for d in result.decisions] == [new.id, old.id]
    events = {event.decision_ids[0]: event for event in svc.journal.list_all()
              if event.action == "propose"}
    old_event, new_event = events[old.id], events[new.id]
    old_digest = file_hash(svc.journal.path_for(old_event))
    new_digest = file_hash(svc.journal.path_for(new_event))
    assert old_event.stream_parents == {old.id: (), DECISION: (file_hash(svc.journal.path_for(existing)),)}
    assert new_event.stream_parents == {new.id: (), old.id: (old_digest,)}
    assert svc.journal.previous_hashes([DECISION, old.id, new.id]) == {
        DECISION: old_digest, old.id: new_digest, new.id: new_digest}
    assert review.verify_worktree(git_repo).ok
