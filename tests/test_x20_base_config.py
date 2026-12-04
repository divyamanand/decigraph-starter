"""X20.5: a base with decisions but no config.yaml is judged by the defaults, not by the head's config."""
import pytest

from decigraph import Decision, DecisionService, Scope, review
from decigraph.service import Actor
from conftest import git

ASHA = Actor.human("asha@example.com", name="Asha Rao")


def commit(repo, message="change"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message)


def codes(report, code):
    return [f for f in report.findings if f.code == code]


def test_pr_cannot_adopt_its_own_config_when_base_has_decisions_but_no_config(git_repo):
    service = DecisionService(git_repo)
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    service.propose(Decision(title="Use PostgreSQL", summary="S", scope=Scope(paths=["src/db"])), actor=ASHA)
    assert not (git_repo / ".decisions" / "config.yaml").exists()
    commit(git_repo, "Start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    (git_repo / ".decisions" / "config.yaml").write_text(
        "author_aliases:\n  mallory@evil.test: ceo@example.com\n", encoding="utf-8")
    commit(git_repo)
    report = review.review(git_repo, "main", "HEAD")
    found = [f for f in report.findings if f.code in ("policy_changed", "policy_weakened")]
    assert found and all(f.level in ("warning", "error") for f in found)


def test_pr_that_loosens_nothing_but_adds_a_config_stays_clean(git_repo):
    service = DecisionService(git_repo)
    service.propose(Decision(title="Use PostgreSQL", summary="S"), actor=ASHA)
    commit(git_repo, "Start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    (git_repo / ".decisions" / "config.yaml").write_text("required_approvals: 2\n", encoding="utf-8")
    commit(git_repo)
    report = review.review(git_repo, "main", "HEAD")
    assert [f.level for f in codes(report, "policy_strengthened")] == ["info"]


def test_a_repo_whose_base_has_no_decisions_at_all_may_adopt_the_head_config(git_repo):
    (git_repo / "README.md").write_text("x\n", encoding="utf-8")
    commit(git_repo, "Start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    service = DecisionService(git_repo)
    (git_repo / ".decisions" / "config.yaml").write_text(
        "author_aliases:\n  bot@users.noreply.github.com: ben@example.com\n", encoding="utf-8")
    service.propose(Decision(title="Use PostgreSQL", summary="S"), actor=ASHA)
    commit(git_repo)
    report = review.review(git_repo, "main", "HEAD")
    assert not codes(report, "policy_changed") and not codes(report, "policy_weakened")
