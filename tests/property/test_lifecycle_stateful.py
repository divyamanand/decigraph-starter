"""Restricted quorum model: no production policy helpers are used by the oracle."""
import hashlib
import json
from datetime import timedelta
from itertools import count
from pathlib import Path
from tempfile import TemporaryDirectory
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, rule, invariant
import pytest
from decigraph import Decision, DecisionService
from decigraph.service import Actor, InvalidAction, PolicyViolation
from conftest import repo_snapshot
from .strategies import T0
from .metrics import count_step, count_sequence

class QuorumLifecycle(RuleBasedStateMachine):
    def __init__(self):
        super().__init__()
        self.tmp = TemporaryDirectory()
        self.root = Path(self.tmp.name)
        ticks = count()
        self.svc = DecisionService(self.root, clock=lambda: T0 + timedelta(seconds=next(ticks)))
        self.svc.base_dir.mkdir(exist_ok=True)
        (self.svc.base_dir / "config.yaml").write_text(
            "required_approvals: 2\nallow_self_approval: false\n", encoding="utf-8")
        self.actors = {name: Actor.human(name+"@example.com") for name in ("author","ben","chen")}
        self.actors["agent"] = Actor.agent("bot", on_behalf_of="author@example.com")
        self.id = self.svc.propose(Decision(title="Initial proposal", summary="original"),
                                   actor=self.actors["author"]).decisions[0].id
        self.status, self.summary, self.signers, self.rev = "proposed", "original", set(), 1
        self.actions = ["propose"]

    @rule(who=st.sampled_from(["author","ben","chen","agent"]))
    def approve(self, who):
        count_step("QuorumLifecycle", "approve")
        before = repo_snapshot(self.root)
        if self.status != "proposed" or who not in ("ben","chen") or who in self.signers:
            with pytest.raises((InvalidAction, PolicyViolation)):
                self.svc.approve(self.id, actor=self.actors[who])
            assert repo_snapshot(self.root) == before
        else:
            result = self.svc.approve(self.id, actor=self.actors[who])
            self.signers.add(who)
            self.rev += 1
            if len(self.signers) == 2:
                self.status = "accepted"
            self.actions.append("accept" if self.status == "accepted" else "approve")
            assert result.decisions[0].status == self.status

    @rule()
    def amend(self):
        count_step("QuorumLifecycle", "amend")
        before = repo_snapshot(self.root)
        new = self.summary + "x"
        if self.status != "proposed":
            with pytest.raises(InvalidAction):
                self.svc.amend(self.id, actor=self.actors["ben"], summary=new)
            assert repo_snapshot(self.root) == before
        else:
            self.svc.amend(self.id, actor=self.actors["ben"], summary=new)
            self.summary, self.signers = new, set()
            self.rev += 1
            self.actions.append("amend")

    @rule()
    def reject(self):
        count_step("QuorumLifecycle", "reject")
        before = repo_snapshot(self.root)
        if self.status != "proposed":
            with pytest.raises(InvalidAction):
                self.svc.reject(self.id, actor=self.actors["ben"], reason="not suitable")
            assert repo_snapshot(self.root) == before
        else:
            self.svc.reject(self.id, actor=self.actors["ben"], reason="not suitable")
            self.status = "rejected"
            self.rev += 1
            self.actions.append("reject")

    @rule()
    def agent_accept(self):
        count_step("QuorumLifecycle", "agent_accept")
        before = repo_snapshot(self.root)
        with pytest.raises((InvalidAction, PolicyViolation)):
            self.svc.accept(self.id, actor=self.actors["agent"])
        assert repo_snapshot(self.root) == before

    @invariant()
    def records_match_model(self):
        d = self.svc.get(self.id)
        assert (d.status, d.summary, d.revision) == (self.status, self.summary, self.rev)
        assert {s.by for s in d.approvals} == {"human:"+n+"@example.com" for n in self.signers}
        payload = {"title": "Initial proposal", "summary": self.summary, "context": "",
                   "rationale": "", "alternatives": [], "consequences": []}
        expected_digest = "sha256:" + hashlib.sha256(json.dumps(
            payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
        assert all(s.content_hash == expected_digest for s in d.approvals)
        assert len(self.svc.history(self.id)) == len(self.actions)

    def teardown(self):
        count_sequence("QuorumLifecycle")
        self.tmp.cleanup()

TestQuorumLifecycle = QuorumLifecycle.TestCase
