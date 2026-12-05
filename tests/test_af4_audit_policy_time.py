"""Audit/policy time: a stale branch is judged by the target tip too; a self-accept backdated into an older
looser window is an error in verify/validate; author-date divergence is a skew; bulk loops; `decigraph audit`."""
import json
import os
import subprocess
from datetime import datetime, timedelta, timezone

from conftest import git
from test_ac4_policy_grandfathering import ASHA, BEN, NOW, clocked, codes, commit, config, validate

from decigraph import Decision, Scope, review
from decigraph.cli import main
from decigraph.service import Actor
from decigraph.service.journal import JournalEvent
from decigraph.verify import bulk_actions

CARA = Actor.human("cara@example.com", name="Cara Diaz")
THREE = ("required_approvals: 2\nallow_self_approval: false\n"
         "approvers: [asha@example.com, ben@example.com, cara@example.com]\n")
OFFBOARD = "required_approvals: 2\nallow_self_approval: false\napprovers: [asha@example.com, ben@example.com]\n"


def stale_branch_with_offboarded_accept(repo):
    config(repo, THREE)
    commit(repo, "init", when=NOW - timedelta(days=10))
    service = clocked(repo, NOW - timedelta(days=9))
    decision = service.propose(Decision(title="Orders live in PostgreSQL", summary="Orders live in PostgreSQL.",
                                        scope=Scope(paths=["src/a.py"])), actor=BEN).decisions[0]
    service.approve(decision.id, actor=ASHA)
    commit(repo, "propose + approve", when=NOW - timedelta(days=8))
    git(repo, "branch", "stale")
    config(repo, OFFBOARD)
    commit(repo, "offboard cara", when=NOW - timedelta(days=5))
    git(repo, "checkout", "-q", "stale")
    config(repo, THREE)
    clocked(repo, NOW - timedelta(days=7)).accept(decision.id, actor=CARA)
    git(repo, "config", "user.email", "cara@example.com")
    commit(repo, "cara accepts", when=NOW - timedelta(days=7))
    git(repo, "config", "user.email", "asha@example.com")
    git(repo, "checkout", "-q", "main")
    return decision


def test_stale_branch_accept_by_an_approver_removed_on_the_target_tip_is_an_error(git_repo):
    stale_branch_with_offboarded_accept(git_repo)
    report = review.review(git_repo, "main", "stale")
    bad = [f for f in report.findings if f.code == "policy_violation" and "cara" in f.message.lower()]
    assert bad and all(f.level == "error" for f in bad), report.findings
    assert "tip" in bad[0].message.lower()


def test_backdated_self_accept_in_an_older_looser_window_is_an_error(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    config(git_repo, "allow_self_approval: true\n")
    commit(git_repo, "loose", when=NOW - timedelta(days=9))
    config(git_repo, "allow_self_approval: false\n")
    commit(git_repo, "tight", when=NOW - timedelta(days=3))
    config(git_repo, "allow_self_approval: true\n")             # the forger loosens locally, backdates, restores
    service = clocked(git_repo, NOW - timedelta(days=6))        # between the two configs
    decision = service.propose(Decision(title="Use PostgreSQL", summary="S"), actor=ASHA).decisions[0]
    service.approve(decision.id, actor=ASHA)
    config(git_repo, "allow_self_approval: false\n")
    commit(git_repo, "events landed now")
    code, data = validate(capsys)
    levels = {i["level"] for i in data["verify"]["issues"]
              if i["code"] == "policy_violation" and "own proposal" in i["message"]}
    assert levels == {"error"}, data["verify"]["issues"]
    assert code != 0 and main(["verify"]) != 0


def test_honest_self_accept_that_landed_in_the_loose_window_stays_grandfathered(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    config(git_repo, "allow_self_approval: true\n")
    commit(git_repo, "loose", when=NOW - timedelta(days=9))
    service = clocked(git_repo, NOW - timedelta(days=6))
    decision = service.propose(Decision(title="Use PostgreSQL", summary="S"), actor=ASHA).decisions[0]
    service.approve(decision.id, actor=ASHA)
    commit(git_repo, "accept", when=NOW - timedelta(days=6))
    config(git_repo, "allow_self_approval: false\n")
    commit(git_repo, "tight", when=NOW - timedelta(days=3))
    code, data = validate(capsys)
    assert code == 0 and "policy_violation" not in codes(data), data["verify"]["issues"]


def test_five_single_approves_within_ten_seconds_are_a_bulk_action():
    base = datetime(2026, 11, 1, 10, 0, tzinfo=timezone.utc)

    def event(i, seconds):
        return JournalEvent(timestamp=base + timedelta(seconds=seconds), actor=Actor.human("ben@example.com"),
                            action="approve", decision_ids=[f"dec_{i:08x}"], changes=[])
    assert [b.count for b in bulk_actions([event(i, 2 * i) for i in range(5)])] == [5]
    assert bulk_actions([event(i, 30 * i) for i in range(5)]) == []
    # a normal quorum: five different people each approving once, close together, is not a bulk action
    people = [JournalEvent(timestamp=base + timedelta(seconds=i), actor=Actor.human(f"p{i}@example.com"),
                           action="approve", decision_ids=["dec_00000001"], changes=[]) for i in range(5)]
    assert bulk_actions(people) == []


def sign_as(repo, email):
    git(repo, "config", "user.email", email)


def commit_with_author_date(repo, message, author_date):
    git(repo, "add", "-A")
    env = {**os.environ, "GIT_AUTHOR_DATE": author_date.isoformat()}
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "--allow-empty", "-m", message],
                   check=True, env=env, capture_output=True)


