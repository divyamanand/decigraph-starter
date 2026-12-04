"""AB1 (H48): dropped changes of a 3-branch merge, approvals, conflict markers, re-applied changes, one history line."""
import subprocess

import pytest

from decigraph import DecisionService, repair, review as review_module
from decigraph.cli import main
from conftest import git
from test_aa1_merge_repair import (ASHA, BEA, CAL, commit, on_branch, repo, review_problems,  # noqa: F401
                                   setup_repo, real_problems)


def codes(root):
    return [(i.code, i.level) for i in review_module.verify_worktree(root).issues]


def make_xyz(root, a):
    """x and y implement the decision (the driver merges them); z amends the scope AND implements (conflicts)."""
    for name, actor, commit_id, offset in (("bx", ASHA, "c1111111", 0), ("by", BEA, "c2222222", 20)):
        svc = on_branch(root, name, offset)
        svc.implement(a, actor=actor, commits=[commit_id])
        commit(root, name)
    svc = on_branch(root, "bz", 40)
    svc.amend(a, actor=CAL, scope={"paths": ["src/payments/**"]})
    svc.implement(a, actor=CAL, commits=["c3333333"])
    commit(root, "bz")
    git(root, "checkout", "-q", "bx")


def keep_ours(root, a):
    git(root, "checkout", "--ours", f".decisions/decisions/{a}.md")


@pytest.mark.parametrize("repair_between", [False, True])
def test_a_third_branch_conflict_kept_ours_reports_dropped_scope_change(repo, repair_between):
    root, a, _ = repo
    make_xyz(root, a)
    git(root, "merge", "-q", "--no-edit", "by")
    if repair_between:
        assert main(["repair"]) == 0
        commit(root, "repair xy")
    r = subprocess.run(["git", "-C", str(root), "merge", "--no-edit", "bz"], capture_output=True)
    assert r.returncode != 0
    keep_ours(root, a)
    first = codes(root)
    assert ("merge_dropped_change", "warning") in first, first      # on first sight, before repair
    assert main(["repair"]) == 0
    after = codes(root)
    assert ("merge_dropped_change_recorded", "info") in after, after
    assert ("merge_dropped_change", "warning") not in after
    commit(root, "resolve")
    report = review_module.review(root, "main", "HEAD")
    assert any(f.code == "merge_dropped_change_recorded" for f in report.findings)
    assert real_problems(root) == []


# ------------------------------------------------------------------ (b) approvals dropped by a hand resolution

def test_b_hand_resolved_merge_dropping_approvals_is_reported(git_repo, monkeypatch):
    from test_aa1_merge_repair import CONFIG
    a, p = setup_repo(git_repo, monkeypatch, config=CONFIG.replace("required_approvals: 2", "required_approvals: 3"))
    root = git_repo
    one = on_branch(root, "one", 0)
    one.approve(p, actor=BEA)
    commit(root, "one")
    two = on_branch(root, "two", 30)
    two.approve(p, actor=CAL)
    commit(root, "two")
    # no driver for this merge: a plain two-sided conflict resolved by keeping our file
    git(root, "config", "merge.decigraph.driver", "false")
    assert subprocess.run(["git", "-C", str(root), "merge", "--no-edit", "one"], capture_output=True).returncode != 0
    keep_ours(root, p)
    first = codes(root)
    assert ("merge_dropped_change", "warning") in first, first
    messages = [i.message for i in review_module.verify_worktree(root).issues if i.code == "merge_dropped_change"]
    assert any("approve" in m for m in messages)
    assert main(["repair"]) == 0
    assert ("merge_dropped_change_recorded", "info") in codes(root)
    assert ("merge_dropped_change", "warning") not in codes(root)


# ------------------------------------------------------------------ (d) re-applied change clears the lasting note

def resolved_xyz(root, a):
    make_xyz(root, a)
    git(root, "merge", "-q", "--no-edit", "by")
    subprocess.run(["git", "-C", str(root), "merge", "--no-edit", "bz"], capture_output=True)
    keep_ours(root, a)
    assert main(["repair"]) == 0
    commit(root, "resolve")


def test_d_reapplied_changes_clear_the_recorded_note_and_do_not_warn(repo):
    root, a, _ = repo
    resolved_xyz(root, a)
    assert ("merge_dropped_change_recorded", "info") in codes(root)
    svc = DecisionService(root)
    svc.implement(a, actor=CAL, commits=["c3333333"])               # re-apply z's implement
    after = codes(root)
    assert ("merge_dropped_change", "warning") not in after
    recorded = [i.message for i in review_module.verify_worktree(root).issues if i.code == "merge_dropped_change_recorded"]
    assert len(recorded) == 1 and "amend" in recorded[0]            # only the scope amend is still not in the file
    svc.amend(a, actor=CAL, scope={"paths": ["src/payments/**"]})   # re-apply z's scope change
    final = codes(root)
    assert ("merge_dropped_change_recorded", "info") not in final
    assert ("merge_dropped_change", "warning") not in final


