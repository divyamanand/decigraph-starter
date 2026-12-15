"""A small independent lifecycle/relationship model, with append-only journal checks."""
from datetime import timedelta
from itertools import count
from pathlib import Path
from tempfile import TemporaryDirectory
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, rule, invariant
import pytest
from decigraph import Decision, DecisionService
from decigraph.service import Actor, InvalidAction, PolicyViolation, NotFound, GraphRuleViolation
from conftest import repo_snapshot
from .strategies import T0
from .metrics import count_step, count_sequence

indexes = st.integers(0,1)

class LifecycleOperations(RuleBasedStateMachine):
    def __init__(self):
        super().__init__()
        self.tmp=TemporaryDirectory()
        self.root=Path(self.tmp.name)
        ticks=count()
        self.svc=DecisionService(self.root,clock=lambda:T0+timedelta(seconds=next(ticks)))
        (self.svc.base_dir/"config.yaml").write_text(
            "allow_agent_accept: true\nallow_self_approval: true\n",encoding="utf-8")
        self.human=Actor.human("reviewer@example.com")
        self.agent=Actor.agent("bot",on_behalf_of="author@example.com")
        self.ids=[self.svc.propose(Decision(title=f"Decision {i}",summary="Use reliable storage."),
                                   actor=self.human).decisions[0].id for i in range(2)]
        self.model=[dict(status="proposed", revision=1, summary="Use reliable storage.",
                         mode=None, confirmed=False, implemented=False) for _ in self.ids]
        self.edges=set()
        self.journal={}
        self.event_count=2

    def reject_call(self, error, call):
        before=repo_snapshot(self.root)
        with pytest.raises(error):
            call()
        assert repo_snapshot(self.root)==before

    def advance(self,i,**changes):
        self.model[i].update(changes)
        self.model[i]["revision"]+=1
        self.event_count+=1

    @rule(i=indexes, agent=st.booleans())
    def accept(self,i,agent):
        count_step("LifecycleOperations", "accept")
        m=self.model[i]
        actor=self.agent if agent else self.human
        call=lambda:self.svc.accept(self.ids[i],actor=actor)
        if m["status"]!="proposed":
            self.reject_call(InvalidAction,call)
        else:
            call()
            self.advance(i,status="accepted",mode="agent" if agent else "human")

    @rule(i=indexes, agent=st.booleans())
    def confirm(self,i,agent):
        count_step("LifecycleOperations", "confirm")
        m=self.model[i]
        call=lambda:self.svc.confirm(self.ids[i],actor=self.agent if agent else self.human)
        if agent or m["status"]!="accepted" or m["mode"]!="agent" or m["confirmed"]:
            self.reject_call((PolicyViolation,InvalidAction),call)
        else:
            call()
            self.advance(i,confirmed=True)

    @rule(i=indexes, agent=st.booleans())
    def deprecate(self,i,agent):
        count_step("LifecycleOperations", "deprecate")
        m=self.model[i]
        call=lambda:self.svc.deprecate(self.ids[i],actor=self.agent if agent else self.human,reason="retired")
        if agent or m["status"] not in ("proposed","accepted","rejected"):
            self.reject_call((PolicyViolation,InvalidAction),call)
        else:
            call()
            self.advance(i,status="deprecated")

    @rule(i=indexes, agent=st.booleans())
    def correct(self,i,agent):
        count_step("LifecycleOperations", "correct")
        m=self.model[i]
        summary=m["summary"][:-1]+("!" if m["summary"].endswith(".") else ".")
        call=lambda:self.svc.correct(self.ids[i],actor=self.agent if agent else self.human,
                                      reason="punctuation only",summary=summary)
        if agent or m["status"]!="accepted":
            self.reject_call((PolicyViolation,InvalidAction),call)
        else:
            call()
            self.advance(i,summary=summary,mode="human",confirmed=False)

    @rule(i=indexes)
    def implement(self,i):
        count_step("LifecycleOperations", "implement")
        m=self.model[i]
        call=lambda:self.svc.implement(self.ids[i],actor=self.human,status="implemented",commits=["abc1234"])
        if m["status"] not in ("proposed","accepted"):
            self.reject_call(InvalidAction,call)
        elif m["implemented"]:
            before=repo_snapshot(self.root)
            assert call().event is None
            assert repo_snapshot(self.root)==before
        else:
            call()
            self.advance(i,implemented=True)

    @rule(i=indexes)
    def link(self,i):
        count_step("LifecycleOperations", "link")
        j=1-i
        edge=(i,"depends_on",j)
        call=lambda:self.svc.link(self.ids[i],"depends_on",self.ids[j],actor=self.human)
        if (j,"depends_on",i) in self.edges:
            self.reject_call(GraphRuleViolation,call)
        elif edge in self.edges:
            before=repo_snapshot(self.root)
            assert call().event is None
            assert repo_snapshot(self.root)==before
        else:
            call()
            self.edges.add(edge)
            self.event_count+=1

    @rule(i=indexes)
    def unlink(self,i):
        count_step("LifecycleOperations", "unlink")
        j=1-i
        edge=(i,"depends_on",j)
        call=lambda:self.svc.unlink(self.ids[i],"depends_on",self.ids[j],actor=self.human,reason="no longer needed")
        if edge not in self.edges:
            self.reject_call(NotFound,call)
        else:
            call()
            self.edges.remove(edge)
            self.event_count+=1

    @rule(i=indexes)
    def supersede(self,i):
        count_step("LifecycleOperations", "supersede")
        j=1-i
        call=lambda:self.svc.supersede(self.ids[i],self.ids[j],actor=self.human)
        if any(self.model[k]["status"]!="accepted" for k in (i,j)):
            self.reject_call(InvalidAction,call)
        else:
            call()
            self.edges.add((j,"supersedes",i))
            self.advance(i,status="superseded")

    @invariant()
    def authoritative_state(self):
        for i, identifier in enumerate(self.ids):
            d,m=self.svc.get(identifier),self.model[i]
            assert (d.status,d.revision,d.summary)==(m["status"],m["revision"],m["summary"])
            assert (d.approval.mode if d.approval else None)==m["mode"]
            assert bool(d.approval and d.approval.confirmed_by)==m["confirmed"]
            assert (d.implementation.status=="implemented")==m["implemented"]
            assert (d.implementation.commits==["abc1234"])==m["implemented"]
        actual={(self.ids.index(e.source_id),e.relation.value,self.ids.index(e.target_id))
                for e in self.svc.edges.list_all()}
        assert actual==self.edges
        latest={p.name:p.read_bytes() for p in self.svc.journal.storage_dir.glob("*.json")}
        assert len(latest)==self.event_count
        assert all(latest.get(k)==v for k,v in self.journal.items())
        self.journal=latest

    def teardown(self):
        count_sequence("LifecycleOperations")
        self.tmp.cleanup()

TestLifecycleOperations=LifecycleOperations.TestCase
