"""Multi-person sign-off: quorum, approver lists, self-approval and what resets approvals."""
import pytest
from decigraph import Decision
from decigraph.service import Actor, InvalidAction, PolicyViolation
from conftest import repo_snapshot

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")
CHEN = Actor.human("chen@example.com")
AGENT = Actor.agent("claude-code", on_behalf_of="asha@example.com")


def configure(service, text):
    (service.base_dir / "config.yaml").write_text(text, encoding="utf-8")


def propose(service, actor=ASHA, title="Use PostgreSQL"):
    return service.propose(Decision(title=title, summary="S"), actor=actor).decisions[0]


def test_single_approval_accepts_and_records_the_signer(service):
    d = propose(service)
    result = service.accept(d.id, actor=BEN, note="looks right")
    saved = result.decisions[0]
    assert saved.status == "accepted" and saved.decided_by == "human:ben@example.com"
    assert [(s.by, s.name, s.note) for s in saved.approvals] == [("human:ben@example.com", "Ben Okoro", "looks right")]
    assert saved.approval.mode == "human" and result.warnings == []


def test_quorum_keeps_decision_proposed_until_enough_people_approve(service):
    configure(service, "required_approvals: 2\n")
    d = propose(service)
    first = service.approve(d.id, actor=ASHA)
    assert first.decisions[0].status == "proposed"
    assert [w.code for w in first.warnings] == ["awaiting_approvals"] and "1 of 2" in first.warnings[0].message
    with pytest.raises(InvalidAction, match="already approved"):
        service.approve(d.id, actor=ASHA)
    second = service.accept(d.id, actor=BEN)            # accept is that person's approval
    saved = second.decisions[0]
    assert saved.status == "accepted" and saved.decided_by == "human:ben@example.com"
    assert [s.by for s in saved.approvals] == ["human:asha@example.com", "human:ben@example.com"]
    assert [e.action for e in service.history(d.id)] == ["propose", "approve", "accept"]
    with pytest.raises(InvalidAction, match="it is accepted"):
        service.approve(d.id, actor=CHEN)


def test_agents_cannot_approve_and_cannot_bypass_a_quorum(service):
    d = propose(service, actor=AGENT)
    with pytest.raises(PolicyViolation, match="Only a human"):
        service.approve(d.id, actor=AGENT)
    configure(service, "required_approvals: 2\n")
    before = repo_snapshot(service.repository_root)
    with pytest.raises(PolicyViolation, match="2 human approvals"):
        service.accept(d.id, actor=AGENT)
    with pytest.raises(PolicyViolation, match="2 human approvals"):
        service.supersede(d.id, Decision(title="Other", summary="S"), actor=AGENT)
    assert repo_snapshot(service.repository_root) == before


def test_approver_list_restricts_who_decides_but_not_who_proposes(service):
    configure(service, "approvers: [Asha@Example.com]\n")
    d = propose(service, actor=BEN)
    for call in (lambda: service.accept(d.id, actor=BEN), lambda: service.approve(d.id, actor=BEN),
                 lambda: service.reject(d.id, actor=BEN, reason="no")):
        with pytest.raises(PolicyViolation, match="not listed under approvers"):
            call()
    service.comment(d.id, actor=BEN, text="please look")
    assert service.accept(d.id, actor=ASHA).decisions[0].status == "accepted"


def test_self_approval_can_be_forbidden(service):
    configure(service, "allow_self_approval: false\n")
    d = propose(service, actor=ASHA)
    with pytest.raises(PolicyViolation, match="their own proposals"):
        service.accept(d.id, actor=ASHA)
    assert service.accept(d.id, actor=BEN).decisions[0].status == "accepted"


def test_amending_a_proposal_drops_approvals_unless_only_the_review_date_moved(service):
    from datetime import date
    configure(service, "required_approvals: 2\n")
    d = propose(service)
    service.approve(d.id, actor=ASHA)
    dated = service.amend(d.id, actor=BEN, review_by=date(2030, 1, 1))
    assert len(dated.decisions[0].approvals) == 1 and dated.warnings == []
    reworded = service.amend(d.id, actor=BEN, summary="A different thing entirely")
    assert reworded.decisions[0].approvals == [] and [w.code for w in reworded.warnings] == ["approvals_reset"]
    assert reworded.decisions[0].summary == "A different thing entirely"
    service.approve(d.id, actor=ASHA)
    rescoped = service.amend(d.id, actor=AGENT, scope={"paths": ["**"]})        # what was approved is no longer what is proposed
    assert rescoped.decisions[0].approvals == [] and [w.code for w in rescoped.warnings] == ["approvals_reset"]


def test_accepted_decision_text_is_fixed(service):
    d = propose(service)
    service.accept(d.id, actor=ASHA)
    before = repo_snapshot(service.repository_root)
    with pytest.raises(InvalidAction, match="only its scope and review date"):
        service.amend(d.id, actor=ASHA, title="Something else")
    with pytest.raises(InvalidAction, match="amend takes"):
        service.amend(d.id, actor=ASHA, status="rejected")
    with pytest.raises(InvalidAction, match="title must be at least 3 characters"):
        service.amend(propose(service, title="Second").id, actor=ASHA, title="x")
    after = repo_snapshot(service.repository_root)
    assert {k: v for k, v in after.items() if k in before} == before      # only the new proposal was added
    assert service.amend(d.id, actor=ASHA, scope={"paths": ["a"]}).decisions[0].scope.paths == ["a"]


def test_supersede_with_an_existing_accepted_decision_supports_quorum(service):
    configure(service, "required_approvals: 2\n")
    old, new = propose(service, title="Use MySQL"), propose(service, title="Use PostgreSQL")
    for d in (old, new):
        service.approve(d.id, actor=ASHA); service.approve(d.id, actor=BEN)
    with pytest.raises(PolicyViolation, match="collect its approvals"):
        service.supersede(old.id, Decision(title="Shortcut", summary="S"), actor=ASHA)
    with pytest.raises(InvalidAction, match="cannot supersede itself"):
        service.supersede(old.id, old.id, actor=ASHA)
    result = service.supersede(old.id, new.id[:12], actor=ASHA, note="scaling")
    assert [(d.id, d.status) for d in result.decisions] == [(new.id, "accepted"), (old.id, "superseded")]
    assert [r.label for r in service.related(old.id)] == ["superseded_by"]
    assert service.history(new.id)[-1].action == "supersede"
    assert service.validate().is_valid
