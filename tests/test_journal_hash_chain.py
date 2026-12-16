"""A3: every new event carries after_hash (file bytes) and prev_hash (per-decision chain).

Chain semantics, as documented in decigraph.service.journal: the chain hangs off an
event's primary decision (decision_ids[0]) and is verifiable per branch tip. After two
branches merge, a decision may have two events with the same prev_hash (a fork); each
branch tip on its own is a linear chain. Verification itself is not implemented here;
the helpers below only show what a verifier would see.
"""
import json
from datetime import datetime, timedelta, timezone
from itertools import count
from pathlib import Path

import pytest

from conftest import decision, git
from decigraph.integrity import file_hash
from decigraph.service import Actor, DecisionService
from decigraph.service.journal import JournalRepository

START = datetime(2026, 11, 18, 10, 0, tzinfo=timezone.utc)


def clocked(root, offset=0):
    ticks = count(offset)
    return DecisionService(root, clock=lambda: START + timedelta(seconds=next(ticks)))


def event_files(root):
    """(path, event) for every journal event, oldest first."""
    repo = JournalRepository(Path(root) / ".decisions")
    return [(repo.path_for(event), event) for event in repo.list_all()]


def record_path(root, change):
    svc = DecisionService(root)
    if change.kind == "decision":
        return svc.decisions.path_for(change.record_id)
    return svc.edges.path_for(change.record_id)


def chains(root):
    """primary decision id -> [(path, event)] in order, as a verifier reading this tree would group them."""
    grouped = {}
    for path, event in event_files(root):
        for identifier in event.stream_bindings():
            grouped.setdefault(identifier, []).append((path, event))
    return grouped


def assert_chain_ok(root):
    for primary, items in chains(root).items():
        previous = None
        for path, event in items:
            assert event.content_parent(primary) == previous, f"{path.name}: chain broken for {primary}"
            previous = file_hash(path)


def assert_new_events_hashed(root, known_before):
    new = [(p, e) for p, e in event_files(root) if p.name not in known_before]
    assert new, "command wrote no event"
    for path, event in new:
        assert event.schema_version in {"1.1", "1.3"}
        for change in event.changes:
            if change.change == "deleted":
                assert change.after_hash is None
            else:
                assert change.after_hash == file_hash(record_path(root, change))
    return new


@pytest.fixture
def svc(tmp_path):
    return clocked(tmp_path)


def test_every_command_writes_hashes(tmp_path, svc):
    alice, bob = Actor.human("alice"), Actor.human("bob")
    agent = Actor.agent("claude-code")
    seen = set()

    def step(fn):
        result = fn()
        new = assert_new_events_hashed(tmp_path, seen)
        seen.update(path.name for path, _ in event_files(tmp_path))
        assert_chain_ok(tmp_path)
        return result, new

    ids = []
    for title in ("First", "Second", "Third", "Fourth"):
        result, _ = step(lambda t=title: svc.propose(decision(t), actor=alice))
        ids.append(result.decisions[0].id)
    a, b, c, d = ids
    step(lambda: svc.amend(a, actor=alice, summary="Changed"))
    step(lambda: svc.comment(a, actor=bob, text="looks fine"))
    step(lambda: svc.approve(a, actor=bob))
    step(lambda: svc.accept(b, actor=bob))
    step(lambda: svc.implement(b, actor=alice, commits=["abc1234"]))
    step(lambda: svc.reject(c, actor=bob, reason="no"))
    step(lambda: svc.link(a, "related_to", b, actor=alice))
    step(lambda: svc.unlink(a, "related_to", b, actor=alice))
    step(lambda: svc.accept(d, actor=agent))
    step(lambda: svc.confirm(d, actor=bob))
    step(lambda: svc.deprecate(c, actor=alice, reason="old"))
    step(lambda: svc.supersede(b, decision("Replacement"), actor=bob))
    step(lambda: svc.deprecate(a, actor=alice, reason="gone"))

    # Per-decision chains: first event has no prev_hash, later ones link back.
    for identifier, items in chains(tmp_path).items():
        assert items[0][1].content_parent(identifier) is None
        assert all(e.content_parent(identifier) is not None for _, e in items[1:])
    # The deletion event (unlink) carries no after_hash for the removed edge.
    unlink = [e for _, e in event_files(tmp_path) if e.action == "unlink"][0]
    assert [change.after_hash for change in unlink.changes] == [None]


def test_supersede_existing_decision_hashes_both(tmp_path, svc):
    alice, bob = Actor.human("alice"), Actor.human("bob")
    old = svc.accept(svc.propose(decision("Old"), actor=alice).decisions[0].id, actor=bob).decisions[0].id
    new = svc.accept(svc.propose(decision("New"), actor=alice).decisions[0].id, actor=bob).decisions[0].id
    seen = {p.name for p, _ in event_files(tmp_path)}
    svc.supersede(old, new, actor=bob)
    [(path, event)] = assert_new_events_hashed(tmp_path, seen)
    assert {c.kind for c in event.changes} == {"decision", "edge"}
    assert event.prev_hash is not None
    assert_chain_ok(tmp_path)


