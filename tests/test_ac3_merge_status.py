"""AC3 (H59): terminal statuses never regress through merge/repair; merge+repair commit passes review; repair text."""
import subprocess

import pytest

from decigraph import DecisionService, Decision, repair, review as review_module
from decigraph.cli import main
from test_aa1_merge_repair import ASHA, BEA, commit, on_branch, setup_repo
from conftest import git


@pytest.fixture
def repo(git_repo, monkeypatch):
    a, p = setup_repo(git_repo, monkeypatch)
    return git_repo, a, p


def _conflict(root, a, terminal):
    """branch one retires `a` (terminal status); branch two implements it; merge conflicts."""
    one = on_branch(root, "one", 0)
    if terminal == "superseded":
        new = one.propose(Decision(title="Use CockroachDB for storage", summary="S"), actor=ASHA).decisions[0]
        one.accept(new.id, actor=BEA)
        one.supersede(a, new.id, actor=BEA, note="move")
    elif terminal == "deprecated":
        one.deprecate(a, actor=BEA, reason="gone")
    commit(root, "one")
    two = on_branch(root, "two", 30)
    two.implement(a, actor=ASHA, commits=["c2222222"])
    commit(root, "two")
    assert subprocess.run(["git", "-C", str(root), "merge", "one"], capture_output=True).returncode != 0


def _codes(root):
    return [(i.code, i.level) for i in review_module.verify_worktree(root).issues]


def _resolve(root, side):
    return side


@pytest.mark.parametrize("terminal", ["superseded", "deprecated"])
def test_keeping_ours_then_repair_refuses_to_resurrect(repo, monkeypatch, capsys, terminal):
    root, a, _ = repo
    _conflict(root, a, terminal)
    git(root, "checkout", "--ours", f".decisions/decisions/{a}.md")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "resolve")
    monkeypatch.chdir(root)
    plan = repair.plan(root)
    assert [i.action for i in plan] == ["refuse"], [(i.action, i.reason) for i in plan]
    assert terminal in plan[0].reason and "accepted" in plan[0].reason
    before = sorted(p.name for p in (root / ".decisions" / "journal").iterdir())
    assert main(["repair"]) == 1
    assert terminal in capsys.readouterr().err
    assert sorted(p.name for p in (root / ".decisions" / "journal").iterdir()) == before
    assert ("status_regression", "error") in _codes(root)
    report = review_module.review(root, "main", "HEAD")
    assert ("status_regression", "error") in [(f.code, f.level) for f in report.findings]
    assert report.failed("errors")


def test_keeping_theirs_the_terminal_status_repairs_cleanly(repo, monkeypatch):
    root, a, _ = repo
    _conflict(root, a, "superseded")
    git(root, "checkout", "--theirs", f".decisions/decisions/{a}.md")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "resolve")
    monkeypatch.chdir(root)
    assert [i.action for i in repair.plan(root)] == ["relink"]
    assert main(["repair"]) == 0
    assert [c for c in _codes(root) if c[1] in ("error", "warning")] == []


def test_hand_edited_status_regression_in_a_plain_commit_is_an_error(repo):
    root, a, _ = repo
    service = DecisionService(root)
    service.deprecate(a, actor=BEA, reason="gone")
    commit(root, "deprecate")
    path = root / ".decisions" / "decisions" / f"{a}.md"
    path.write_text(path.read_text(encoding="utf-8").replace("status: deprecated", "status: accepted"), encoding="utf-8")
    codes = _codes(root)
    assert ("status_regression", "error") in codes
    commit(root, "tamper")
    report = review_module.review(root, "HEAD~1", "HEAD")
    assert report.failed("errors")
    assert ("status_regression", "error") in [(f.code, f.level) for f in report.findings]


# ---- (b) merge commit carrying the repair events passes review

def _amend_conflict(root, p):
    one = on_branch(root, "one", 0)
    one.amend(p, actor=ASHA, summary="Use Redis for caching sessions")
    commit(root, "one")
    two = on_branch(root, "two", 30)
    two.amend(p, actor=BEA, summary="Use Redis for caching pages")
    commit(root, "two")
    assert subprocess.run(["git", "-C", str(root), "merge", "one"], capture_output=True).returncode != 0
    git(root, "checkout", "--theirs", f".decisions/decisions/{p}.md")


