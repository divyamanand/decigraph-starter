"""Independent model of live policy reload and growing sets of decisions."""
from datetime import timedelta
from itertools import count
from pathlib import Path
from tempfile import TemporaryDirectory

from hypothesis import strategies as st
from hypothesis.stateful import Bundle, RuleBasedStateMachine, invariant, rule
import pytest
from decigraph import Decision, DecisionService
from decigraph.service import Actor, InvalidAction, PolicyViolation
from conftest import repo_snapshot
from .metrics import count_step, count_sequence
from .strategies import T0, words

PEOPLE = tuple(f"p{i}@example.com" for i in range(4))

class DynamicPolicy(RuleBasedStateMachine):
    proposals = Bundle("proposals")

    def __init__(self):
        super().__init__()
        self.tmp = TemporaryDirectory()
        self.root = Path(self.tmp.name)
        ticks = count()
        self.service = DecisionService(self.root, clock=lambda:T0+timedelta(seconds=next(ticks)))
        self.threshold = 2
        self.self_allowed = False
        self.model = {}
        self.journal = {}
        self.events = 0
        self.write_policy()

    def write_policy(self):
        (self.service.base_dir/"config.yaml").write_text(
            f"required_approvals: {self.threshold}\nallow_self_approval: {str(self.self_allowed).lower()}\n",
            encoding="utf-8")

    @rule(threshold=st.integers(1,4), self_allowed=st.booleans())
    def change_policy(self, threshold, self_allowed):
        count_step("DynamicPolicy", "change_policy")
        self.threshold, self.self_allowed = threshold, self_allowed
        self.write_policy()

    @rule(target=proposals, who=st.integers(0,3), summary=words)
    def propose(self, who, summary):
        count_step("DynamicPolicy", "propose")
        number = len(self.model)
        d = self.service.propose(Decision(id=f"dec_{number:032x}",title=f"Decision {number}",
                                        summary=summary),actor=Actor.human(PEOPLE[who])).decisions[0]
        assert d.id not in self.model
        self.model[d.id] = dict(author=who, summary=summary, status="proposed", revision=1, votes=set())
        self.events += 1
        return d.id

    @rule(identifier=proposals, who=st.integers(0,3))
    def approve(self, identifier, who):
        count_step("DynamicPolicy", "approve")
        model = self.model[identifier]
        before = repo_snapshot(self.root)
        actor = Actor.human(PEOPLE[who])
        if model["status"] != "proposed" or who in model["votes"]:
            with pytest.raises(InvalidAction):
                self.service.approve(identifier,actor=actor)
            assert repo_snapshot(self.root) == before
        elif who == model["author"] and not self.self_allowed:
            with pytest.raises(PolicyViolation):
                self.service.approve(identifier,actor=actor)
            assert repo_snapshot(self.root) == before
        else:
            self.service.approve(identifier,actor=actor)
            # An existing partial approval requires at least two independent signoffs
            # even after lowering required_approvals to one.
            needed = max(self.threshold, 2 if model["votes"] else 1)
            model["votes"].add(who)
            model["revision"] += 1
            self.events += 1
            if len(model["votes"]) >= needed:
                model["status"] = "accepted"

    @rule(identifier=proposals)
    def amend(self, identifier):
        count_step("DynamicPolicy", "amend")
        model = self.model[identifier]
        before = repo_snapshot(self.root)
        summary = model["summary"]+"x"
        actor = Actor.human(PEOPLE[model["author"]])
        if model["status"] != "proposed":
            with pytest.raises(InvalidAction):
                self.service.amend(identifier,actor=actor,summary=summary)
            assert repo_snapshot(self.root) == before
        else:
            self.service.amend(identifier,actor=actor,summary=summary)
            model["summary"],model["votes"] = summary,set()
            model["revision"] += 1
            self.events += 1

    @invariant()
    def records_and_journal_match(self):
        for identifier, m in self.model.items():
            d = self.service.get(identifier)
            assert (d.status,d.summary,d.revision)==(m["status"],m["summary"],m["revision"])
            assert {s.by for s in d.approvals}=={"human:"+PEOPLE[i] for i in m["votes"]}
        assert {p.stem for p in self.service.decisions.storage_dir.glob("dec_*.md")}==set(self.model)
        latest = {p.name:p.read_bytes() for p in self.service.journal.storage_dir.glob("*.json")}
        assert len(latest)==self.events
        assert all(latest.get(k)==v for k,v in self.journal.items())
        self.journal=latest

    def teardown(self):
        count_sequence("DynamicPolicy")
        self.tmp.cleanup()

TestDynamicPolicy = DynamicPolicy.TestCase
