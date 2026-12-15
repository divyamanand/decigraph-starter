"""AC5 (H61): `correct` keeps wording-only fixes accepted at required_approvals>=2, clears a doubly-approved
meaning change, counts approvals honestly, and treats abbreviation expansion as typo-class."""
import pytest
from conftest import git

from decigraph import Decision, DecisionService, Scope, correction, review
from decigraph import quorum as quorum_module
from decigraph.service import Actor

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")
CARA = Actor.human("cara@example.com", name="Cara Diaz")
TWO = "required_approvals: 2\napprovers: [asha@example.com, ben@example.com, cara@example.com, dev@example.com]\n"
ONE = "approvers: [asha@example.com, ben@example.com]\n"
SUMMARY = "Use Postgres for all storage of orders, because the team already runs it in production."


def commit(repo, message="change", author=None):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message, author=author)


def found(report, code):
    return [f for f in report.findings if f.code == code]


def build(repo, config, summary=SUMMARY):
    (repo / ".decisions").mkdir(exist_ok=True)
    (repo / ".decisions" / "config.yaml").write_text(config, encoding="utf-8")
    (repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    service = DecisionService(repo)
    d = service.propose(Decision(title="Use PostgreSQL", summary=summary, rationale="Mature",
                                 scope=Scope(paths=["src/db"])), actor=CARA).decisions[0]
    service.approve(d.id, actor=ASHA)
    if "required_approvals: 2" in config:
        service.approve(d.id, actor=BEN)
    commit(repo, "Start")
    git(repo, "checkout", "-q", "-b", "feature")
    return service, service.get(d.id)


def problems(report):
    return [(f.code, f.message) for f in report.findings if f.level in ("error", "conflict", "warning")]


@pytest.mark.parametrize("new", [
    SUMMARY.replace("storage of orders,", "storage of orders;"),
    SUMMARY.rstrip(".") + "...",
    SUMMARY.replace("Use Postgres", "Use  Postgres"),
])
def test_punctuation_only_correct_stays_accepted_at_two_approvals(git_repo, new):
    service, d = build(git_repo, TWO)
    result = service.correct(d.id, actor=ASHA, reason="punctuation", summary=new)
    fixed = service.get(d.id)
    assert fixed.status == "accepted" and fixed.decided_by == d.decided_by
    assert len(fixed.approvals) == 2 and all(s.content_hash == fixed.text_digest() for s in fixed.approvals)
    assert "wording-only" in result.event.note
    assert any("wording-only" in w.message.lower() for w in result.warnings)
    assert not any(w.code == "awaiting_approvals" for w in result.warnings)
    assert [e.action for e in service.history(d.id)][-1] == "correct"            # journaled, hash chained
    commit(git_repo, "punctuation")
    report = review.review(git_repo, "main", "HEAD")
    assert problems(report) == [], problems(report)
    assert any("wording-only" in f.message for f in found(report, "decision_corrected"))
    state = review.worktree_state(git_repo)
    assert quorum_module.check_accepted(state.decisions, state.events, service.policy()).errors == []
    assert review.verify_worktree(git_repo).ok
    assert d.id in {x.id for x in service.list()}                                # still visible to why/hooks


def test_the_proposer_is_not_locked_out_by_a_wording_fix(git_repo):
    """The decision stays accepted, so nobody needs to re-approve it (the proposer could never have)."""
    service, d = build(git_repo, TWO)
    service.correct(d.id, actor=ASHA, reason="typo", summary=SUMMARY.replace("storage", "storage,", 1))
    assert service.get(d.id).status == "accepted"


def test_abbreviation_expansion_is_typo_class_and_stays_accepted(git_repo):
    service, d = build(git_repo, TWO, "Request val runs before the handlers are called, so bad input never reaches the database layer.")
    service.correct(d.id, actor=ASHA, reason="spell out", summary="Request validation runs before the handlers are called, so bad input never reaches the database layer.")
    assert service.get(d.id).status == "accepted"
    commit(git_repo, "expand")
    report = review.review(git_repo, "main", "HEAD")
    assert problems(report) == [], problems(report)


@pytest.mark.parametrize("old,new", [
    ("Request val runs before the handlers are called", "Request validation runs before the handlers are called"),
    ("The cfg file is read at startup by the service", "The config file is read at startup by the service"),
    ("Use the db for all storage of the orders data", "Use the database for all storage of the orders data"),
    ("Tokens are checked by auth before every request", "Tokens are checked by authentication before every request"),
])
def test_abbreviation_expansion_unit(old, new):
    first = Decision(title="Title", summary=old)
    second = Decision(title="Title", summary=new)
    assessment = correction.assess(first, second)
    assert assessment.signals == () and not assessment.guarded and not assessment.refused, assessment


@pytest.mark.parametrize("old,new", [
    ("Use the user store for sessions", "Use the server store for sessions"),
    ("Writes go to the sync path", "Writes go to the async path"),
    ("Storage uses Postgres for orders", "Storage uses Mongo for orders"),
])
def test_unrelated_word_swaps_still_signal(old, new):
    assert correction.assess(Decision(title="Title", summary=old), Decision(title="Title", summary=new)).signals


def test_meaning_change_at_two_approvals_is_demoted_then_clears_when_quorum_is_met(git_repo):
    service, d = build(git_repo, TWO)
    result = service.correct(d.id, actor=ASHA, reason="clarify", summary=SUMMARY.replace("Use Postgres", "Do not use Postgres"))
    waiting = service.get(d.id)
    assert waiting.status == "proposed"
    text = " ".join(w.message for w in result.warnings)
    assert "1 of 2" in text and "1 more" in text
    commit(git_repo, "meaning change")
    service.approve(d.id, actor=BEN)
    done = service.get(d.id)
    assert done.status == "accepted" and len(done.approvals) == 2
    commit(git_repo, "second approval", author=("Ben Okoro", "ben@example.com"))
    report = review.review(git_repo, "main", "HEAD")
    assert not found(report, "correction_meaning_may_change"), problems(report)
    assert found(report, "correction_meaning_reviewed")
    assert not report.failed("tamper") and not report.failed("errors"), problems(report)


def test_meaning_change_with_one_approver_stays_red(git_repo):
    """Control: the warning is only cleared when a second person approved the corrected text."""
    service, d = build(git_repo, ONE)
    service.correct(d.id, actor=ASHA, reason="clarify", summary=SUMMARY.replace("Use Postgres", "Do not use Postgres"))
    commit(git_repo, "meaning change")
    report = review.review(git_repo, "main", "HEAD")
    assert found(report, "correction_meaning_may_change") or service.get(d.id).status == "proposed"
    assert not found(report, "correction_meaning_reviewed")


def test_approval_count_message_says_how_many_more_are_needed(git_repo):
    service, d = build(git_repo, ONE)
    result = service.correct(d.id, actor=ASHA, reason="clarify", summary=SUMMARY.replace("Use Postgres", "Do not use Postgres"))
    text = " ".join(w.message for w in result.warnings)
    assert "1 more" in text and "requires 1" in text and "second person" in text


def test_legacy_wording_correction_replays_only_with_exact_historical_text(git_repo):
    """Schema 1.1 corrections before VoteBinding still have the binding note and journal hashes."""
    import json
    import subprocess

    service, d = build(git_repo, TWO)
    result = service.correct(d.id, actor=ASHA, reason="punctuation", summary=SUMMARY + "...")
    path = service.journal.path_for(result.event)
    event = json.loads(path.read_text(encoding="utf-8"))
    del event["changes"][0]["vote"]
    path.write_text(json.dumps(event, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    commit(git_repo, "legacy wording correction")
    assert problems(review.review(git_repo, "main", "HEAD")) == []
    clone = git_repo.parent / (git_repo.name + "-fresh")
    subprocess.run(["git", "clone", "-q", str(git_repo), str(clone)], check=True, capture_output=True)
    assert review.verify_worktree(clone).ok
    state = review.worktree_state(clone)
    missing = quorum_module.check_accepted(state.decisions, state.events, service.policy())
    assert {issue.code for issue in missing.errors} == {"approval_provenance_missing", "accepted_without_quorum"}