def test_d_later_implement_on_a_repaired_decision_is_quiet(repo):
    root, a, _ = repo
    resolved_xyz(root, a)
    DecisionService(root).implement(a, actor=ASHA, commits=["c4444444"])
    assert ("merge_dropped_change", "warning") not in codes(root)
    commit(root, "later")
    report = review_module.review(root, "main", "HEAD")
    assert not [f for f in report.findings if f.code == "merge_dropped_change"]


# ------------------------------------------------------------------ (e) one history line per merge

def test_e_repair_writes_one_history_line_per_merge(repo, capsys):
    root, a, _ = repo
    for name, actor, commit_id, offset in (("bx", ASHA, "c1111111", 0), ("by", BEA, "c2222222", 20)):
        svc = on_branch(root, name, offset)
        svc.implement(a, actor=actor, commits=[commit_id])
        commit(root, name)
    git(root, "checkout", "-q", "bx")
    git(root, "merge", "-q", "--no-edit", "by")
    assert main(["repair"]) == 0
    capsys.readouterr()
    assert main(["log", a]) == 0
    out = capsys.readouterr().out
    assert len([line for line in out.splitlines() if " merge " in line]) == 1, out
    assert main(["show", a]) == 0
    shown = capsys.readouterr().out
    assert len([line for line in shown.splitlines() if " merge " in line]) == 1, shown


# ------------------------------------------------------------------ (c) the driver leaves real conflict markers

def conflicting_merge(root, a):
    one = on_branch(root, "one", 0)
    one.implement(a, actor=ASHA, commits=["c1111111"])
    commit(root, "one")
    two = on_branch(root, "two", 30)
    two.deprecate(a, actor=BEA, reason="not needed")
    commit(root, "two")
    return subprocess.run(["git", "-C", str(root), "merge", "--no-edit", "one"], capture_output=True)


def test_c_driver_failure_leaves_conflict_markers_that_verify_and_review_reject(repo):
    root, a, _ = repo
    assert conflicting_merge(root, a).returncode != 0
    text = (root / ".decisions" / "decisions" / f"{a}.md").read_text(encoding="utf-8")
    assert "<<<<<<< " in text and "=======" in text and ">>>>>>> " in text
    git(root, "add", "-A")                                       # the careless move: stage everything
    result = review_module.verify_worktree(root)
    found = [i for i in result.issues if i.code == "conflict_markers"]
    assert found and found[0].level == "error" and "--ours" in found[0].message and not result.ok
    git(root, "commit", "-q", "--no-verify", "-m", "oops")
    report = review_module.review(root, "main", "HEAD")
    assert any(f.code == "conflict_markers" and f.level == "error" and f.new for f in report.findings)
    assert report.failed()


# ------------------------------------------------------------------ (f) fresh clone: install + hint

def test_f_install_is_idempotent_and_write_commands_hint_when_missing(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    assert main(["init"]) == 0
    git(git_repo, "config", "--unset", "merge.decigraph.driver")             # what a fresh clone looks like
    capsys.readouterr()
    assert main(["propose", "--title", "Use Redis for caching", "--summary", "S"]) == 0
    err = capsys.readouterr().err
    assert "merge-driver --install" in err and len([ln for ln in err.splitlines() if ln.startswith("hint:")]) == 1
    assert main(["verify"]) == 0
    assert "hint:" not in capsys.readouterr().err                           # reads stay quiet
    assert main(["merge-driver", "--install"]) == 0
    assert "merge.decigraph.driver" in capsys.readouterr().out
    assert main(["merge-driver", "--install"]) == 0
    assert "already installed" in capsys.readouterr().out
    assert main(["propose", "--title", "Use Kafka for events", "--summary", "S"]) == 0
    assert "hint:" not in capsys.readouterr().err


def test_c_a_hand_marker_in_a_parseable_record_is_still_reported(repo):
    root, a, _ = repo
    path = root / ".decisions" / "decisions" / f"{a}.md"
    path.write_text(path.read_text(encoding="utf-8") + "\n<<<<<<< ours\nx\n=======\ny\n>>>>>>> theirs\n", encoding="utf-8")
    assert ("conflict_markers", "error") in codes(root)
