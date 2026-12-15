"""Generated tampering against actual Git review, not mocked findings."""
from datetime import timedelta
from itertools import count
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import shutil
from hypothesis import given, strategies as st
from decigraph import Decision, DecisionService, review
from decigraph.graph.models import Edge
from decigraph.service import Actor
from conftest import git
from .strategies import T0, words

def build(root,n):
    git(root,"init","-q","-b","main")
    git(root,"config","user.name","Asha")
    git(root,"config","user.email","asha@example.com")
    git(root,"config","commit.gpgsign","false")
    ticks=count()
    svc=DecisionService(root,clock=lambda:T0+timedelta(seconds=next(ticks)))
    actor=Actor.human("asha@example.com")
    (svc.base_dir/"config.yaml").write_text("allow_agent_accept: false\n",encoding="utf-8")
    (svc.base_dir/".gitignore").write_text("graph/index/\n.lock\n",encoding="utf-8")
    ds=[svc.propose(Decision(title=f"Decision {i}",summary="Original text"),actor=actor).decisions[0].id for i in range(n)]
    for identifier in ds:
        svc.accept(identifier,actor=actor)
    return svc,actor,ds

def commit(root,msg):
    git(root,"add","-A")
    git(root,"commit","-q","-m",msg)

@given(st.sampled_from(["delete_decision","edit_record","delete_journal","edit_journal",
                        "duplicate_event","weaken_policy","delete_conflict"]), st.integers(0,1))
def test_tampering_cannot_hide_in_review(kind,which):
    with TemporaryDirectory() as temp:
        root=Path(temp)
        svc,actor,ds=build(root,2)
        edge=svc.link(ds[0],"conflicts_with",ds[1],actor=actor).edges[0]
        commit(root,"base")
        git(root,"checkout","-q","-b","feature")
        record=svc.decisions.path_for(ds[which])
        event=sorted(svc.journal.storage_dir.glob("*.json"))[which]
        expected={"delete_decision":"decision_removed","edit_record":"accepted_content_changed",
                  "delete_journal":"journal_deleted","edit_journal":"journal_modified",
                  "duplicate_event":"journal_duplicate_event","weaken_policy":"policy_weakened",
                  "delete_conflict":"conflict_link_removed"}[kind]
        if kind=="delete_decision": record.unlink()
        elif kind=="edit_record":
            record.write_text(record.read_text(encoding="utf-8").replace("summary: Original text","summary: Changed text",1),encoding="utf-8")
        elif kind=="delete_journal": event.unlink()
        elif kind=="edit_journal":
            data=json.loads(event.read_text(encoding="utf-8"))
            data["note"]="forged note"
            event.write_text(json.dumps(data),encoding="utf-8")
        elif kind=="duplicate_event":
            shutil.copyfile(event,event.parent/("20990101T000000000000Z_"+event.name.split("_",1)[1]))
        elif kind=="weaken_policy":
            (svc.base_dir/"config.yaml").write_text("allow_agent_accept: true\n",encoding="utf-8")
        else: svc.edges.path_for(edge.edge_id).unlink()
        commit(root,"adversarial change")
        report=review.review(root,"main","HEAD")
        assert any(f.code==expected and f.new and f.level=="error" for f in report.findings),report.findings
        assert report.failed("errors")

@given(st.permutations((0,1,2,3)))
def test_old_cycle_does_not_mask_new_cycle_in_actual_review(order):
    with TemporaryDirectory() as temp:
        root=Path(temp)
        svc,_,ds=build(root,4)
        a,b,c,d=[ds[i] for i in order]
        for x,y in [(a,b),(b,a)]:
            svc.edges.create(Edge.create(x,"depends_on",y))
        commit(root,"already-invalid base")
        git(root,"checkout","-q","-b","feature")
        for x,y in [(c,d),(d,c)]:
            svc.edges.create(Edge.create(x,"depends_on",y))
        commit(root,"new independently invalid component")
        findings=[f for f in review.review(root,"main","HEAD").findings if f.code=="depends_on_cycle"]
        assert {(frozenset(f.decision_ids),f.new) for f in findings}=={
            (frozenset((a,b)),False),(frozenset((c,d)),True)}