def test_event_and_author_date_a_week_before_the_committer_date_is_a_skew(git_repo):
    config(git_repo, THREE)
    commit(git_repo, "init", when=NOW - timedelta(days=10))
    git(git_repo, "branch", "base")
    clocked(git_repo, NOW - timedelta(days=7)).propose(
        Decision(title="Orders live in PostgreSQL", summary="S", scope=Scope(paths=["src/a.py"])), actor=ASHA)
    commit_with_author_date(git_repo, "backdated by author date only", NOW - timedelta(days=7))
    report = review.review(git_repo, "base", "HEAD")
    assert any(f.code == "event_timestamp_skew" for f in report.findings), report.findings


def test_event_dated_with_a_backdated_committer_date_but_an_honest_author_date_is_a_skew(git_repo):
    config(git_repo, THREE)
    commit(git_repo, "init", when=NOW - timedelta(days=10))
    git(git_repo, "branch", "base")
    clocked(git_repo, NOW - timedelta(days=7)).propose(
        Decision(title="Orders live in PostgreSQL", summary="S", scope=Scope(paths=["src/a.py"])), actor=ASHA)
    git(git_repo, "add", "-A")
    env = {**os.environ, "GIT_COMMITTER_DATE": (NOW - timedelta(days=7)).isoformat()}
    subprocess.run(["git", "-C", str(git_repo), "commit", "-q", "-m", "committer date set back"],
                   check=True, env=env, capture_output=True)
    report = review.review(git_repo, "base", "HEAD")
    assert any(f.code == "event_timestamp_skew" and f.level == "warning" for f in report.findings), report.findings


def test_audit_prints_an_evidence_table_and_findings_by_commit(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    config(git_repo, THREE)
    commit(git_repo, "init", when=NOW - timedelta(days=10))
    decision = clocked(git_repo, NOW - timedelta(days=9)).propose(
        Decision(title="Orders live in PostgreSQL", summary="Orders live in PostgreSQL."), actor=BEN).decisions[0]
    sign_as(git_repo, "ben@example.com")
    commit(git_repo, "propose", when=NOW - timedelta(days=9))
    clocked(git_repo, NOW - timedelta(days=8)).approve(decision.id, actor=ASHA)
    sign_as(git_repo, "asha@example.com")
    commit(git_repo, "asha approves", when=NOW - timedelta(days=8))
    clocked(git_repo, NOW - timedelta(days=8, seconds=-100)).approve(decision.id, actor=CARA)
    sign_as(git_repo, "cara@example.com")
    commit(git_repo, "cara approves", when=NOW - timedelta(days=7))
    sign_as(git_repo, "asha@example.com")
    capsys.readouterr()
    assert main(["audit", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    row = next(r for r in data["decisions"] if r["id"] == decision.id)
    assert {a["actor"] for a in row["approvers"]} >= {"asha@example.com", "cara@example.com"}
    assert row["adding_commit"] and "signature" in row and row["policy_version"]
    assert data["commits"]
    capsys.readouterr()
    assert main(["audit"]) == 0
    assert decision.id in capsys.readouterr().out


def test_audit_sees_an_event_removed_in_the_middle_of_history(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    config(git_repo, THREE)
    commit(git_repo, "init", when=NOW - timedelta(days=10))
    decision = clocked(git_repo, NOW - timedelta(days=9)).propose(
        Decision(title="Orders live in PostgreSQL", summary="Orders live in PostgreSQL."), actor=BEN).decisions[0]
    commit(git_repo, "propose", when=NOW - timedelta(days=9))
    clocked(git_repo, NOW - timedelta(days=8)).approve(decision.id, actor=ASHA)
    commit(git_repo, "approve", when=NOW - timedelta(days=8))
    newest = sorted((git_repo / ".decisions" / "journal").rglob("*.json"))[-1]
    newest.unlink()
    git(git_repo, "checkout", "HEAD~1", "--", f".decisions/decisions/{decision.id}.md")
    commit(git_repo, "tidy", when=NOW - timedelta(days=7))
    capsys.readouterr()
    code = main(["audit", "--json"])
    data = json.loads(capsys.readouterr().out)
    assert code != 0 and any(f["code"] in ("journal_deleted", "status_regression", "unjournaled_change")
                             for c in data["commits"] for f in c["findings"]), data
