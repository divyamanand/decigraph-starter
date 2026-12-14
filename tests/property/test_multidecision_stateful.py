"""Four-decision state machine: transitive cycle safety across arbitrary writes."""
from datetime import timedelta
from itertools import count
from pathlib import Path
from tempfile import TemporaryDirectory
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, rule, invariant
import pytest
from decigraph import Decision, DecisionService
from decigraph.service import Actor, GraphRuleViolation, NotFound
from conftest import repo_snapshot
from .strategies import T0, reachable
from .metrics import count_step, count_sequence

pairs=st.sampled_from([(a,b) for a in range(4) for b in range(4) if a!=b])

class MultiDecisionGraph(RuleBasedStateMachine):
    def __init__(self):
        super().__init__()
        self.tmp=TemporaryDirectory()
        self.root=Path(self.tmp.name)
        ticks=count()
        self.svc=DecisionService(self.root,clock=lambda:T0+timedelta(seconds=next(ticks)))
        self.actor=Actor.human("author@example.com")
        self.ids=[self.svc.propose(Decision(title=f"Decision {i}",summary="S"),actor=self.actor).decisions[0].id
                  for i in range(4)]
        self.edges=set()
        self.records=[self.svc.get(i) for i in self.ids]
        self.journal={}
        self.events=4

    @rule(pair=pairs)
    def link(self,pair):
        count_step("MultiDecisionGraph","link")
        a,b=pair
        before=repo_snapshot(self.root)
        if a in reachable(self.edges,b):
            with pytest.raises(GraphRuleViolation):
                self.svc.link(self.ids[a],"depends_on",self.ids[b],actor=self.actor)
            assert repo_snapshot(self.root)==before
        else:
            result=self.svc.link(self.ids[a],"depends_on",self.ids[b],actor=self.actor)
            if pair in self.edges:
                assert result.event is None
                assert repo_snapshot(self.root)==before
            else:
                assert result.event is not None
                self.edges.add(pair)
                self.events+=1

    @rule(pair=pairs)
    def unlink(self,pair):
        count_step("MultiDecisionGraph","unlink")
        a,b=pair
        before=repo_snapshot(self.root)
        if pair not in self.edges:
            with pytest.raises(NotFound):
                self.svc.unlink(self.ids[a],"depends_on",self.ids[b],actor=self.actor,reason="remove")
            assert repo_snapshot(self.root)==before
        else:
            self.svc.unlink(self.ids[a],"depends_on",self.ids[b],actor=self.actor,reason="remove")
            self.edges.remove(pair)
            self.events+=1

    @invariant()
    def graph_is_acyclic_and_append_only(self):
        actual={(self.ids.index(e.source_id),self.ids.index(e.target_id)) for e in self.svc.edges.list_all()}
        assert actual==self.edges
        assert all(i not in reachable(actual,i) for i in range(4))
        assert [self.svc.get(i) for i in self.ids]==self.records
        latest={p.name:p.read_bytes() for p in self.svc.journal.storage_dir.glob("*.json")}
        assert len(latest)==self.events
        assert all(latest.get(k)==v for k,v in self.journal.items())
        self.journal=latest

    def teardown(self):
        count_sequence("MultiDecisionGraph")
        self.tmp.cleanup()

TestMultiDecisionGraph=MultiDecisionGraph.TestCase
