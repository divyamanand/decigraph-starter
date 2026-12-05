"""A person's rejection that a merge resolution drops stays an error whichever event is newer; the recorded
`repair --keep-over-rejection` choice clears review too; the flag needs a real id prefix."""
import subprocess

import pytest

from conftest import git

from decigraph import Decision, DecisionService, Scope, review
from decigraph.cli import main
from decigraph.service import Actor

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")
CARA = Actor.human("cara@example.com", name="Cara Diaz")
DAN = Actor.human("dan@example.com", name="Dan Fox")
AUTHOR = {"asha": ("Asha Rao", "asha@example.com"), "ben": ("Ben Okoro", "ben@example.com"),
          "cara": ("Cara Diaz", "cara@example.com"), "dan": ("Dan Fox", "dan@example.com")}
CONFIG = "approvers: [asha@example.com, ben@example.com, cara@example.com]\n"


def commit(repo, message, who="asha"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message, author=AUTHOR[who])


def merge_conflicting(repo, other):
    done = subprocess.run(["git", "-C", str(repo), "merge", other, "-m", "merge"], capture_output=True, text=True,
                          env={**__import__("os").environ, "GIT_AUTHOR_NAME": "Dan Fox",
                               "GIT_AUTHOR_EMAIL": "dan@example.com", "GIT_COMMITTER_NAME": "Dan Fox",
                               "GIT_COMMITTER_EMAIL": "dan@example.com"})
    return done.returncode != 0


