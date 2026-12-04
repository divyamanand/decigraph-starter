"""Y2: stray files under decisions/ journal/ graph/ (H6), interleaved forks and repair (H7), dropped merge changes (H8)."""
import os
import re
import subprocess
from datetime import datetime, timedelta, timezone
from itertools import count

import pytest
from decigraph import Decision, DecisionService, Scope, review
from decigraph.cli import main
from decigraph.service import Actor
from conftest import git

ASHA = Actor.human("asha@example.com", name="Asha Rao")


def commit(repo, message="change"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message)


def issue_codes(repo):
    return sorted((i.code, i.level) for i in review.verify_worktree(repo).issues)


def has(codes, code, level=None):
    return any(c == code and (level is None or lv == level) for c, lv in codes)


def review_codes(repo, base="main", head="HEAD"):
    report = review.review(repo, base, head)
    return report, sorted((f.code, f.level) for f in report.findings if f.new)


@pytest.fixture
def accepted(git_repo):
    (git_repo / ".decisions").mkdir(exist_ok=True)
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    service = DecisionService(git_repo)
    pg = service.propose(Decision(title="Use PostgreSQL", summary="S", scope=Scope(paths=["src/db"])), actor=ASHA).decisions[0]
    service.accept(pg.id, actor=ASHA)
    commit(git_repo, "base")
    return git_repo, pg


# ---------------------------------------------------------------- H6

def decision_file(repo, pg):
    return repo / ".decisions" / "decisions" / f"{pg.id}.md"


def hide_in_subdir(repo, pg):
    (repo / ".decisions" / "decisions" / "archive").mkdir()
    git(repo, "mv", str(decision_file(repo, pg)), str(repo / ".decisions" / "decisions" / "archive" / f"{pg.id}.md"))


def test_decision_moved_into_a_subfolder_is_an_error_everywhere(accepted, monkeypatch, capsys):
    repo, pg = accepted
    git(repo, "checkout", "-q", "-b", "tidy")
    hide_in_subdir(repo, pg)
    commit(repo, "tidy")
    assert has(issue_codes(repo), "stray_decision_file", "error")
    report, found = review_codes(repo)
    assert has(found, "stray_decision_file", "error")
    assert report.failed("errors") and report.failed("tamper")
    monkeypatch.chdir(repo)
    assert main(["validate"]) == 1
    assert "stray_decision_file" in capsys.readouterr().out
    assert main(["verify"]) == 1


@pytest.mark.parametrize("name", ["dec_notanid.md", f"dec_{'a' * 32}.md.bak", "notes.md", "x.json"])
def test_wrongly_named_files_under_decisions_are_stray(accepted, name):
    repo, pg = accepted
    git(repo, "checkout", "-q", "-b", "junk")
    (repo / ".decisions" / "decisions" / name).write_text("x", encoding="utf-8")
    commit(repo)
    assert has(issue_codes(repo), "stray_decision_file", "error")
    _, found = review_codes(repo)
    assert has(found, "stray_decision_file", "error")


def test_backup_copy_of_a_decision_is_stray(accepted):
    repo, pg = accepted
    git(repo, "checkout", "-q", "-b", "junk")
    path = decision_file(repo, pg)
    (path.parent / f"{pg.id}.md.bak").write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    commit(repo)
    assert has(review_codes(repo)[1], "stray_decision_file", "error")


def test_symlinked_decision_is_stray(accepted):
    repo, pg = accepted
    git(repo, "checkout", "-q", "-b", "link")
    path = decision_file(repo, pg)
    real = repo / "elsewhere.md"
    real.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    path.unlink()
    os.symlink(real, path)
    commit(repo)
    assert has(issue_codes(repo), "stray_decision_file", "error")
    assert has(review_codes(repo)[1], "stray_decision_file", "error")


def test_stray_files_in_journal_and_graph_are_errors(accepted):
    repo, pg = accepted
    git(repo, "checkout", "-q", "-b", "junk")
    (repo / ".decisions" / "journal" / "sub").mkdir()
    (repo / ".decisions" / "journal" / "sub" / ("20260101T000000000000Z_" + "a" * 32 + ".json")).write_text("{}", encoding="utf-8")
    (repo / ".decisions" / "journal" / "readme.txt").write_text("x", encoding="utf-8")
    (repo / ".decisions" / "graph" / "edges").mkdir(parents=True, exist_ok=True)
    (repo / ".decisions" / "graph" / "edges" / "notes.txt").write_text("x", encoding="utf-8")
    commit(repo)
    strays = [i for i in review.verify_worktree(repo).issues if i.code == "stray_decision_file"]
    assert len(strays) == 3
    _, found = review_codes(repo)
    assert found.count(("stray_decision_file", "error")) == 3


