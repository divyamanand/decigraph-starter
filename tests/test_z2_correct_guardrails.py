"""H24 (round 4 r1 r3 r4 r5 r7): `decigraph correct` must not let one approver quietly flip an accepted decision.

Review shows the old and the new text of every correction, warns (inside --fail-on tamper) when the meaning may have
changed, a larger or meaning-looking correction needs a second approver, and a rewrite is refused (supersede it).
A pure typo fix stays one approver and no warning."""
import json

import pytest
from conftest import git

from decigraph import Decision, DecisionService, Scope, correction, review
from decigraph.service import Actor
from decigraph.service.errors import InvalidAction

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")
CARA = Actor.human("cara@example.com", name="Cara Diaz")


def commit(repo, message="change", author=None):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message, author=author)


def found(report, code):
    return [f for f in report.findings if f.code == code]


def build(repo, summary="Refund requests are processed asynchronously via a queue.",
          config="approvers: [asha@example.com, ben@example.com]\n"):
    (repo / ".decisions").mkdir(exist_ok=True)
    (repo / ".decisions" / "config.yaml").write_text(config, encoding="utf-8")
    service = DecisionService(repo)
    (repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    d = service.propose(Decision(title="Refunds are processed asynchronously", summary=summary,
                                 rationale="Keeps the request fast and the queue absorbs spikes.",
                                 scope=Scope(paths=["src/refunds"])), actor=CARA).decisions[0]
    service.approve(d.id, actor=ASHA)
    commit(repo, "Start")
    git(repo, "checkout", "-q", "-b", "feature")
    return service, service.get(d.id)


def review_head(repo):
    commit(repo)
    return review.review(repo, "main", "HEAD")


# ------------------------------------------------------------------ the assessment itself

@pytest.mark.parametrize("old,new", [
    ("Use Postgres for all storge", "Use Postgres for all storage"),
    ("Teh queue absorbs spikes", "The queue absorbs spikes"),
    ("Orders are persisted in the databse", "Orders are persisted in the database"),
])
def test_pure_typos_are_not_guarded(old, new):
    one = Decision(title="Title", summary=old, scope=Scope(paths=["a"]))
    assessment = correction.assess(one, one.model_copy(update={"summary": new}))
    assert assessment.signals == () and assessment.small and not assessment.guarded and not assessment.refused


@pytest.mark.parametrize("old,new,signal", [
    ("Refunds are processed asynchronously.", "Refunds are processed synchronously.", "negated"),
    ("Retry up to 3 times.", "Retry up to 30 times.", "number"),
    ("We will use the cache.", "We will not use the cache.", "negation"),
    ("Enable the audit log.", "Disable the audit log.", "different word"),
    ("Writes go to the primary.", "Reads go to the primary.", "different word"),
])
def test_meaning_flips_are_signalled_even_when_one_word_changes(old, new, signal):
    one = Decision(title="Title", summary=old, scope=Scope(paths=["a"]))
    assessment = correction.assess(one, one.model_copy(update={"summary": new}))
    assert any(signal in item for item in assessment.signals), assessment.signals
    assert assessment.guarded


def test_edit_fraction_is_a_normalised_edit_distance():
    assert correction.edit_fraction("abc", "abc") == 0.0
    assert correction.edit_fraction("storge", "storage") == pytest.approx(1 / 7)
    assert correction.edit_fraction("Use Postgres", "Use MongoDB") >= 0.5


# ------------------------------------------------------------------ service

def test_a_typo_fix_stays_frictionless(git_repo):
    service, d = build(git_repo, summary="Refund requests are processed asynchronously via a qeue.")
    service.correct(d.id, actor=ASHA, reason="typo", summary="Refund requests are processed asynchronously via a queue.")
    assert service.get(d.id).status == "accepted"
    report = review_head(git_repo)
    assert not report.failed("tamper") and not found(report, "correction_meaning_may_change")
    assert found(report, "decision_corrected")                       # still shown, as information


def test_r3_flip_of_meaning_needs_a_second_approver(git_repo):
    service, d = build(git_repo)
    result = service.correct(d.id, actor=ASHA, reason="typo",
                             summary="Refund requests are processed synchronously via a queue.")
    after = service.get(d.id)
    assert after.status == "proposed" and len(after.approvals) == 1       # one approver is no longer enough
    assert any(w.code == "awaiting_approvals" and "meaning" in w.message for w in result.warnings)
    with pytest.raises(InvalidAction):
        service.approve(d.id, actor=ASHA)                                  # the corrector cannot approve twice
    service.approve(d.id, actor=BEN)
    assert service.get(d.id).status == "accepted" and len(service.get(d.id).approvals) == 2


def test_r3_review_shows_old_and_new_text_and_warns_inside_the_tamper_gate(git_repo):
    service, d = build(git_repo)
    service.correct(d.id, actor=ASHA, reason="typo", summary="Refund requests are processed synchronously via a queue.")
    commit(git_repo, "correction")
    service.approve(d.id, actor=BEN)
    commit(git_repo, "second approval", author=("Ben Okoro", "ben@example.com"))
    report = review.review(git_repo, "main", "HEAD")
    warn = found(report, "correction_meaning_may_change")
    assert len(warn) == 1 and warn[0].level == "warning"
    assert "asynchronously via a queue" in warn[0].message and "synchronously via a queue" in warn[0].message
    assert report.failed("tamper") and not report.failed("errors")
    assert "correction_meaning_may_change" in review.TAMPER_CODE_DOCS
    markdown = review.to_markdown(report)
    assert "Corrected text" in markdown and "processed asynchronously via a queue" in markdown
    assert "processed synchronously via a queue" in markdown and "May change the meaning" in markdown
    data = review.to_json(report, fail_on="tamper")
    assert data["corrections"][0]["fields"][0]["old"].endswith("asynchronously via a queue.")
    assert data["corrections"][0]["fields"][0]["new"].endswith("synchronously via a queue.")


def test_r4_rewrite_is_refused_with_advice_to_supersede(git_repo):
    service, d = build(git_repo)
    with pytest.raises(InvalidAction, match="supersede"):
        service.correct(d.id, actor=ASHA, reason="typo",
                        summary="The churn model is trained with a PyTorch deep neural network instead of anything else.")
    assert service.get(d.id).summary == d.summary


def test_a_larger_wording_change_needs_a_second_approver(git_repo):
    service, d = build(git_repo)
    service.correct(d.id, actor=ASHA, reason="clarify",
                    summary="Refund requests are processed asynchronously via a durable queue, never inline.")
    assert service.get(d.id).status == "proposed"


def test_title_rewrite_is_refused_even_when_the_summary_is_long(git_repo):
    service, d = build(git_repo)
    with pytest.raises(InvalidAction, match="supersede"):
        service.correct(d.id, actor=ASHA, reason="typo", title="Use batch jobs for every refund")


# ------------------------------------------------------------------ review does not trust the service

def force(monkeypatch):
    """Let the service write what its own guardrails would stop, as a forger working around them would."""
    monkeypatch.setattr(correction, "assess", lambda old, new: correction.Assessment())


def test_r1_bypassing_the_service_guard_is_an_error_in_review(git_repo, monkeypatch):
    service, d = build(git_repo)
    force(monkeypatch)
    service.correct(d.id, actor=ASHA, reason="typo", summary="Refund requests are processed synchronously via a queue.")
    assert service.get(d.id).status == "accepted"                         # one approver flipped the meaning
    monkeypatch.undo()
    report = review_head(git_repo)
    assert found(report, "correction_needs_second_approver") and report.failed("errors")
    assert found(report, "correction_meaning_may_change")


def test_r1_bypassing_the_refusal_is_an_error_in_review(git_repo, monkeypatch):
    service, d = build(git_repo)
    force(monkeypatch)
    service.correct(d.id, actor=ASHA, reason="typo", summary="Everything is synchronous and handled by cron jobs now.")
    monkeypatch.undo()
    report = review_head(git_repo)
    assert found(report, "correction_too_large") and report.failed("errors")


def test_many_small_corrections_are_judged_by_their_total(git_repo, monkeypatch):
    service, d = build(git_repo)
    force(monkeypatch)
    for words in ("processed asynchronously via a queue, always.", "processed asynchronously via a queue, always inline."):
        service.correct(d.id, actor=ASHA, reason="typo", summary="Refund requests are " + words)
    monkeypatch.undo()
    report = review_head(git_repo)
    assert found(report, "correction_needs_second_approver")


def test_cli_correct_prints_the_second_approver_advice(git_repo, monkeypatch, capsys):
    from decigraph.cli import main
    service, d = build(git_repo)
    monkeypatch.chdir(git_repo)
    monkeypatch.setenv("DECIGRAPH_ACTOR", "human:asha@example.com")
    code = main(["correct", d.id, "--field", "summary", "--value",
                 "Refund requests are processed synchronously via a queue.", "--reason", "typo"])
    out = capsys.readouterr().out
    assert code in (0, None) and "another person approves" in out and "meaning" in out
    assert json.dumps(None)                                               # keep json imported for failures
