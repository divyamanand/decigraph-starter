"""AC4 (H60): tightening allow_self_approval / approvers must not invalidate decisions accepted under the older
rules (like required_approvals, H32); decisions accepted after the change still need the new rules."""
import json
import os
import subprocess
from datetime import datetime, timedelta, timezone

from conftest import git

from decigraph import Decision, DecisionService, review
from decigraph.cli import main
from decigraph.service import Actor

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")
NOW = datetime.now(timezone.utc)


def commit(repo, message="change", when=None):
    git(repo, "add", "-A")
    env = {**os.environ}
    if when:
        env.update(GIT_AUTHOR_DATE=when.isoformat(), GIT_COMMITTER_DATE=when.isoformat())
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "--allow-empty", "-m", message],
                   check=True, env=env, capture_output=True)


def config(repo, text):
    (repo / ".decisions").mkdir(exist_ok=True)
    (repo / ".decisions" / "config.yaml").write_text(text, encoding="utf-8")
    (repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")


def clocked(repo, start):
    ticks = iter(range(10000))
    return DecisionService(repo, clock=lambda: start + timedelta(seconds=next(ticks)))


def validate(capsys):
    capsys.readouterr()
    code = main(["validate", "--json"])
    return code, json.loads(capsys.readouterr().out)


def codes(data):
    return [issue["code"] for issue in data["verify"]["issues"]]


def self_accept(repo, start):
    service = clocked(repo, start)
    decision = service.propose(Decision(title="Use PostgreSQL", summary="S"), actor=ASHA).decisions[0]
    service.approve(decision.id, actor=ASHA)
    return decision


TIGHT = "approvers: [asha@example.com, ben@example.com]\nallow_self_approval: false\n"


def test_tightening_self_approval_keeps_old_accepted_decisions_valid(git_repo, monkeypatch, capsys):
    """The r7 repro: a self-accepted (bulk-imported) decision, then allow_self_approval:false and a second approver."""
    monkeypatch.chdir(git_repo)
    config(git_repo, "allow_self_approval: true\n")
    commit(git_repo, "init", when=NOW - timedelta(days=9))
    self_accept(git_repo, NOW - timedelta(days=5))
    commit(git_repo, "accept", when=NOW - timedelta(days=5))
    config(git_repo, TIGHT)
    commit(git_repo, "tighten", when=NOW - timedelta(days=1))
    code, data = validate(capsys)
    assert code == 0, data
    assert "accepted_without_quorum" not in codes(data) and "policy_violation" not in codes(data)
    assert data["quorum"]["grandfathered"] == 1
    assert main(["verify"]) == 0


def test_config_first_committed_after_the_accept_is_grandfathered_too(git_repo, monkeypatch, capsys):
    """The literal r7 order: init, import and accept, ONE commit; then the policy commit."""
    monkeypatch.chdir(git_repo)
    config(git_repo, "")
    self_accept(git_repo, NOW - timedelta(days=5))
    commit(git_repo, "acc", when=NOW - timedelta(days=5) + timedelta(minutes=1))
    config(git_repo, TIGHT)
    commit(git_repo, "pol", when=NOW - timedelta(days=1))
    code, data = validate(capsys)
    assert code == 0, data
    assert "accepted_without_quorum" not in codes(data)
    assert main(["verify"]) == 0


def test_a_self_accept_after_the_tightening_still_fails(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    config(git_repo, TIGHT)
    commit(git_repo, "policy", when=NOW - timedelta(days=5))
    config(git_repo, "allow_self_approval: true\n")          # loosened on disk only, never committed
    self_accept(git_repo, NOW - timedelta(days=1))
    config(git_repo, TIGHT)
    commit(git_repo, "accept", when=NOW - timedelta(days=1) + timedelta(minutes=1))
    code, data = validate(capsys)
    assert code == 1 and "accepted_without_quorum" in codes(data)


def test_tightening_approvers_keeps_old_accepted_decisions_valid(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    config(git_repo, "allow_self_approval: true\n")          # approvers unset: anyone may approve
    commit(git_repo, "init", when=NOW - timedelta(days=9))
    service = clocked(git_repo, NOW - timedelta(days=5))
    decision = service.propose(Decision(title="Use Redis", summary="S"), actor=ASHA).decisions[0]
    service.approve(decision.id, actor=Actor.human("stranger@example.com"))
    commit(git_repo, "accept", when=NOW - timedelta(days=5))
    config(git_repo, "allow_self_approval: true\napprovers: [asha@example.com, ben@example.com]\n")
    commit(git_repo, "tighten", when=NOW - timedelta(days=1))
    code, data = validate(capsys)
    assert code == 0 and "accepted_without_quorum" not in codes(data) and data["quorum"]["grandfathered"] == 1


def test_review_of_a_comment_on_an_old_decision_passes_after_the_tightening(git_repo, monkeypatch):
    monkeypatch.chdir(git_repo)
    config(git_repo, "allow_self_approval: true\n")
    commit(git_repo, "init", when=NOW - timedelta(days=9))
    decision = self_accept(git_repo, NOW - timedelta(days=5))
    commit(git_repo, "accept", when=NOW - timedelta(days=5))
    config(git_repo, TIGHT)
    commit(git_repo, "tighten", when=NOW - timedelta(days=1))
    git(git_repo, "checkout", "-q", "-b", "feat")
    DecisionService(git_repo).comment(decision.id, actor=BEN, text="note")
    commit(git_repo, "comment")
    report = review.review(git_repo, "main", "HEAD")
    assert not [f for f in report.findings if f.code in ("accepted_without_quorum", "policy_violation")], report.findings


def test_tightening_both_rules_counts_one_grandfathered_decision(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    config(git_repo, "allow_self_approval: true\n")
    commit(git_repo, "init", when=NOW - timedelta(days=9))
    self_accept(git_repo, NOW - timedelta(days=5))
    commit(git_repo, "accept", when=NOW - timedelta(days=5))
    config(git_repo, TIGHT + "required_approvals: 2\n")
    commit(git_repo, "tighten", when=NOW - timedelta(days=1))
    code, data = validate(capsys)
    assert code == 0, data
    assert data["quorum"]["grandfathered"] == 1


def test_history_uses_the_project_policy_once_from_a_nested_root(git_repo):
    from decigraph.quorum import policy_history, required_history

    project = git_repo / "project"
    other = project / "project"
    other.mkdir(parents=True)
    config(project, TIGHT + "required_approvals: 2\n")
    commit(git_repo, "project policy", NOW - timedelta(days=5))
    config(other, "allow_self_approval: true\n")
    commit(git_repo, "unrelated policy", NOW - timedelta(days=1))
    accepted_at = NOW - timedelta(days=3)
    assert required_history(project)(accepted_at) == 2
    assert policy_history(project)(accepted_at).allow_self_approval is False