def test_a_stray_file_already_on_the_base_is_not_new(accepted):
    repo, pg = accepted
    (repo / ".decisions" / "decisions" / "old.bak").write_text("x", encoding="utf-8")
    commit(repo, "stray on base")
    git(repo, "checkout", "-q", "-b", "other")
    DecisionService(repo).comment(pg.id, actor=ASHA, text="hi")
    commit(repo)
    report, found = review_codes(repo)
    assert not has(found, "stray_decision_file")
    assert any(f.code == "stray_decision_file" and not f.new for f in report.findings)
    (repo / ".decisions" / "decisions" / "old.bak").write_text("y", encoding="utf-8")
    commit(repo)
    assert has(review_codes(repo)[1], "stray_decision_file", "error")


def test_normal_repo_has_no_stray_files(accepted):
    repo, pg = accepted
    assert not has(issue_codes(repo), "stray_decision_file")
    git(repo, "checkout", "-q", "-b", "f")
    DecisionService(repo).comment(pg.id, actor=ASHA, text="x")
    commit(repo)
    assert not has(review_codes(repo)[1], "stray_decision_file")


# ---------------------------------------------------------------- H7 / H8

def interleaved_merge(repo, pg, per_branch=2, amend=False):
    """Two branches each add events to pg, interleaved in time, then merge both into one branch."""
    now = datetime.now(timezone.utc) + timedelta(seconds=1)
    tick = count()

    def clock():
        return now + timedelta(seconds=next(tick))

    for branch in ("x", "y"):
        git(repo, "branch", branch, "main")
    services = {branch: DecisionService(repo, clock=clock) for branch in ("x", "y")}
    for i in range(per_branch):
        for branch in ("x", "y"):
            git(repo, "checkout", "-q", branch)
            if amend and i == per_branch - 1:
                services[branch].amend(pg.id, actor=ASHA, note=f"{branch} rescopes", scope=Scope(paths=[f"src/{branch}"]))
            else:
                services[branch].comment(pg.id, actor=ASHA, text=f"{branch}{i}")
            commit(repo, f"{branch}{i}")
    git(repo, "checkout", "-q", "-b", "m", "main")
    git(repo, "merge", "-q", "--no-ff", "x", "-m", "mx")
    merge = subprocess.run(["git", "-C", str(repo), "merge", "--no-ff", "y", "-m", "my"], capture_output=True, text=True)
    return merge.returncode == 0


@pytest.mark.parametrize("per_branch", [2, 3])
def test_interleaved_branches_merge_without_chain_broken(accepted, per_branch):
    repo, pg = accepted
    assert interleaved_merge(repo, pg, per_branch)
    codes = issue_codes(repo)
    assert not has(codes, "chain_broken")
    assert not any(lv == "error" for _, lv in codes), codes
    report, found = review_codes(repo, "main", "HEAD")
    assert not has(found, "chain_broken")
    assert not report.failed("errors"), found


def test_interleaved_amends_are_repaired_and_agree(accepted, monkeypatch, capsys):
    repo, pg = accepted
    if not interleaved_merge(repo, pg, 2, amend=True):
        git(repo, "checkout", "--ours", ".")
        commit(repo, "resolve")
    monkeypatch.chdir(repo)
    codes = issue_codes(repo)
    assert not has(codes, "chain_broken")
    assert has(codes, "hash_mismatch", "error")
    assert main(["repair"]) == 0
    out = capsys.readouterr().out
    commit(repo, "repair")
    assert not any(lv == "error" for _, lv in issue_codes(repo)), issue_codes(repo)
    report, found = review_codes(repo, "main", "HEAD")
    assert not report.failed("errors"), found
    assert main(["repair"]) == 0
    assert "nothing to repair" in capsys.readouterr().out.lower()
    assert "rescopes" in out


def test_dangling_prev_hash_is_still_chain_broken(accepted):
    repo, pg = accepted
    git(repo, "checkout", "-q", "-b", "f")
    DecisionService(repo).comment(pg.id, actor=ASHA, text="one")
    path = max((repo / ".decisions" / "journal").glob("*.json"))
    text = path.read_text(encoding="utf-8")
    path.write_text(re.sub(r'"prev_hash": "sha256:[0-9a-f]{64}"', '"prev_hash": "sha256:' + "0" * 64 + '"', text), encoding="utf-8")
    commit(repo)
    assert has(issue_codes(repo), "chain_broken", "error")
    assert has(review_codes(repo)[1], "chain_broken", "error")


def test_hash_mismatch_message_hints_repair_on_a_fork(accepted):
    repo, pg = accepted
    if not interleaved_merge(repo, pg, 2, amend=True):
        git(repo, "checkout", "--ours", ".")
        commit(repo, "resolve")
    issues = [i for i in review.verify_worktree(repo).issues if i.code == "hash_mismatch"]
    assert issues
    assert "decigraph repair --dry-run" in issues[0].message
    assert "edited by hand" not in issues[0].message
    report, _ = review_codes(repo, "main", "HEAD")
    messages = [f.message for f in report.findings if f.code == "hash_mismatch"]
    assert messages and "decigraph repair --dry-run" in messages[0]


