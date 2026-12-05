"""Grandfathering is anchored at the accept event, not at the newest event that leaves the status accepted;
a same-second accept and tightening commit is grandfathered; joining-word swaps in `correct` change meaning."""
from datetime import datetime, timedelta, timezone

import pytest

from conftest import git
from test_ac4_policy_grandfathering import ASHA, BEN, clocked, codes, commit, config, validate

from decigraph import Decision, DecisionService, Scope, correction, review
from decigraph.cli import main
from decigraph.service import Actor

NOW = datetime.now(timezone.utc)
CARA = Actor.human("cara@example.com", name="Cara Diaz")


def accepted_then_raised(repo):
    """Accepted by one approver under required_approvals 1, then the number is raised to 2."""
    config(repo, "allow_self_approval: false\n")
    commit(repo, "init", when=NOW - timedelta(days=9))
    service = clocked(repo, NOW - timedelta(days=5))
    decision = service.propose(Decision(title="Use PostgreSQL", summary="Use PostgreSQL for orders", scope=Scope(paths=["db"])),
                               actor=ASHA).decisions[0]
    service.approve(decision.id, actor=BEN)
    commit(repo, "accept", when=NOW - timedelta(days=5))
    config(repo, "allow_self_approval: false\nrequired_approvals: 2\n")
    commit(repo, "raise", when=NOW - timedelta(days=1))
    return decision


@pytest.mark.parametrize("later", ["implement", "comment", "link", "relink"])
def test_later_events_on_an_old_accepted_decision_keep_grandfathering(git_repo, monkeypatch, capsys, later):
    monkeypatch.chdir(git_repo)
    decision = accepted_then_raised(git_repo)
    service = clocked(git_repo, NOW - timedelta(hours=5))
    other = service.propose(Decision(title="Other", summary="S", scope=Scope(paths=["x"])), actor=ASHA).decisions[0]
    if later == "implement":
        service.implement(decision.id, actor=CARA, commits=["abc1234"])
    elif later == "comment":
        service.comment(decision.id, actor=CARA, text="note")
    elif later == "link":
        service.link(decision.id, "related_to", other.id, actor=CARA)
    else:
        service.link(decision.id, "related_to", other.id, actor=CARA)
        service.unlink(decision.id, "related_to", other.id, actor=CARA)
        service.link(decision.id, "related_to", other.id, actor=CARA)
    commit(git_repo, later)
    code, data = validate(capsys)
    assert "accepted_without_quorum" not in codes(data), data["verify"]["issues"]
    assert main(["verify"]) == 0


def test_review_of_an_implement_on_an_old_decision_passes(git_repo, monkeypatch):
    monkeypatch.chdir(git_repo)
    decision = accepted_then_raised(git_repo)
    git(git_repo, "checkout", "-q", "-b", "feat")
    DecisionService(git_repo).implement(decision.id, actor=CARA, commits=["abc1234"])
    commit(git_repo, "implement")
    report = review.review(git_repo, "main", "HEAD")
    assert not [f for f in report.findings if f.code in ("accepted_without_quorum", "policy_violation")], report.findings


def test_a_demoted_then_reaccepted_decision_is_a_new_accept_held_to_the_new_number(git_repo, monkeypatch, capsys):
    """Leaving accepted (a meaning-changing correction demotes it) and being accepted again is a NEW accept."""
    monkeypatch.chdir(git_repo)
    decision = accepted_then_raised(git_repo)
    service = clocked(git_repo, NOW - timedelta(hours=5))
    service.correct(decision.id, actor=BEN, reason="meaning", summary="Use PostgreSQL for refunds")
    service.approve(decision.id, actor=CARA)
    commit(git_repo, "again")
    code, data = validate(capsys)
    assert code == 0 and data["quorum"]["grandfathered"] == 0, data["quorum"]      # judged by 2, and it has 2


def test_same_second_accept_and_tightening_is_grandfathered(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    config(git_repo, "allow_self_approval: false\n")
    commit(git_repo, "init", when=NOW - timedelta(days=9))
    stamp = (NOW - timedelta(days=2)).replace(microsecond=0)
    ticks = iter(range(10000))
    service = DecisionService(git_repo, clock=lambda: stamp + timedelta(milliseconds=100 + 10 * next(ticks)))
    decision = service.propose(Decision(title="Use PostgreSQL", summary="S"), actor=ASHA).decisions[0]
    service.approve(decision.id, actor=BEN)
    config(git_repo, "allow_self_approval: false\nrequired_approvals: 2\n")
    commit(git_repo, "accept and raise together", when=stamp)
    code, data = validate(capsys)
    assert code == 0 and "accepted_without_quorum" not in codes(data), data["verify"]["issues"]


def test_repair_acknowledge_reports_no_false_self_approval(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    decision = accepted_then_raised(git_repo)
    service = clocked(git_repo, NOW - timedelta(hours=5))
    service.implement(decision.id, actor=CARA, commits=["abc1234"])
    commit(git_repo, "implement")
    capsys.readouterr()
    main(["repair", "--acknowledge", "--json"])
    out = capsys.readouterr().out
    assert "approved their own proposal" not in out and "accepted_without_quorum" not in out, out


# ---------------------------------------------------------------- correct: joining words are meaning

@pytest.mark.parametrize("old,new", [
    ("Retry on timeout and on 5xx", "Retry on timeout or on 5xx"),
    ("Encrypt data in transit", "Encrypt data at transit"),
    ("Data moves to the vault", "Data moves from the vault"),
    ("Approve before deploy", "Approve after deploy"),
    ("Enable with MFA", "Enable without MFA"),
    ("Deploy if tests pass", "Deploy unless tests pass"),
    ("Cache reads and writes", "Cache reads or writes"),
])
def test_joining_word_swaps_are_meaning_changes(old, new):
    one = Decision(title="Title", summary=old, scope=Scope(paths=["a"]))
    assessment = correction.assess(one, one.model_copy(update={"summary": new}))
    assert assessment.guarded and assessment.signals, assessment
    assert any("joining" in s or "different word" in s for s in assessment.signals), assessment.signals


def test_dropping_an_article_stays_typo_class():
    one = Decision(title="Title", summary="Use the cache and the queue", scope=Scope(paths=["a"]))
    assessment = correction.assess(one, one.model_copy(update={"summary": "Use cache and queue"}))
    assert not assessment.guarded


def test_anchor_ignores_relink_and_implement_but_restarts_after_leaving_accepted():
    from decigraph import quorum
    from decigraph.service.journal import JournalEvent, RecordChange
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)

    def event(day, action, before, after):
        return JournalEvent(timestamp=base + timedelta(days=day), actor=BEN, action=action, decision_ids=["d1"],
                            changes=[RecordChange(record_id="d1", kind="decision", change="updated",
                                                  before_status=before, after_status=after)])
    run = [event(0, "propose", None, "proposed"), event(1, "approve", "proposed", "accepted"),
           event(5, "implement", "accepted", "accepted"), event(6, "relink", "accepted", "accepted")]
    assert quorum.accept_anchor(run, "d1") == base + timedelta(days=1)
    again = run + [event(7, "deprecate", "accepted", "deprecated"), event(8, "approve", "proposed", "accepted")]
    assert quorum.accept_anchor(again, "d1") == base + timedelta(days=8)
    assert quorum.accept_anchor(run[:1], "d1") is None
