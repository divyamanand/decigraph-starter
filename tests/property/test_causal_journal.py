"""Independent reference tests for the causal DAG; no clock or UUID order oracle."""
from hypothesis import given, strategies as st
import pytest

from decigraph.graph.causal_journal import CausalEvent, CausalHistoryError, CausalJournal

def item(i, parents=(), stream="decision"):
    return CausalEvent(f"hash-{i}", f"event-{i}", {stream: tuple(f"hash-{p}" for p in parents)})

@given(st.integers(1, 24), st.data())
def test_graph_matches_independent_heads_and_predecessor_walk(n, data):
    parents = [()]
    ancestry = [set()]
    for i in range(1, n):
        # Independently construct an antichain: a valid join never names a
        # parent and that parent's ancestor as separate branch contributions.
        candidates = data.draw(st.sets(st.integers(0, i-1), min_size=1, max_size=min(i, 3)))
        row = tuple(sorted(p for p in candidates if not any(p in ancestry[q] for q in candidates)))
        parents.append(row)
        ancestry.append(set(row).union(*(ancestry[p] for p in row)))
    events = [item(i, p) for i, p in enumerate(parents)]
    supplied = data.draw(st.permutations(events))
    graph = CausalJournal(supplied)
    # The oracle computes leaves and transitive ancestry from generated indices.
    expected_heads = {f"hash-{i}" for i in range(n)} - {
        f"hash-{p}" for row in parents for p in row}
    assert graph.heads("decision") == expected_heads
    assert graph.ordered_hashes() == CausalJournal(reversed(supplied)).ordered_hashes()
    order = {h: i for i, h in enumerate(graph.ordered_hashes())}
    for i, row in enumerate(parents):
        ancestors, pending = set(), list(row)
        while pending:
            p = pending.pop()
            if p not in ancestors:
                ancestors.add(p)
                pending.extend(parents[p])
        assert graph.ancestors("decision", f"hash-{i}") == {f"hash-{p}" for p in ancestors}
        assert all(order[f"hash-{p}"] < order[f"hash-{i}"] for p in row)
    # Independent maximal-writer oracle: a candidate is maximal iff no other
    # chosen event has it in the generated transitive ancestor set.
    candidates = data.draw(st.sets(st.integers(0, n - 1)))
    expected = {f"hash-{p}" for p in candidates
                if not any(p in ancestry[q] for q in candidates)}
    assert graph.maximal_hashes(f"hash-{p}" for p in candidates) == expected
    if len(expected_heads) == 1:
        assert graph.unique_head("decision") in expected_heads
    else:
        with pytest.raises(CausalHistoryError, match="ambiguous"):
            graph.unique_head("decision")

def test_explicit_join_keeps_both_branch_histories():
    graph = CausalJournal([item(3, (1, 2)), item(2, (0,)), item(0), item(1, (0,))])
    assert graph.unique_head("decision") == "hash-3"
    assert graph.ancestors("decision", "hash-3") == {"hash-0", "hash-1", "hash-2"}
    assert graph.unique_head("other") is None

def test_multiple_streams_have_distinct_parents():
    graph = CausalJournal([item(0), item(1, stream="second"),
                          CausalEvent("hash-2", "event-2", {
                              "decision": ("hash-0",), "second": ("hash-1",)})])
    assert graph.unique_head("decision") == graph.unique_head("second") == "hash-2"
    assert graph.ancestors("decision", "hash-2") == {"hash-0"}
    assert graph.ancestors("second", "hash-2") == {"hash-1"}

@pytest.mark.parametrize("events, message", [
    ([item(0), item(0)], "duplicate"),
    ([item(0), CausalEvent("other", "event-0", {"other": ()})], "duplicate"),
    ([item(0), item(1, (2,))], "missing"),
    ([item(0), item(1, (0,), stream="other")], "stream"),
    ([item(0), item(1)], "root"),
    ([item(0), item(1, (0, 0))], "duplicate parent"),
    ([item(0), item(1, (0,)), item(2, (0, 1))], "non-independent join"),
    ([item(0, (1,)), item(1, (0,))], "cycle"),
    ([CausalEvent("a", "a", {"one": ("b",), "two": ()}),
      CausalEvent("b", "b", {"one": (), "two": ("a",)})], "cycle"),
])
def test_invalid_causal_histories_fail_closed(events, message):
    with pytest.raises(CausalHistoryError, match=message):
        CausalJournal(events)