def test_no_op_and_failed_commands_write_no_event(tmp_path, svc):
    alice = Actor.human("alice")
    one = svc.propose(decision("One"), actor=alice).decisions[0].id
    two = svc.propose(decision("Two"), actor=alice).decisions[0].id
    svc.link(one, "related_to", two, actor=alice)
    before = len(event_files(tmp_path))
    svc.link(one, "related_to", two, actor=alice)
    with pytest.raises(Exception):
        svc.reject(one, actor=alice, reason="")
    assert len(event_files(tmp_path)) == before


def test_prev_hash_is_hash_of_previous_event_file_bytes(tmp_path, svc):
    alice = Actor.human("alice")
    one = svc.propose(decision("One"), actor=alice).decisions[0].id
    svc.comment(one, actor=alice, text="hi")
    (p1, _), (_, e2) = chains(tmp_path)[one]
    assert e2.prev_hash == file_hash(p1)
    # CRLF checkouts (autocrlf) must not change the hash.
    p1.write_bytes(p1.read_bytes().replace(b"\n", b"\r\n"))
    assert file_hash(p1) == e2.prev_hash


def test_legacy_event_is_linked_to_by_the_next_one(tmp_path, svc):
    alice = Actor.human("alice")
    one = svc.propose(decision("One"), actor=alice).decisions[0].id
    path, _ = chains(tmp_path)[one][0]
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["schema_version"] = "1.0"
    raw.pop("prev_hash", None)
    for change in raw["changes"]:
        change.pop("after_hash", None)
    path.write_text(json.dumps(raw, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    svc.comment(one, actor=alice, text="after legacy")
    [(_, legacy), (_, new)] = chains(tmp_path)[one]
    assert legacy.prev_hash is None and legacy.schema_version == "1.0"
    assert new.prev_hash == file_hash(path)


def test_two_branches_merge_by_file_union_and_fork_is_visible(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    for key, value in (("user.email", "a@example.com"), ("user.name", "A"), ("commit.gpgsign", "false")):
        git(root, "config", key, value)
    alice, bob = Actor.human("alice"), Actor.human("bob")
    dec = clocked(root).propose(decision("Shared"), actor=alice).decisions[0].id
    # What `decigraph init` sets up: graph.json is a generated cache and is never committed.
    (root / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n*.tmp\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "base")
    base_hash = file_hash(chains(root)[dec][0][0])

    git(root, "checkout", "-qb", "branch-a")
    clocked(root, 100).comment(dec, actor=alice, text="from A")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "a")
    git(root, "checkout", "-q", "main")
    git(root, "checkout", "-qb", "branch-b")
    clocked(root, 200).comment(dec, actor=bob, text="from B")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "b")

    # Each branch tip on its own is a linear, intact chain.
    for branch in ("branch-a", "branch-b"):
        git(root, "checkout", "-q", branch)
        assert_chain_ok(root)
        assert len(chains(root)[dec]) == 2

    # Plain merge, no conflicts: the events are separate files.
    git(root, "checkout", "-q", "branch-b")
    git(root, "merge", "-q", "--no-edit", "branch-a")
    assert git(root, "status", "--porcelain").strip() == ""

    # What a verifier sees at the merged tip: both new events point at the same predecessor.
    items = chains(root)[dec]
    assert len(items) == 3
    assert items[0][1].prev_hash is None
    forked = [e for _, e in items[1:]]
    assert {e.prev_hash for e in forked} == {base_hash}
    assert {e.note for e in forked} == {"from A", "from B"}
    # Every prev_hash still resolves to an event that exists, and every after_hash matches disk.
    known = {file_hash(p) for p, _ in items}
    assert all(e.prev_hash in known for _, e in items[1:])
    assert_new_events_hashed(root, set())
    # The next write cannot choose a sibling by filename. Acknowledge both tips.
    from decigraph import repair
    from decigraph.service.errors import InvalidAction
    from decigraph.service.policy import DecisionPolicy
    import pytest
    with pytest.raises(InvalidAction, match="ambiguous"):
        clocked(root, 300).comment(dec, actor=alice, text="before repair")
    expected = {file_hash(p) for p, _ in items[1:]}
    [joined] = repair.apply(root, repair.plan(root, acknowledge=True), alice,
                            DecisionPolicy.load(root / ".decisions"))
    assert set(joined.join_parents) == expected
    service = clocked(root, 300)
    last = service.comment(dec, actor=alice, text="after merge").event
    assert last.prev_hash == file_hash(service.journal.path_for(joined))
