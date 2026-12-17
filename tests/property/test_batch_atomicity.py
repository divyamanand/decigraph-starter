"""Batch proposal contract and service-level filesystem failure injection."""
from datetime import timedelta
from itertools import count
from pathlib import Path
from tempfile import TemporaryDirectory
from hypothesis import given, strategies as st
import pytest
from decigraph import Decision, DecisionService, review
from decigraph.service import Actor, GraphRuleViolation
from decigraph.repositories.errors import DecisionAlreadyExists
from decigraph.service import unit_of_work
from conftest import repo_snapshot
from .strategies import T0, statuses

AUTHOR = Actor.human("author@example.com")

def record(i, status="proposed"):
    return Decision(id=f"dec_{i:032x}",title=f"Decision {i}",summary="S",status=status,
                    decided_by="human:someone@example.com" if status in ("accepted","rejected") else None,
                    decided_at=T0 if status in ("accepted","rejected") else None,
                    created_at=T0,updated_at=T0)

def service(root):
    ticks=count()
    return DecisionService(root,clock=lambda:T0+timedelta(seconds=next(ticks)))

@given(st.lists(st.tuples(st.integers(0,5),statuses),min_size=1,max_size=7),st.booleans())
def test_batch_duplicate_handling_and_proposal_reset(spec,skip):
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        svc=service(root)
        svc.propose(record(0),actor=AUTHOR)
        batch=[record(i,status) for i,status in spec]
        seen={0}
        expected=[]
        duplicate=False
        for i,_ in spec:
            if i in seen:
                duplicate=True
            else:
                seen.add(i)
                expected.append(record(i).id)
        before=repo_snapshot(root)
        if duplicate and not skip:
            with pytest.raises(DecisionAlreadyExists):
                svc.propose_many(batch,actor=AUTHOR,skip_existing=skip)
            assert repo_snapshot(root)==before
        else:
            result=svc.propose_many(batch,actor=AUTHOR,skip_existing=skip)
            assert [d.id for d in result.decisions]==expected
            for d in result.decisions:
                assert d.status=="proposed" and d.revision==1
                assert d.proposed_by==AUTHOR.label()
                assert d.decided_by is None and d.approval is None and not d.approvals
            assert len(svc.journal.list_all())==1+len(expected)
            assert review.verify_worktree(root).ok
            if not expected:
                assert result.event is None and repo_snapshot(root)==before

@given(st.integers(2,5),st.data())
def test_bulk_cycle_and_partial_write_do_not_persist(length,data):
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        svc=service(root)
        # Baseline existing decision and history must survive both failures.
        svc.propose(record(0),actor=AUTHOR)
        batch=[record(i) for i in range(1,length+1)]
        chain=[(a.id,b.id) for a,b in zip(batch,batch[1:])]
        before=repo_snapshot(root)
        with pytest.raises(GraphRuleViolation):
            svc.propose_many(batch,actor=AUTHOR,supersedes=chain+[(batch[-1].id,batch[0].id)])
        assert repo_snapshot(root)==before
        failure=data.draw(st.integers(1,2*length+len(chain)),label="write index")
        calls=0
        original=unit_of_work.os.replace
        # os is shared by every imported module. The preflight can save an
        # advisory cache with os.replace before UnitOfWork starts. Count only
        # staged replacements of canonical records, never cache/index writes.
        canonical_dirs = {svc.decisions.storage_dir, svc.edges.storage_dir,
                          svc.journal.storage_dir}
        def replace(a,b):
            nonlocal calls
            if Path(a).name.startswith(".uow.") and Path(b).parent in canonical_dirs:
                calls+=1
                if calls==failure:
                    raise OSError("generated service write fault")
            return original(a,b)
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(unit_of_work.os,"replace",replace)
            with pytest.raises(OSError,match="generated service write fault") as err:
                svc.propose_many(batch,actor=AUTHOR,supersedes=chain)
        assert calls==failure
        assert not err.value.unrestored
        assert repo_snapshot(root)==before
        assert review.verify_worktree(root).ok
        recovered=svc.propose_many(batch,actor=AUTHOR,supersedes=chain)
        assert {d.id for d in recovered.decisions}=={d.id for d in batch}
        assert len(recovered.edges)==len(chain)
        assert review.verify_worktree(root).ok
