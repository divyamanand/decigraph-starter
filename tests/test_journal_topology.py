"""Differential and adversarial tests for derived journal topology."""
from datetime import datetime, timedelta, timezone
import random

import pytest

from decigraph import verify
from decigraph.graph.journal import ChainTopology, HashLineage, kept_event_ids
from decigraph.service import Actor
from decigraph.service.journal import JournalEvent, RecordChange


DECISION = "dec_a"
ACTOR = Actor.human("person@example.com")


def hash_of(number):
    return f"sha256:{number:064x}"


def record(index, prev=None, *, file_hash=None, write=None, action="comment", note=""):
    event = JournalEvent(event_id=f"evt_{index:032x}",
                         timestamp=datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=index),
                         actor=ACTOR, action=action, decision_ids=[DECISION],
                         prev_hash=hash_of(prev) if prev is not None else None, note=note,
                         changes=[] if write is None else [RecordChange(
                             record_id=DECISION, kind="decision", change="updated", after_hash=hash_of(write))])
    return verify.HashedEvent(event, hash_of(index if file_hash is None else file_hash))


def legacy_lineage(by_hash, start):
    seen = set()
    result = []
    while start is not None and start.file_hash not in seen:
        seen.add(start.file_hash)
        result.append(start)
        start = by_hash.get(start.event.prev_hash or "")
    return result


@pytest.mark.parametrize("seed", range(20))
def test_random_malformed_chains_match_legacy_reachability(seed):
    rng = random.Random(seed)
    group = [record(i, rng.choice([None, *range(13)]), file_hash=rng.randrange(10)) for i in range(12)]
    # check_chain resolves a repeated file hash to the earliest occurrence.
    position = {item.file_hash: i for i, item in reversed(list(enumerate(group)))}
    topology = ChainTopology(group, position)
    for source in range(len(group)):
        seen = set()
        node = source
        while node is not None and node not in seen:
            seen.add(node)
            node = position.get(group[node].event.prev_hash)
        assert (source in topology.cyclic_nodes) == (node == source)
        assert {target for target in range(len(group)) if target != source and source in topology.earlier_reaching(target)} == seen - {source}
    # Other verifier operations resolve repeated file hashes to the last occurrence.
    by_hash = {item.file_hash: item for item in group}
    lineage = HashLineage(by_hash)
    for item in group:
        expected = legacy_lineage(by_hash, item)
        assert list(lineage.from_record(item)) == expected
        for target in group:
            assert lineage.reaches(item, target.file_hash) == any(x.file_hash == target.file_hash for x in expected)


def test_forward_links_are_not_automatically_cycles():
    group = [record(0, 1), record(1), record(2, 1)]
    topology = ChainTopology(group, {item.file_hash: i for i, item in enumerate(group)})
    assert topology.earlier_reaching(1) == {0, 2}
    assert topology.cyclic_nodes == set()
    issues = verify.check_chain([], group)
    assert [issue.code for issue in issues] == ["event_clock_skew", "chain_forked"]
    # Only the child predates its parent. The root has no predecessor and
    # must not receive the old spurious clock-skew diagnostic.
    assert group[0].event.event_id in issues[0].message


def test_fork_tip_with_hashless_cycle_terminates():
    a, b, c = record(0, 1), record(1, 0), record(2, 0)
    assert verify.fork_tips([a, b, c], DECISION) == {}
    assert sum(issue.code == "chain_broken" for issue in verify.check_chain([], [a, b, c])) == 2


def test_merge_ancestry_follows_both_resolved_versions_and_not_other_writes():
    base = record(0, write=100, action="propose")
    a = record(1, 0, write=101, action="amend")
    b = record(2, 0, write=102, action="amend")
    unrelated = record(3, 0, write=103, action="amend")
    merged = record(4, 1, write=104, action="merge", note=verify.merge_note([hash_of(101), hash_of(102)]))
    group = [base, a, b, unrelated, merged]
    by_hash = {item.file_hash: item for item in group}
    resolved = verify.resolved_merge_parents(group, DECISION)
    assert kept_event_ids(group, [merged], by_hash, resolved) == {item.event.event_id for item in [base, a, b, merged]}
    assert verify.dropped_changes(group, DECISION, hash_of(104)) == [unrelated]
    assert verify.check_merges(group) == []


