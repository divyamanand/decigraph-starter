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
