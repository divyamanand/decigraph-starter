"""Actual Git histories; compare preserved bytes and independent unions after repair."""
from datetime import timedelta
from itertools import count
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess

from hypothesis import example, given, strategies as st
from decigraph import Decision, DecisionService, repair, review, verify
from decigraph.service import Actor
from decigraph.service.policy import DecisionPolicy
from conftest import git, merge_driver_command, repo_snapshot
from .strategies import T0

AUTHOR = Actor.human("author@example.com")
PEOPLE = tuple(Actor.human(f"reviewer{i}@example.com") for i in range(4))

def setup(root, config, *, crlf=False):
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.name", "Author")
    git(root, "config", "user.email", "author@example.com")
    git(root, "config", "commit.gpgsign", "false")
    git(root, "config", "core.autocrlf", "true" if crlf else "false")
    git(root, "config", "merge.decigraph.driver", merge_driver_command())
    # The merge contract requires a committed common ancestor. Use a strictly
    # increasing clock so random event IDs cannot reorder same-time writes.
    ticks = count()
    svc = DecisionService(root, clock=lambda:T0+timedelta(seconds=next(ticks)))
    (svc.base_dir / ".gitattributes").write_text(
        "decisions/dec_*.md merge=decigraph\ngraph/edges/edge_*.json merge=decigraph\n",
        encoding="utf-8")
    (svc.base_dir / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    (svc.base_dir / "config.yaml").write_text(config, encoding="utf-8")
    return svc

def commit(root, message):
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", message)

def branch(root, i, *, offset=None):
    git(root, "checkout", "-q", "-b", f"side{i}", "main")
    ticks = count(100*(i+1) if offset is None else offset)
    return DecisionService(root, clock=lambda:T0+timedelta(seconds=next(ticks)))

def journal_bytes(root):
    return {p.name:p.read_bytes() for p in (root/".decisions"/"journal").glob("*.json")}

def journal_blobs(root):
    """Exact committed object identities, unaffected by checkout text filters."""
    listing = git(root, "ls-tree", "-r", "HEAD", "--", ".decisions/journal")
    return {line.split("\t", 1)[1]: line.split("\t", 1)[0].split()[2]
            for line in listing.splitlines()}

def remember_blobs(root, recorded):
    current = journal_blobs(root)
    assert all(recorded[k] == v for k, v in current.items() if k in recorded)
    recorded.update(current)

def assert_preserved_blobs(root, recorded):
    current = journal_blobs(root)
    assert all(current.get(k) == v for k, v in recorded.items())

def repaired(root):
    before = journal_bytes(root)
    plan = repair.plan(root)
    assert plan and all(p.action == "merge" for p in plan)
    svc = DecisionService(root)
    events = repair.apply(root, plan, PEOPLE[0], DecisionPolicy.load(svc.base_dir),
                          now=T0+timedelta(days=1))
    assert events
    after = journal_bytes(root)
    assert all(after[k] == v for k,v in before.items())
    assert len(after) == len(before)+len(events)
    assert review.verify_worktree(root).ok
    assert repair.plan(root) == []
    assert repair.apply(root, [], PEOPLE[0], DecisionPolicy.load(svc.base_dir)) == []
    assert journal_bytes(root) == after

@given(st.permutations((0,1,2)), st.booleans(), st.booleans())
@example(order=[0,1,2], incremental=False, crlf=True)
@example(order=[0,1,2], incremental=False, crlf=False)
def test_three_branch_implementation_union_and_repair(order, incremental, crlf):
    with TemporaryDirectory() as temp:
        root = Path(temp)
        svc = setup(root, "allow_self_approval: false\n", crlf=crlf)
        d = svc.propose(Decision(title="Storage",summary="Use durable storage"),actor=AUTHOR).decisions[0]
        svc.accept(d.id,actor=PEOPLE[0])
        commit(root,"base")
        # Every branch must descend from the actual accepted baseline, not an
        # uncommitted proposal snapshot. Verify that precondition explicitly.
        base_state = review.worktree_state(root, ".decisions")
        base_events = verify.group_by_primary(base_state.hashed_events())[d.id]
        assert [e.event.action for e in base_events] == ["propose", "accept"]
        assert base_events[1].event.prev_hash == base_events[0].file_hash
        accepted_event_hash = base_events[1].file_hash
        original = {}
        expected = {f"c{i+1:07x}" for i in range(3)}
        for i in range(3):
            svc = branch(root,i)
            svc.implement(d.id,actor=AUTHOR,commits=[f"c{i+1:07x}"],status="implemented")
            svc.comment(d.id,actor=AUTHOR,text=f"branch {i}")
            commit(root,f"side {i}")
            branch_state = review.worktree_state(root, ".decisions")
            branch_events = verify.group_by_primary(branch_state.hashed_events())[d.id]
            assert branch_events[2].event.action == "implement"
            assert branch_events[2].event.prev_hash == accepted_event_hash
            remember_blobs(root, original)
        git(root,"checkout","-q",f"side{order[0]}")
        for pos,i in enumerate(order[1:]):
            git(root,"merge","-q","--no-edit",f"side{i}")
            if incremental or pos==1:
                repaired(root)
                commit(root,"repair")
        final = DecisionService(root).get(d.id)
        assert set(final.implementation.commits) == expected
        assert final.status == "accepted" and final.summary == d.summary
        assert_preserved_blobs(root, original)
        assert len([e for e in DecisionService(root).journal.list_all() if e.action=="comment"])==3
        # A fresh clone has no local merge notes, witness or journal cache.
        # It must recover the same authoritative head and permit a later append.
        with TemporaryDirectory() as clone_dir:
            clone = Path(clone_dir) / "clone"
            git(root, "clone", "-q", str(root), str(clone))
            from decigraph.integrity import file_hash
            svc = DecisionService(root)
            expected_head = svc.journal.previous_hash(d.id)
            assert expected_head is not None
            fresh = DecisionService(clone, clock=lambda: T0 - timedelta(hours=1))
            assert fresh.journal.previous_hash(d.id) == expected_head
            assert fresh.journal.scan_previous_hash(d.id) == expected_head
            assert review.verify_worktree(clone).ok
            new_event = fresh.comment(d.id, actor=AUTHOR, text="Fresh clone append").event
            assert new_event.prev_hash == expected_head
            assert fresh.journal.previous_hash(d.id) == file_hash(fresh.journal.path_for(new_event))
            assert review.verify_worktree(clone).ok

@given(st.integers(2,3), st.permutations((0,1)), st.booleans())
@example(threshold=2, order=[0,1], crlf=True)
def test_approval_union_respects_quorum_and_repair(threshold,order,crlf):
    with TemporaryDirectory() as temp:
        root=Path(temp)
        svc=setup(root,f"required_approvals: {threshold}\nallow_self_approval: false\n",crlf=crlf)
        d=svc.propose(Decision(title="Payment approval",summary="Two independent branches"),actor=AUTHOR).decisions[0]
        commit(root,"base")
        originals={}
        for i in range(2):
            svc=branch(root,i)
            signed=svc.approve(d.id,actor=PEOPLE[i]).decisions[0]
            assert signed.status=="proposed"
            commit(root,f"approval {i}")
            remember_blobs(root, originals)
        git(root,"checkout","-q",f"side{order[0]}")
        git(root,"merge","-q","--no-edit",f"side{order[1]}")
        merged=DecisionService(root).get(d.id)
        assert {s.by for s in merged.approvals}=={PEOPLE[i].label() for i in range(2)}
        assert merged.status==("accepted" if threshold==2 else "proposed")
        repaired(root)
        assert DecisionService(root).get(d.id)==merged
        commit(root,"repair")
        assert_preserved_blobs(root, originals)

@given(st.booleans())
def test_repair_cannot_silently_overrule_rejection(keep_accept):
    with TemporaryDirectory() as temp:
        root=Path(temp)
        svc=setup(root,"allow_self_approval: false\n")
        d=svc.propose(Decision(title="Proposal",summary="Require agreement"),actor=AUTHOR).decisions[0]
        commit(root,"base")
        # Deliberately make the competing accept newer: a kept rejection must
        # explicitly record the discarded accept rather than supersede an older status.
        branch(root,0,offset=200).accept(d.id,actor=PEOPLE[0])
        commit(root,"accept")
        branch(root,1,offset=100).reject(d.id,actor=PEOPLE[1],reason="not acceptable")
        commit(root,"reject")
        git(root,"checkout","-q","side0")
        merge=subprocess.run(["git","-C",str(root),"merge","--no-edit","side1"],capture_output=True,timeout=120)
        assert merge.returncode!=0
        git(root,"checkout","--ours" if keep_accept else "--theirs","--",f".decisions/decisions/{d.id}.md")
        commit(root,"explicit resolution")
        before=repo_snapshot(root)
        items=repair.plan(root)
        assert len(items)==1
        if keep_accept:
            assert items[0].action=="refuse"
            svc=DecisionService(root)
            assert not repair.apply(root,items,PEOPLE[0],DecisionPolicy.load(svc.base_dir))
            assert repo_snapshot(root)==before
            acknowledged=repair.plan(root,acknowledge=True,keep_over_rejection=(d.id,))
            assert len(acknowledged)==1 and acknowledged[0].action=="relink"
        else:
            assert items[0].action=="relink"
            svc=DecisionService(root)
            repair.apply(root,items,PEOPLE[0],DecisionPolicy.load(svc.base_dir),now=T0+timedelta(days=1))
            assert DecisionService(root).get(d.id).status=="rejected"
            assert review.verify_worktree(root).ok
            assert any(i.code=="merge_dropped_change_recorded" for i in review.verify_worktree(root).issues)
            commit(root,"repair")
            assert any(f.code=="merge_choice_recorded" for f in review.review(root,"main","HEAD").findings)