def test_duplicate_event_id_cannot_be_used_as_ancestry_evidence():
    a, b = record(0, write=100), record(1, 0, write=101)
    forged = verify.HashedEvent(b.event.model_copy(update={"event_id": a.event.event_id}), b.file_hash)
    assert kept_event_ids([a, forged], [forged], {a.file_hash: a, forged.file_hash: forged}, {}) == set()


def test_ordered_chain_skips_networkx_projection():
    group = [record(i, i - 1 if i else None) for i in range(2000)]
    topology = ChainTopology(group, {item.file_hash: i for i, item in enumerate(group)})
    assert not topology.cyclic_nodes
    assert not topology.earlier_reaching(1999)
    assert "graph" not in topology.__dict__
    assert verify.check_chain([], group) == []


@pytest.mark.parametrize("note", ["", hash_of(102), verify.merge_note([hash_of(101), hash_of(102)])])
def test_merge_cannot_claim_its_own_descendant(note):
    base = record(0, write=100, action="propose")
    before = record(1, 0, write=101, action="amend")
    merge = record(2, 1, write=103, action="merge", note=note)
    lost = record(3, 2, write=102, action="approve")
    kept = record(4, 2, write=104, action="amend")
    group = [base, before, merge, lost, kept]
    assert [i.code for i in verify.check_merges(group)] == ["merge_unjustified"]
    assert lost in verify.dropped_changes(group, DECISION, hash_of(104))


def test_two_merges_cannot_bootstrap_each_others_ancestry():
    group = [record(0, write=100, action="propose"),
             record(1, 0, write=101, action="amend"),
             record(2, 0, write=102, action="amend"),
             record(3, 1, write=103, action="merge", note=verify.merge_note([hash_of(101), hash_of(105)])),
             record(4, 2, write=104, action="merge", note=verify.merge_note([hash_of(102), hash_of(106)])),
             record(5, 4, write=105, action="approve"),
             record(6, 3, write=106, action="amend")]
    assert len(verify.check_merges(group)) == 2


def test_merge_cannot_credit_an_ambiguous_input_hash():
    group = [record(0, write=100, action="propose"),
             record(1, 0, write=101, action="amend"),
             record(2, 0, write=102, action="approve"),
             record(3, 0, write=102, action="amend"),
             record(4, 1, write=103, action="merge", note=verify.merge_note([hash_of(101), hash_of(102)]))]
    assert [i.code for i in verify.check_merges(group)] == ["merge_unjustified"]


@pytest.mark.parametrize('seed', range(20))
def test_nearest_write_projection_matches_reference(seed):
    rng = random.Random(seed)
    group = [record(i, rng.choice([None, *range(30)]), write=i + 100 if rng.random() < .25 else None)
             for i in range(30)]
    by_hash = {item.file_hash: item for item in group}
    lineage = HashLineage(by_hash)
    values = {item.file_hash: change for item in group
              if (change := verify.decision_change(item.event, DECISION)) is not None}
    found = lineage.nearest_values(values)
    for item in group:
        expected = next((values[a.file_hash] for a in legacy_lineage(by_hash, item) if a.file_hash in values), None)
        assert found.get(item.file_hash) == expected


def test_converging_forks_use_one_projection(monkeypatch):
    n = 2000
    group = [record(0, action='propose', write=55)]
    group += [record(i, i - 1) for i in range(1, n)]
    group += [record(i, n - 1) for i in range(n, 2 * n)]
    def forbidden(*args):
        raise AssertionError('per-tip traversal must not run for unique hashes')
    monkeypatch.setattr(HashLineage, 'from_record', forbidden)
    assert set(verify.fork_tips(group, DECISION)) == {hash_of(55)}
