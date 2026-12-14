"""Independent policy models over explicit finite domains and real service writes."""
from datetime import timedelta
from itertools import count
from pathlib import Path
from tempfile import TemporaryDirectory
from hypothesis import given, strategies as st
import pytest
from decigraph import Decision, DecisionService, Scope
from decigraph.service import Actor, InvalidAction, PolicyViolation
from decigraph.repositories.errors import RevisionConflict
from decigraph.service.policy import DecisionPolicy
from conftest import repo_snapshot
from .strategies import T0, words

people=tuple(f"p{i}@example.com" for i in range(4))
members=st.sets(st.sampled_from(people),min_size=1)
subsets=st.sets(st.integers(0,2),min_size=1)

@given(st.lists(members,min_size=3,max_size=3),subsets,st.sampled_from(people),st.booleans())
def test_scope_authority_is_intersection(lists, selected, principal, agent):
    paths=[f"src/domain{i}" for i in range(3)]
    policy=DecisionPolicy(path_approvers=[{"path":p,"approvers":sorted(a)} for p,a in zip(paths,lists)])
    scope=Scope(paths=[paths[i]+"/file.py" for i in sorted(selected)])
    actor=Actor.agent("bot",on_behalf_of=principal) if agent else Actor.human(principal)
    expected=all(principal in lists[i] for i in selected)
    if expected:
        policy.check_scope("accept",actor,scope)
    else:
        with pytest.raises(PolicyViolation):
            policy.check_scope("accept",actor,scope)

@given(st.integers(2,4),st.lists(st.integers(0,3),min_size=1,max_size=12))
def test_retirement_requires_distinct_authorized_voters(threshold,attempts):
    with TemporaryDirectory() as temp:
        root=Path(temp)
        ticks=count()
        svc=DecisionService(root,clock=lambda:T0+timedelta(seconds=next(ticks)))
        (svc.base_dir/"config.yaml").write_text(
            f"required_approvals: {threshold}\nretire_requires_quorum: true\nallow_self_approval: false\n"
            +"approvers: ["+", ".join(people)+"]\n",encoding="utf-8")
        d=svc.propose(Decision(title="Control",summary="Keep quorum"),actor=Actor.human("author@example.com")).decisions[0]
        for person in people[:threshold]:
            svc.approve(d.id,actor=Actor.human(person))
        assert svc.get(d.id).status=="accepted"
        voters=set()
        for i in attempts:
            before=repo_snapshot(root)
            actor=Actor.human(people[i])
            if len(voters)>=threshold:
                with pytest.raises(InvalidAction):
                    svc.deprecate(d.id,actor=actor,reason="retire")
                assert repo_snapshot(root)==before
                continue
            repeated=i in voters
            result=svc.deprecate(d.id,actor=actor,reason="retire")
            voters.add(i)
            expected="deprecated" if len(voters)>=threshold else "accepted"
            assert svc.get(d.id).status==expected
            if repeated:
                assert result.event is None
                assert repo_snapshot(root)==before
            else:
                assert result.event is not None
            if expected=="accepted":
                assert any(w.code=="awaiting_retire_approvals" for w in result.warnings)
                assert svc.retire_votes(d.id)=={"human:"+people[j] for j in voters}
                before=repo_snapshot(root)
                with pytest.raises(PolicyViolation):
                    svc.deprecate(d.id,actor=Actor.human("outsider@example.com"),reason="retire")
                assert repo_snapshot(root)==before

@given(words,st.integers(1,6),st.integers(1,5))
def test_stale_revision_cannot_overwrite_or_append(summary,updates,delta):
    with TemporaryDirectory() as temp:
        root=Path(temp)
        ticks=count()
        svc=DecisionService(root,clock=lambda:T0+timedelta(seconds=next(ticks)))
        actor=Actor.human(people[0])
        d=svc.propose(Decision(title="Revision check",summary=summary),actor=actor).decisions[0]
        for i in range(updates):
            svc.amend(d.id,actor=actor,summary=summary+str(i))
        current=svc.get(d.id)
        before=repo_snapshot(root)
        with pytest.raises(RevisionConflict):
            svc.amend(d.id,actor=actor,summary="stale write",expected_revision=max(0,current.revision-delta))
        assert repo_snapshot(root)==before
        assert svc.get(d.id)==current