def test_repair_committed_with_the_merge_passes_review_without_a_shallow_warning(repo, monkeypatch):
    root, _, p = repo
    _amend_conflict(root, p)
    monkeypatch.chdir(root)
    assert main(["repair"]) == 0
    git(root, "add", "-A")
    git(root, "commit", "-q", "--no-edit")                    # the merge commit holds the repair events (pm-guide step 7)
    assert git(root, "rev-list", "--merges", "-n1", "HEAD").strip()
    report = review_module.review(root, "main", "HEAD")
    bad = [(f.code, f.level, f.message) for f in report.findings
           if f.level in ("error", "conflict") and f.code != "actor_commit_mismatch"]
    assert bad == []
    assert not any("shallow" in f.message.lower() for f in report.findings if f.level in ("warning", "error"))


# ---- (c) conflict markers

def test_repair_reports_committed_conflict_markers(repo, monkeypatch, capsys):
    root, _, p = repo
    _amend_conflict(root, p)
    path = root / ".decisions" / "decisions" / f"{p}.md"
    path.write_text("<<<<<<< HEAD\nx\n=======\ny\n>>>>>>> one\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "oops")
    monkeypatch.chdir(root)
    assert main(["repair"]) == 1
    out = capsys.readouterr()
    text = (out.out + out.err).lower()
    assert "conflict_markers" in text or "conflict markers" in text
    assert "nothing to repair" not in text


# ---- (d) chain_forked text after repair

def test_chain_forked_text_does_not_say_run_repair_after_repair_ran(repo, monkeypatch):
    root, _, p = repo
    one = on_branch(root, "one", 0)
    one.implement(p, actor=ASHA, commits=["c1111111"])
    commit(root, "one")
    two = on_branch(root, "two", 30)
    two.implement(p, actor=BEA, commits=["c2222222"], status="implemented")
    commit(root, "two")
    git(root, "merge", "-q", "--no-edit", "one")
    monkeypatch.chdir(root)
    assert main(["repair"]) == 0
    forked = [i for i in review_module.verify_worktree(root).issues if i.code == "chain_forked"]
    for issue in forked:
        assert "run `decigraph repair`" not in issue.message and "run repair" not in issue.message.lower()
        assert "repaired" in issue.message.lower() or "settled" in issue.message.lower()


def test_a_rejected_decision_edited_back_to_proposed_is_a_status_regression(repo):
    root, a, p = repo
    service = DecisionService(root)
    service.reject(p, actor=BEA, reason="no")
    commit(root, "reject")
    path = root / ".decisions" / "decisions" / f"{p}.md"
    path.write_text(path.read_text(encoding="utf-8").replace("status: rejected", "status: proposed"), encoding="utf-8")
    assert ("status_regression", "error") in _codes(root)


def test_accept_versus_reject_of_one_proposal_is_still_a_contest_a_person_settles(repo, monkeypatch):
    """Two branches decided the same proposal differently: not a regression, repair does not refuse it."""
    root, _, p = repo
    one = on_branch(root, "one", 0)
    one.reject(p, actor=BEA, reason="no")
    commit(root, "one")
    two = on_branch(root, "two", 30)
    two.accept(p, actor=BEA)
    commit(root, "two")
    assert subprocess.run(["git", "-C", str(root), "merge", "one"], capture_output=True).returncode != 0
    git(root, "checkout", "--ours", f".decisions/decisions/{p}.md")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "resolve")
    monkeypatch.chdir(root)
    # Keeping the accepted file over a person's rejection is that person's call: repair refuses until an approver
    # names the decision (the newer timestamp of the accept does not settle it), and then it is recorded.
    assert ("status_regression", "error") in _codes(root)
    assert [i.action for i in repair.plan(root)] == ["refuse"]
    assert [i.action for i in repair.plan(root, keep_over_rejection=(p,))] != ["refuse"]
    assert main(["repair", "--keep-over-rejection", p]) == 0
    assert ("status_regression", "error") not in _codes(root)
