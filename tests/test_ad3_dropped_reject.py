"""A human's reject (or any status event) dropped by a merge resolution is reported; a journal event copied under a
new file name is an error; the README status-resurrect claim runs the merge repro."""
import json
import shutil
import subprocess

from conftest import git

from decigraph import Decision, DecisionService, Scope, review
from decigraph.cli import main
from decigraph.service import Actor

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")
BEN_GIT = ("Ben Okoro", "ben@example.com")


def commit(repo, message, author=None):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message, author=author)


def issue_codes(repo):
    return sorted({(i.code, i.level) for i in review.verify_worktree(repo).issues})


def reject_vs_amend(repo, keep):
    """The older leaf is Ben's reject of a proposal; the newer leaf is Asha's amend of it. keep: 'amend' or 'reject'."""
    (repo / ".decisions").mkdir(exist_ok=True)
    (repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    pg = DecisionService(repo).propose(Decision(title="Use PostgreSQL", summary="S", scope=Scope(paths=["src/db"])),
                                       actor=ASHA).decisions[0]
    commit(repo, "base")
    git(repo, "checkout", "-q", "-b", "rej")
    DecisionService(repo).reject(pg.id, actor=BEN, reason="no")
    commit(repo, "reject", author=BEN_GIT)
    git(repo, "checkout", "-q", "main")
    git(repo, "checkout", "-q", "-b", "amendment")
    DecisionService(repo).amend(pg.id, actor=ASHA, summary="Use PostgreSQL 16")
    commit(repo, "amend")
    merge = subprocess.run(["git", "-C", str(repo), "merge", "rej", "-m", "merge"], capture_output=True, text=True)
    assert merge.returncode != 0, "the two decisions must conflict in git"
    git(repo, "checkout", "--ours" if keep == "amend" else "--theirs", f".decisions/decisions/{pg.id}.md")
    commit(repo, "resolve")
    return pg


def test_a_dropped_reject_is_reported_by_verify_and_review(git_repo):
    pg = reject_vs_amend(git_repo, "amend")
    found = issue_codes(git_repo)
    assert ("merge_dropped_change", "warning") in found, found
    assert ("status_regression", "error") in found, found
    report = review.review(git_repo, "main", "HEAD")
    assert any(f.code == "status_regression" and f.level == "error" for f in report.findings), report.findings
    assert report.failed("errors")
    assert any("reject" in f.message for f in report.findings if f.code == "merge_dropped_change")


def test_keeping_the_older_rejection_is_repaired_by_a_person_without_the_flag(git_repo, monkeypatch):
    """The file is the rejected one (older leaf): hash_mismatch, which repair settles; a rejection needs no flag."""
    reject_vs_amend(git_repo, "reject")
    monkeypatch.chdir(git_repo)
    assert ("status_regression", "error") not in issue_codes(git_repo)
    assert main(["repair"]) == 0
    assert not [c for c in issue_codes(git_repo) if c[1] == "error"], issue_codes(git_repo)


def test_repair_acknowledge_refuses_to_keep_proposed_over_a_rejection_unless_named(git_repo, monkeypatch, capsys):
    pg = reject_vs_amend(git_repo, "amend")
    monkeypatch.chdir(git_repo)
    journal = git_repo / ".decisions" / "journal"
    before = sorted(p.name for p in journal.iterdir())
    assert main(["repair", "--acknowledge"]) == 1
    err = capsys.readouterr().err
    assert "--keep-over-rejection" in err and "reject" in err.lower(), err
    assert sorted(p.name for p in journal.iterdir()) == before
    assert ("status_regression", "error") in issue_codes(git_repo)


def test_naming_the_decision_records_the_choice_and_clears_the_error(git_repo, monkeypatch, capsys):
    pg = reject_vs_amend(git_repo, "amend")
    monkeypatch.chdir(git_repo)
    assert main(["repair", "--acknowledge", "--keep-over-rejection", pg.id]) == 0
    found = issue_codes(git_repo)
    assert ("status_regression", "error") not in found, found
    assert ("merge_dropped_change", "warning") not in found, found
    assert ("merge_dropped_change_recorded", "info") in found, found


def test_a_dropped_accept_is_reported_but_a_newer_status_decision_on_the_kept_side_is_not(git_repo):
    """Older accept dropped by keeping a branch that has only an amend: reported. (The reject-newer-than-accept
    contest, where the newer decision is kept, is covered by tests/test_repair.py and stays info.)"""
    (git_repo / ".decisions").mkdir(exist_ok=True)
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    pg = DecisionService(git_repo).propose(Decision(title="Use PostgreSQL", summary="S", scope=Scope(paths=["src/db"])),
                                           actor=ASHA).decisions[0]
    commit(git_repo, "base")
    git(git_repo, "checkout", "-q", "-b", "acc")
    DecisionService(git_repo).accept(pg.id, actor=BEN)
    commit(git_repo, "accept", author=BEN_GIT)
    git(git_repo, "checkout", "-q", "main")
    git(git_repo, "checkout", "-q", "-b", "amendment")
    DecisionService(git_repo).amend(pg.id, actor=ASHA, summary="Use PostgreSQL 16")
    commit(git_repo, "amend")
    subprocess.run(["git", "-C", str(git_repo), "merge", "acc", "-m", "merge"], capture_output=True, text=True)
    git(git_repo, "checkout", "--ours", f".decisions/decisions/{pg.id}.md")
    commit(git_repo, "resolve")
    messages = [i.message for i in review.verify_worktree(git_repo).issues if i.code == "merge_dropped_change"]
    assert any("accept" in m for m in messages), messages


def test_a_journal_event_copied_under_a_new_name_is_an_error(git_repo, monkeypatch, capsys):
    (git_repo / ".decisions").mkdir()
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    DecisionService(git_repo).propose(Decision(title="Use PostgreSQL", summary="S"), actor=ASHA)
    commit(git_repo, "base")
    git(git_repo, "checkout", "-q", "-b", "feat")
    journal = git_repo / ".decisions" / "journal"
    first = sorted(journal.glob("*.json"))[0]
    shutil.copy(first, journal / ("20990101T000000000000Z_" + first.name.split("_", 1)[1]))
    commit(git_repo, "copy")
    assert ("journal_duplicate_event", "error") in issue_codes(git_repo)
    report = review.review(git_repo, "main", "HEAD")
    assert any(f.code == "journal_duplicate_event" and f.level == "error" for f in report.findings), report.findings
    assert report.failed("errors")
    monkeypatch.chdir(git_repo)
    assert main(["verify"]) == 1
    assert json.loads(first.read_text())["event_id"] in capsys.readouterr().out
