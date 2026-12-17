"""H31 (Z7): minutes of clock skew between honest colleagues is info; backdating beyond the window stays an error."""
import json
import os
import subprocess
from datetime import datetime, timedelta, timezone

from conftest import git

from decigraph import Decision, DecisionService, Scope, review
from decigraph.cli import main
from decigraph.service import Actor
from decigraph.service.policy import DecisionPolicy

ASHA = Actor.human("asha@example.com", name="Asha Rao")
NOW = datetime.now(timezone.utc)


def commit(repo, message="change"):
    git(repo, "add", "-A")
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "--allow-empty", "-m", message],
                   check=True, env={**os.environ}, capture_output=True)


def project(repo, monkeypatch, config=""):
    monkeypatch.chdir(repo)
    (repo / ".decisions").mkdir(exist_ok=True)
    (repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    if config:
        (repo / ".decisions" / "config.yaml").write_text(config, encoding="utf-8")
    decision = DecisionService(repo, clock=lambda: NOW - timedelta(hours=2)).propose(
        Decision(title="Use PostgreSQL", summary="S", scope=Scope(paths=["src/db"])), actor=ASHA).decisions[0]
    commit(repo, "Start")
    git(repo, "checkout", "-q", "-b", "feature")
    return decision


def comment_behind(repo, decision, minutes):
    DecisionService(repo, clock=lambda: NOW - timedelta(hours=2, minutes=minutes)).comment(
        decision.id, actor=ASHA, text="note")
    commit(repo)


def codes(report, *wanted):
    return [(f.code, f.level) for f in report.findings if f.code in wanted]


WANT = ("event_out_of_order", "chain_broken", "event_clock_skew")


def test_default_window_is_a_few_minutes():
    assert DecisionPolicy().clock_skew_tolerance_minutes == 5


def test_two_minutes_of_skew_is_info_in_review(git_repo, monkeypatch):
    decision = project(git_repo, monkeypatch)
    comment_behind(git_repo, decision, -2)
    comment_behind(git_repo, decision, 0)
    report = review.review(git_repo, "main", "HEAD")
    found = codes(report, *WANT)
    assert found and all(level == "info" for _, level in found), found
    assert not report.failed("errors")


def test_ten_minutes_of_backdating_stays_an_error(git_repo, monkeypatch):
    decision = project(git_repo, monkeypatch)
    comment_behind(git_repo, decision, 0)
    comment_behind(git_repo, decision, 10)
    report = review.review(git_repo, "main", "HEAD")
    assert ("event_out_of_order", "error") in codes(report, *WANT)
    assert report.failed("errors")


def test_window_is_configurable(git_repo, monkeypatch):
    decision = project(git_repo, monkeypatch, "clock_skew_tolerance_minutes: 30\n")
    comment_behind(git_repo, decision, 0)
    comment_behind(git_repo, decision, 10)
    report = review.review(git_repo, "main", "HEAD")
    assert not [1 for _, level in codes(report, *WANT) if level == "error"]
    assert not report.failed("errors")


def test_zero_window_makes_any_backdating_an_error(git_repo, monkeypatch):
    decision = project(git_repo, monkeypatch, "clock_skew_tolerance_minutes: 0\n")
    comment_behind(git_repo, decision, 0)
    comment_behind(git_repo, decision, 1)
    assert ("event_out_of_order", "error") in codes(review.review(git_repo, "main", "HEAD"), *WANT)


def test_verify_agrees(git_repo, monkeypatch, capsys):
    decision = project(git_repo, monkeypatch)
    comment_behind(git_repo, decision, 0)
    comment_behind(git_repo, decision, 2)
    assert main(["verify", "--json"]) == 0
    assert all(i["level"] == "info" for i in json.loads(capsys.readouterr().out)["issues"])
    comment_behind(git_repo, decision, 30)
    code = main(["verify", "--json"])
    # Structural worktree verification is independent of clock order.
    # PR review still enforces the anti-backdating policy.
    assert code == 0
    issues = json.loads(capsys.readouterr().out)["issues"]
    assert "event_clock_skew" in {i["code"] for i in issues}
    assert all(i["level"] == "info" for i in issues)
