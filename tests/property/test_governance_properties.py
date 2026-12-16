from pathlib import Path
from tempfile import TemporaryDirectory
from hypothesis import given, strategies as st
import pytest
from decigraph import Decision, DecisionService, verify
from decigraph.service import Actor, PolicyViolation
from conftest import repo_snapshot
from .strategies import words

@given(words, st.sampled_from(["author","outsider","agent","sponsor"]))
def test_unauthorized_approval_does_not_write(summary,who):
    with TemporaryDirectory() as temp:
        root=Path(temp)
        svc=DecisionService(root)
        (svc.base_dir/"config.yaml").write_text(
            "approvers: [reviewer@example.com, author@example.com]\nallow_self_approval: false\n",
            encoding="utf-8")
        author=Actor.human("author@example.com")
        bot=Actor.agent("bot",on_behalf_of="author@example.com")
        # The author and their sponsored agent are the same principal; neither may sign.
        d=svc.propose(Decision(title="Proposal",summary=summary),actor=bot if who=="sponsor" else author).decisions[0]
        actor={"author":author,"outsider":Actor.human("other@example.com"),"agent":bot,"sponsor":author}[who]
        before=repo_snapshot(root)
        with pytest.raises(PolicyViolation):
            svc.approve(d.id,actor=actor)
        assert repo_snapshot(root)==before
        assert svc.accept(d.id,actor=Actor.human("reviewer@example.com")).decisions[0].status=="accepted"

@given(words)
def test_approval_digest_binds_content(summary):
    with TemporaryDirectory() as temp:
        svc=DecisionService(Path(temp))
        actor=Actor.human("reviewer@example.com")
        d=svc.propose(Decision(title="Decision",summary=summary),actor=actor).decisions[0]
        accepted=svc.accept(d.id,actor=actor).decisions[0]
        assert not verify.approval_issues({d.id:accepted})
        altered=accepted.model_copy(update={"summary":summary+" changed"})
        assert [(i.code,i.level,i.decision_ids) for i in verify.approval_issues({d.id:altered})]==[
            ("approval_hash_mismatch","error",(d.id,))]
