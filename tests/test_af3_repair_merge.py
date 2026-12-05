"""Repair / merge / retire (R5-1, R5-2, R5-5, IOT-7, SOX-3): a second merge cannot silently keep ACCEPTED over a
person's reject; an override is a visible warning naming both people; dropped changes are reported once."""
import os
import subprocess

import pytest

from conftest import git

from decigraph import Decision, DecisionService, Scope, review
from decigraph.cli import main
from decigraph.service import Actor

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")
CARA = Actor.human("cara@example.com", name="Cara Diaz")
AUTHOR = {"asha": ("Asha Rao", "asha@example.com"), "ben": ("Ben Okoro", "ben@example.com"),
          "cara": ("Cara Diaz", "cara@example.com")}
CONFIG = "approvers: [asha@example.com, ben@example.com, cara@example.com]\nallow_self_approval: false\n"


def commit(repo, message, who="cara"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message, author=AUTHOR[who])


def merge(repo, other, who="cara"):
    name, email = AUTHOR[who]
    env = {**os.environ, "GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email,
           "GIT_COMMITTER_NAME": name, "GIT_COMMITTER_EMAIL": email}
    return subprocess.run(["git", "-C", str(repo), "merge", other, "-m", f"merge {other}", "--no-edit"],
                          capture_output=True, text=True, env=env).returncode != 0


def as_person(repo, monkeypatch, who):
    monkeypatch.chdir(repo)
    git(repo, "config", "user.email", AUTHOR[who][1])
    git(repo, "config", "user.name", AUTHOR[who][0])


def swarm(repo, monkeypatch):
    """R5-1: branches rej (Ben rejects), acc (Cara accepts), imp (Cara implements); merge imp, rej (keep rejected,
    repair), then acc (keep accepted). Leaves the tree at the second, unrepaired merge."""
    (repo / ".decisions").mkdir(exist_ok=True)
    (repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    (repo / ".decisions" / "config.yaml").write_text(CONFIG, encoding="utf-8")
    pg = DecisionService(repo).propose(
        Decision(title="Rate limit payments", summary="100 requests per minute.", scope=Scope(paths=["src/pay"])),
        actor=ASHA).decisions[0]
    commit(repo, "base", "asha")
    path = f".decisions/decisions/{pg.id}.md"
    git(repo, "checkout", "-q", "-b", "rej", "main")
    DecisionService(repo).reject(pg.id, actor=BEN, reason="no")
    commit(repo, "reject", "ben")
    git(repo, "checkout", "-q", "-b", "acc", "main")
    DecisionService(repo).accept(pg.id, actor=CARA)
    commit(repo, "accept", "cara")
    git(repo, "checkout", "-q", "-b", "imp", "main")
    DecisionService(repo).implement(pg.id, actor=CARA, commits=["cafe1234"])
    commit(repo, "implement", "cara")
    git(repo, "checkout", "-q", "-b", "m", "main")
    assert not merge(repo, "imp")
    if merge(repo, "rej"):
        git(repo, "checkout", "--theirs", "--", path)
        commit(repo, "merge rej")
    as_person(repo, monkeypatch, "cara")
    assert main(["repair"]) == 0
    commit(repo, "repair 1")
    if merge(repo, "acc"):
        git(repo, "checkout", "--theirs", "--", path)
        commit(repo, "merge acc")
    return pg


def test_plain_repair_after_a_second_merge_does_not_keep_accepted_over_a_reject(git_repo, monkeypatch, capsys):
    pg = swarm(git_repo, monkeypatch)
    capsys.readouterr()
    code = main(["repair"])
    out = capsys.readouterr()
    assert code != 0 and "--keep-over-rejection" in out.out + out.err, (out.out, out.err)
    assert ("status_regression", "error") in {(i.code, i.level) for i in review.verify_worktree(git_repo).issues}
    assert pg.id


@pytest.mark.parametrize("flag", ["dec_90fd", "dec_0c39", "dec_1234567", "0c39"])
def test_keep_over_rejection_needs_eight_hex_characters_after_dec_prefix(git_repo, monkeypatch, capsys, flag):
    swarm(git_repo, monkeypatch)
    capsys.readouterr()
    code = main(["repair", "--keep-over-rejection", flag])
    err = capsys.readouterr().err
    assert code != 0 and "at least 8" in err and "after dec_" in err, err


def test_a_keep_over_rejection_override_is_a_visible_warning_naming_both_people(git_repo, monkeypatch, capsys):
    pg = swarm(git_repo, monkeypatch)
    assert main(["repair", "--keep-over-rejection", pg.id[:12]]) == 0
    commit(git_repo, "repair 2 (override)")
    report = review.review(git_repo, "main", "HEAD")
    found = [f for f in report.findings if f.code == "rejection_overridden"]
    assert len(found) == 1 and found[0].level == "warning" and found[0].new, report.findings
    assert "Cara Diaz" in found[0].message and "Ben Okoro" in found[0].message, found[0].message
    comment = review.to_markdown(report)
    assert "| warning |" in comment and "Ben Okoro" in comment, comment
    assert report.failed("warnings") and not report.failed("tamper")


def test_a_review_without_an_override_has_no_rejection_overridden(git_repo, monkeypatch):
    swarm(git_repo, monkeypatch)
    report = review.review(git_repo, "main", "HEAD")
    assert not [f for f in report.findings if f.code == "rejection_overridden"]


def accept_vs_reject_keep_reject(repo, monkeypatch):
    (repo / ".decisions").mkdir(exist_ok=True)
    (repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    (repo / ".decisions" / "config.yaml").write_text(CONFIG, encoding="utf-8")
    pg = DecisionService(repo).propose(
        Decision(title="Cache sessions", summary="Sessions are cached.", scope=Scope(paths=["src/s"])),
        actor=ASHA).decisions[0]
    commit(repo, "base", "asha")
    git(repo, "checkout", "-q", "-b", "rej", "main")
    DecisionService(repo).reject(pg.id, actor=BEN, reason="no")
    commit(repo, "reject", "ben")
    git(repo, "checkout", "-q", "-b", "acc", "main")
    DecisionService(repo).accept(pg.id, actor=CARA)
    commit(repo, "accept", "cara")
    git(repo, "checkout", "-q", "rej")
    if merge(repo, "acc"):
        git(repo, "checkout", "--ours", "--", f".decisions/decisions/{pg.id}.md")
        commit(repo, "merge keep reject")
    as_person(repo, monkeypatch, "cara")
    assert main(["repair"]) == 0
    commit(repo, "repair")
    return pg


def test_a_dropped_accept_after_repair_is_one_recorded_merge_choice_in_the_comment(git_repo, monkeypatch):
    accept_vs_reject_keep_reject(git_repo, monkeypatch)
    report = review.review(git_repo, "main", "HEAD")
    found = [f for f in report.findings if f.code == "merge_choice_recorded"]
    assert len(found) == 1 and found[0].level == "warning" and "accept by Cara Diaz" in found[0].message, report.findings
    comment = review.to_markdown(report)
    assert comment.count("recorded merge choice") == 1, comment


def test_the_hash_mismatch_hint_on_a_forked_chain_mentions_rebase():
    from decigraph import verify
    text = verify.mismatch_message("Use PostgreSQL", True)
    assert "rebase" in text and "decigraph repair" in text and "decigraph commit" in text, text
    assert "edited the file by hand" in text, text