def test_hash_mismatch_message_still_says_hand_edit_without_a_fork(accepted):
    repo, pg = accepted
    path = decision_file(repo, pg)
    path.write_text(path.read_text(encoding="utf-8").replace("Use PostgreSQL", "Use Mongo"), encoding="utf-8")
    issues = [i for i in review.verify_worktree(repo).issues if i.code == "hash_mismatch"]
    assert issues and "by hand" in issues[0].message


def kept_side_merge(repo, pg, keep):
    """x and y each rescope pg; merge y into x and keep one side's file."""
    now = datetime.now(timezone.utc) + timedelta(seconds=1)
    tick = count()

    def clock():
        return now + timedelta(seconds=next(tick))

    for branch in ("x", "y"):
        git(repo, "checkout", "-q", "-b", branch, "main")
        DecisionService(repo, clock=clock).amend(pg.id, actor=ASHA, note=f"{branch} widens scope",
                                                 scope=Scope(paths=[f"src/{branch}"]))
        commit(repo, branch)
    git(repo, "checkout", "-q", "-b", "m", "x")
    merge = subprocess.run(["git", "-C", str(repo), "merge", "y", "-m", "merge"], capture_output=True, text=True)
    assert merge.returncode != 0
    git(repo, "checkout", "--ours" if keep == "x" else "--theirs", f".decisions/decisions/{pg.id}.md")
    commit(repo, "resolve")


def test_merge_keeping_one_side_reports_the_dropped_change_and_repair_prints_it(accepted, monkeypatch, capsys):
    repo, pg = accepted
    kept_side_merge(repo, pg, "y")          # y is the newest event: consistent, but x's rescope is gone
    dropped = [i for i in review.verify_worktree(repo).issues if i.code == "merge_dropped_change"]
    assert dropped and dropped[0].level == "warning"
    assert "x widens scope" in dropped[0].message and "amend" in dropped[0].message
    _, found = review_codes(repo)
    assert has(found, "merge_dropped_change", "warning")
    monkeypatch.chdir(repo)
    assert main(["repair"]) == 0
    assert "x widens scope" in capsys.readouterr().out


def test_repair_after_keeping_the_older_side_prints_what_it_dropped(accepted, monkeypatch, capsys):
    repo, pg = accepted
    kept_side_merge(repo, pg, "x")          # keeps the older event's file: hash_mismatch -> relink
    monkeypatch.chdir(repo)
    assert has(issue_codes(repo), "hash_mismatch", "error")
    assert main(["repair", "--dry-run"]) == 0
    assert "y widens scope" in capsys.readouterr().out
    assert main(["repair"]) == 0
    assert "y widens scope" in capsys.readouterr().out
    commit(repo, "repair")
    assert not any(lv == "error" for _, lv in issue_codes(repo))
    assert not has(issue_codes(repo), "merge_dropped_change")      # acknowledged by the relink


def test_no_dropped_change_in_a_plain_linear_history(accepted):
    repo, pg = accepted
    DecisionService(repo).amend(pg.id, actor=ASHA, scope=Scope(paths=["src/a"]))
    DecisionService(repo).amend(pg.id, actor=ASHA, scope=Scope(paths=["src/b"]))
    assert not has(issue_codes(repo), "merge_dropped_change")


def test_pure_dag_check_allows_interleaved_forks_and_rejects_cycles_and_dangling():
    from decigraph import verify
    from decigraph.service.journal import JournalEvent

    def ev(n, prev, at):
        event = JournalEvent(event_id=f"evt_{n:032x}", timestamp=datetime(2026, 1, 1, 0, 0, at, tzinfo=timezone.utc),
                             actor=ASHA, action="comment", decision_ids=["dec_a"], prev_hash=prev)
        return verify.HashedEvent(event, "sha256:" + f"{n:064x}")

    base = ev(1, None, 1)
    x1, y1 = ev(2, base.file_hash, 2), ev(3, base.file_hash, 3)
    x2, y2 = ev(4, x1.file_hash, 4), ev(5, y1.file_hash, 5)          # x1 y1 x2 y2: interleaved branches
    assert [i.level for i in verify.check_chain([], [base, x1, y1, x2, y2])] == ["info"]
    dangling = ev(6, "sha256:" + "9" * 64, 6)
    assert [i.code for i in verify.check_chain([base], [dangling])] == ["chain_broken"]
    a, b = ev(7, None, 7), ev(8, None, 8)
    loop_a = verify.HashedEvent(a.event.model_copy(update={"prev_hash": b.file_hash}), a.file_hash)
    loop_b = verify.HashedEvent(b.event.model_copy(update={"prev_hash": a.file_hash}), b.file_hash)
    assert {i.code for i in verify.check_chain([], [loop_a, loop_b])} == {"chain_broken"}