def setup_proposal(repo):
    (repo / ".decisions").mkdir(exist_ok=True)
    (repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    (repo / ".decisions" / "config.yaml").write_text(CONFIG, encoding="utf-8")
    proposal = DecisionService(repo).propose(
        Decision(title="Use PostgreSQL", summary="S", scope=Scope(paths=["src/db"])), actor=ASHA).decisions[0]
    commit(repo, "base")
    return proposal


def contested(repo, first="reject"):
    """X rejects (Ben), Y accepts (Cara); integ merges both and resolves with the accepted file, committed by Dan
    (not an approver). ``first`` is the branch whose event is recorded first (so the other has the later timestamp)."""
    pg = setup_proposal(repo)

    def reject():
        git(repo, "checkout", "-q", "-b", "X", "main")
        DecisionService(repo).reject(pg.id, actor=BEN, reason="too costly")
        commit(repo, "reject", "ben")

    def accept():
        git(repo, "checkout", "-q", "-b", "Y", "main")
        DecisionService(repo).accept(pg.id, actor=CARA)
        commit(repo, "accept", "cara")
    for step in ((reject, accept) if first == "reject" else (accept, reject)):
        step()
    git(repo, "checkout", "-q", "main")
    git(repo, "checkout", "-q", "-b", "integ")
    assert not merge_conflicting(repo, "X")
    assert merge_conflicting(repo, "Y"), "the two decisions must conflict in git"
    git(repo, "checkout", "--theirs", "--", f".decisions/decisions/{pg.id}.md")
    commit(repo, "integration", "dan")
    return pg


@pytest.mark.parametrize("first", ["reject", "accept"], ids=["accept-is-newer", "reject-is-newer"])
def test_dropped_rejection_is_an_error_whichever_event_is_newer(git_repo, first):
    contested(git_repo, first)
    found = {(i.code, i.level) for i in review.verify_worktree(git_repo).issues}
    assert ("status_regression", "error") in found, found
    report = review.review(git_repo, "main", "HEAD")
    assert any(f.code == "status_regression" and f.level == "error" for f in report.findings), report.findings
    assert report.failed("errors")


def test_repair_does_not_say_nothing_to_repair_and_a_non_approver_cannot_settle(git_repo, monkeypatch, capsys):
    pg = contested(git_repo, "reject")
    monkeypatch.chdir(git_repo)
    git(git_repo, "config", "user.email", "dan@example.com")
    capsys.readouterr()
    code = main(["repair", "--acknowledge", "--keep-over-rejection", pg.id])
    captured = capsys.readouterr()
    assert code != 0 and "Nothing to repair" not in captured.out, (captured.out, captured.err)
    assert "approve" in captured.err, captured.err
    assert ("status_regression", "error") in {(i.code, i.level) for i in review.verify_worktree(git_repo).issues}


def test_an_approver_can_record_the_choice_and_review_then_passes(git_repo, monkeypatch, capsys):
    pg = contested(git_repo, "reject")
    monkeypatch.chdir(git_repo)
    git(git_repo, "config", "user.email", "cara@example.com")
    git(git_repo, "config", "user.name", "Cara Diaz")
    assert main(["repair", "--acknowledge"]) != 0                       # needs the explicit flag
    assert main(["repair", "--acknowledge", "--keep-over-rejection", pg.id]) == 0
    commit(git_repo, "repair", "cara")
    found = {(i.code, i.level) for i in review.verify_worktree(git_repo).issues}
    assert ("status_regression", "error") not in found, found
    report = review.review(git_repo, "main", "HEAD")
    assert not [f for f in report.findings if f.code == "status_regression"], report.findings


def test_keep_over_rejection_clears_review_when_the_base_already_holds_the_rejection(git_repo, monkeypatch):
    """R5-2: base = X (rejected); the PR keeps the proposal over it and an approver records that with repair."""
    pg = contested(git_repo, "accept")
    monkeypatch.chdir(git_repo)
    git(git_repo, "config", "user.email", "cara@example.com")
    git(git_repo, "config", "user.name", "Cara Diaz")
    assert main(["repair", "--acknowledge", "--keep-over-rejection", pg.id]) == 0
    commit(git_repo, "repair", "cara")
    report = review.review(git_repo, "X", "HEAD")
    assert not [f for f in report.findings if f.code == "status_regression"], report.findings


@pytest.mark.parametrize("flag", ["dec_", "dec", "dec_a", "dec_123"])
def test_keep_over_rejection_needs_a_real_id_prefix(git_repo, monkeypatch, capsys, flag):
    contested(git_repo, "reject")
    monkeypatch.chdir(git_repo)
    git(git_repo, "config", "user.email", "cara@example.com")
    capsys.readouterr()
    code = main(["repair", "--acknowledge", "--keep-over-rejection", flag])
    err = capsys.readouterr().err
    assert code != 0 and "at least 8" in err, err
    assert ("status_regression", "error") in {(i.code, i.level) for i in review.verify_worktree(git_repo).issues}


def test_amend_versus_accept_race_names_a_passing_route(git_repo):
    """Keeping the amended proposal over a landed accept cannot pass review (an accepted text is fixed): the repair
    plan says so and names the routes that do pass."""
    from decigraph import repair
    pg = setup_proposal(git_repo)
    git(git_repo, "checkout", "-q", "-b", "Y", "main")
    DecisionService(git_repo).accept(pg.id, actor=CARA)
    commit(git_repo, "accept", "cara")
    git(git_repo, "checkout", "-q", "-b", "X", "main")
    DecisionService(git_repo).amend(pg.id, actor=ASHA, summary="Use PostgreSQL 16")
    commit(git_repo, "amend", "asha")
    assert merge_conflicting(git_repo, "Y")
    git(git_repo, "checkout", "--ours", "--", f".decisions/decisions/{pg.id}.md")
    git(git_repo, "add", "-A")
    items = repair.plan(git_repo, ".decisions", acknowledge=True)
    text = "\n".join(repair.describe(item) for item in items)
    assert "accepted" in text and "correct" in text and "supersede" in text, text


def test_a_hand_forged_sibling_accept_after_a_rejection_is_an_error_in_verify(git_repo):
    """R5-3: verify alone (no base) must see a rejection resurrected by an accept that is a sibling of the reject."""
    contested(git_repo, "reject")
    assert ("status_regression", "error") in {(i.code, i.level) for i in review.verify_worktree(git_repo).issues}