@given(st.lists(st.integers(-3600, 3600), min_size=3, max_size=7), st.data(), st.booleans())
def test_serialized_writes_match_independent_byte_order(offsets, data, disable_cache):
    """Exercise the actual service, not just the topology projection."""
    from datetime import timedelta
    from hashlib import sha256
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from types import SimpleNamespace
    from uuid import UUID

    from conftest import git
    from decigraph import Decision, DecisionService, review
    from decigraph.service import Actor
    from decigraph.service import journal as journal_module
    from .strategies import T0

    order = data.draw(st.permutations(tuple(range(1, len(offsets) + 1))))
    timestamps = [T0 + timedelta(seconds=offset) for offset in offsets]
    numbers = iter(order)
    clocks = iter(timestamps)
    with TemporaryDirectory() as temp, pytest.MonkeyPatch.context() as patch:
        root = Path(temp)
        git(root, "init", "-q", "-b", "main")
        patch.setenv("DECIGRAPH_CACHE_DIR", str(root / "cache"))
        patch.setenv("DECIGRAPH_NO_CACHE", "1" if disable_cache else "0")
        patch.setattr(journal_module, "uuid", SimpleNamespace(uuid4=lambda: UUID(int=next(numbers))))
        svc = DecisionService(root, clock=lambda: next(clocks))
        author = Actor.human("author@example.com")
        approver = Actor.human("reviewer@example.com")
        decision = Decision(title="Generated causal history", summary="Use storage")
        events = [svc.propose(decision, actor=author).event,
                  svc.accept(decision.id, actor=approver).event]
        for i in range(len(offsets) - 2):
            events.append(svc.comment(decision.id, actor=author, text=f"Comment {i}").event)
        # The oracle is the real invocation order and exact canonical file bytes.
        # No production ordering or graph helper supplies expected predecessors.
        digests = ["sha256:" + sha256(svc.journal.path_for(event).read_bytes()).hexdigest()
                   for event in events]
        assert [event.prev_hash for event in events] == [None, *digests[:-1]]
        assert [event.timestamp for event in events] == timestamps
        assert [event.event_id for event in svc.journal.list_all()] == [event.event_id for event in events]
        assert svc.journal.previous_hash(decision.id) == digests[-1]
        assert svc.journal.scan_previous_hash(decision.id) == digests[-1]
        verdict = review.verify_worktree(root)
        assert verdict.ok, verdict.issues


def test_lazy_projections_preserve_validated_input_snapshot():
    parents = {"decision": ("hash-0",)}
    child = CausalEvent("hash-1", "event-1", parents)
    graph = CausalJournal([item(0), child])
    parents["decision"] = ("missing",)
    assert graph.ancestors("decision", "hash-1") == {"hash-0"}
    assert graph.unique_head("decision") == "hash-1"
    assert graph.maximal_hashes({"hash-0", "hash-1"}) == {"hash-1"}


def test_no_global_lineage_allocation_for_ordinary_live_records(monkeypatch):
    from decigraph import verify
    from datetime import datetime, timezone
    from decigraph.service import Actor
    from decigraph.service.journal import JournalEvent, RecordChange

    events = []
    statuses = {}
    hashes = {}
    for i in range(100):
        identifier = f"dec_{i:032x}"
        digest = f"sha256:{i:064x}"
        statuses[identifier] = "proposed"
        hashes[identifier] = digest
        event = JournalEvent(timestamp=datetime.now(timezone.utc),
                             actor=Actor.human("author@example.com"), action="propose",
                             decision_ids=[identifier],
                             changes=[RecordChange(record_id=identifier, kind="decision",
                                        change="created", after_status="proposed", after_hash=digest)])
        events.append(verify.HashedEvent(event, digest))
    def forbidden(*args, **kwargs):
        raise AssertionError("no terminal event requires lineage")
    monkeypatch.setattr(verify, "HashLineage", forbidden)
    assert verify.status_regression_issues(events, statuses, hashes=hashes) == []


def test_functional_fast_path_rejects_disconnected_cycle():
    # One valid root is insufficient: the other two events form a detached
    # cycle in that very stream and must not be treated as another head.
    with pytest.raises(CausalHistoryError, match="cycle"):
        CausalJournal([item(0), item(1, (2,)), item(2, (1,))])


def test_functional_fast_path_preserves_fork_heads_and_maximal_writers():
    graph = CausalJournal([item(2, (0,)), item(0), item(1, (0,))])
    assert graph.heads("decision") == {"hash-1", "hash-2"}
    assert graph.maximal_hashes({"hash-0", "hash-1", "hash-2"}) == {"hash-1", "hash-2"}
    with pytest.raises(CausalHistoryError, match="ambiguous"):
        graph.unique_head("decision")
    assert graph.ordered_hashes() == ["hash-0", "hash-1", "hash-2"]
