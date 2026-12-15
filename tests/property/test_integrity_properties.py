from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from hypothesis import given, strategies as st
import pytest
from decigraph import verify
from decigraph.graph.journal import HashLineage
from decigraph.service import Actor
from decigraph.service.journal import JournalEvent, RecordChange
from decigraph.service.unit_of_work import UnitOfWork
from decigraph.service import unit_of_work
from .strategies import T0, ids

def h(i):
    return f"sha256:{i:064x}"

def event(i, predecessor, identifier, written=None):
    return verify.HashedEvent(JournalEvent(event_id=f"evt_{i:032x}", timestamp=T0+timedelta(seconds=i),
        actor=Actor.human("author@example.com"), action="amend" if i else "propose",
        decision_ids=[identifier], prev_hash=None if predecessor is None else h(predecessor),
        changes=[] if written is None else [RecordChange(record_id=identifier, kind="decision",
            change="updated" if i else "created", after_hash=h(written))]), h(i))

@given(st.lists(st.one_of(st.none(), st.integers(0, 12)), min_size=1, max_size=10), ids)
def test_lineage_terminates_and_matches_pointer_walk(parents, identifier):
    events = [event(i,p,identifier) for i,p in enumerate(parents)]
    lookup = {e.file_hash:e for e in events}
    lineage = HashLineage(lookup)
    for start in events:
        expected, seen, current = [], set(), start
        while current is not None and current.file_hash not in seen:
            expected.append(current)
            seen.add(current.file_hash)
            current = lookup.get(current.event.prev_hash)
        assert list(lineage.from_record(start)) == expected

@given(st.integers(2, 12), st.data(), ids)
def test_missing_chain_link_is_error(length, data, identifier):
    events = [event(i, i-1 if i else None, identifier) for i in range(length)]
    assert not [i for i in verify.check_chain([], events) if i.level=="error"]
    removed = data.draw(st.integers(0,length-2))
    corrupt = events[:removed]+events[removed+1:]
    assert "chain_broken" in {i.code for i in verify.check_chain([],corrupt) if i.level=="error"}

@given(ids, st.integers(1, 1000))
def test_record_hash_mismatch_and_deletion(identifier, value):
    e = event(0, None, identifier, written=value)
    assert not [i for i in verify.verify_history([e], {identifier:h(value)}).issues if i.level=="error"]
    assert "hash_mismatch" in {i.code for i in verify.verify_history([e], {identifier:h(value+1)}).issues}
    assert "decision_missing" in {i.code for i in verify.verify_history([e], {}).issues}

@given(st.integers(1, 8), st.data())
def test_partial_write_rollback(n, data):
    failure = data.draw(st.integers(1,n))
    with TemporaryDirectory() as temp:
        root = Path(temp)
        paths = [root/f"{i}.txt" for i in range(n)]
        for p in paths[::2]:
            p.write_text("original",encoding="utf-8")
        snapshot = lambda: {p.name:p.read_bytes() for p in root.iterdir()}
        before = snapshot()
        work = UnitOfWork()
        for p in paths:
            work.write(p,"changed")
        real, calls = unit_of_work.os.replace, 0
        def replace(a,b):
            nonlocal calls
            calls += 1
            if calls == failure:
                raise OSError("injected write failure")
            return real(a,b)
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(unit_of_work.os,"replace",replace)
            with pytest.raises(OSError,match="injected write failure") as err:
                work.commit()
        assert err.value.unrestored == []
        assert snapshot() == before

@given(st.integers(2,8), st.data())
def test_valid_forks_and_duplicate_identity_cannot_prove_ancestry(n,data):
    from decigraph.graph.journal import kept_event_ids
    parents=[None]+[data.draw(st.integers(0,i-1)) for i in range(1,n)]
    group=[event(i,p,"dec_a",written=100+i) for i,p in enumerate(parents)]
    assert not [i for i in verify.check_chain([],group) if i.level=="error"]
    tip=group[-1]
    expected=set()
    pos=n-1
    while pos is not None:
        expected.add(group[pos].event.event_id)
        pos=parents[pos]
    lookup={v.file_hash:v for v in group}
    assert kept_event_ids(group,[tip],lookup,{},"merge")==expected
    forged=verify.HashedEvent(tip.event.model_copy(update={"event_id":group[0].event.event_id}),tip.file_hash)
    assert not kept_event_ids([*group[:-1],forged],[forged],{**lookup,forged.file_hash:forged},{},"merge")

@given(st.integers(2,6), st.data())
def test_rollback_failure_reports_precisely_unrestored_file(n,data):
    # Existing files only, fail the final write, then independently fail one backup restore.
    unrestored=data.draw(st.integers(0,n-2))
    with TemporaryDirectory() as temp:
        root=Path(temp)
        paths=[root/f"{i}.txt" for i in range(n)]
        for p in paths:
            p.write_text("original",encoding="utf-8")
        work=UnitOfWork()
        for p in paths:
            work.write(p,"changed")
        real_replace,real_copy=unit_of_work.os.replace,unit_of_work.shutil.copy2
        calls=0
        def replace(a,b):
            nonlocal calls
            calls+=1
            if calls==n:
                raise OSError("primary write failed")
            return real_replace(a,b)
        def copy(a,b,*args,**kwargs):
            if Path(b)==paths[unrestored] and calls==n:
                raise OSError("rollback failed")
            return real_copy(a,b,*args,**kwargs)
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(unit_of_work.os,"replace",replace)
            patch.setattr(unit_of_work.shutil,"copy2",copy)
            with pytest.raises(OSError,match="primary write failed") as err:
                work.commit()
        assert err.value.unrestored==[paths[unrestored]]
        assert {p.name:p.read_text() for p in root.iterdir()}=={
            p.name:"changed" if i==unrestored else "original" for i,p in enumerate(paths)}
