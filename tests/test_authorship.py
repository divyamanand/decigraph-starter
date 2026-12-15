"""A7: a new journal event must be attributed to the person who committed it (or be flagged)."""
import os
import subprocess
from datetime import datetime, timedelta, timezone

import pytest
from decigraph import Decision, DecisionService, Scope, review
from decigraph.service import Actor
from conftest import git
from forge import hash_of, write_event

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")
CEO = Actor.human("ceo@x.com", name="The CEO")
MALLORY = ("Mallory", "mallory@evil.test")
SQUASHER = ("Sam Squash", "sam@example.com")
A7 = ("actor_commit_mismatch", "actor_unchecked", "event_out_of_order", "event_in_future", "legacy_event_added")


def commit(repo, message="change", author=None):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message, author=author)


def codes(report, *wanted):
    return [(f.code, f.level) for f in report.findings if f.code in (wanted or A7)]


@pytest.fixture
def project(git_repo):
    service = DecisionService(git_repo)
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    pg = service.propose(Decision(title="Use PostgreSQL", summary="S", scope=Scope(paths=["src/db"])), actor=ASHA).decisions[0]
    commit(git_repo, "Start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    return git_repo, service, pg


def current_hash(repo, pg):
    return hash_of(repo / ".decisions" / "decisions" / f"{pg.id}.md")


def test_forged_event_naming_the_ceo_by_a_commit_authored_by_mallory_is_an_error(project):
    repo, service, pg = project
    write_event(repo, pg.id, after_hash=current_hash(repo, pg), actor=CEO, action="comment")
    commit(repo, "totally legit", author=MALLORY)
    report = review.review(repo, "main", "HEAD")
    found = [f for f in report.findings if f.code == "actor_commit_mismatch"]
    assert [f.level for f in found] == ["error"]
    assert "ceo@x.com" in found[0].message and "mallory@evil.test" in found[0].message
    assert report.failed("errors")


def test_forged_agent_event_for_another_person_is_an_error(project):
    repo, service, pg = project
    write_event(repo, pg.id, after_hash=current_hash(repo, pg), action="comment",
                actor=Actor.agent("claude-code", on_behalf_of="ceo@x.com"))
    commit(repo, "agent work", author=MALLORY)
    assert codes(review.review(repo, "main", "HEAD")) == [("actor_commit_mismatch", "error")]


def test_agent_acting_for_the_committer_is_fine(project):
    repo, service, pg = project
    service.comment(pg.id, actor=Actor.agent("claude-code", on_behalf_of="asha@example.com"), text="n")
    commit(repo)
    assert codes(review.review(repo, "main", "HEAD")) == []


def test_matching_is_case_insensitive_and_the_committer_may_match(project):
    repo, service, pg = project
    service.comment(pg.id, actor=Actor.human("Asha@Example.com"), text="n")
    commit(repo)
    assert codes(review.review(repo, "main", "HEAD")) == []
    service.comment(pg.id, actor=BEN, text="authored by someone else, committed by ben")
    git(repo, "add", "-A")
    env = {**os.environ, "GIT_AUTHOR_NAME": MALLORY[0], "GIT_AUTHOR_EMAIL": MALLORY[1],
           "GIT_COMMITTER_NAME": "Ben", "GIT_COMMITTER_EMAIL": "BEN@example.com"}
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "x"], check=True, env=env, capture_output=True)
    # X2: the committer e-mail is untrusted, so a matching committer no longer vouches for the event.
    assert codes(review.review(repo, "main", "HEAD")) == [("actor_commit_mismatch", "error")]


def test_multi_author_branch_has_no_findings(project):
    repo, service, pg = project
    service.comment(pg.id, actor=ASHA, text="asha proposes")
    commit(repo, "asha", author=("Asha Rao", "asha@example.com"))
    service.comment(pg.id, actor=BEN, text="ben accepts")
    commit(repo, "ben", author=("Ben Okoro", "ben@example.com"))
    assert codes(review.review(repo, "main", "HEAD")) == []


def test_one_actor_who_is_not_the_committer_is_an_error(project):
    repo, service, pg = project
    service.comment(pg.id, actor=BEN, text="by ben")
    commit(repo, "squash", author=SQUASHER)
    assert codes(review.review(repo, "main", "HEAD")) == [("actor_commit_mismatch", "error")]


def test_squash_of_events_by_several_people_is_an_error(project):
    repo, service, pg = project
    service.comment(pg.id, actor=ASHA, text="one")
    service.comment(pg.id, actor=BEN, text="two")
    commit(repo, "squash", author=SQUASHER)
    assert codes(review.review(repo, "main", "HEAD")) == [("actor_commit_mismatch", "error")]   # one per commit and person


def test_commit_by_a_known_bot_is_an_error_unless_trusted(git_repo):
    service = DecisionService(git_repo)
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    (git_repo / ".decisions" / "config.yaml").write_text("identities:\n  merge@bots.test: merge-bot\n", encoding="utf-8")
    pg = service.propose(Decision(title="Use PostgreSQL", summary="S"), actor=ASHA).decisions[0]
    commit(git_repo, "Start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    service.comment(pg.id, actor=BEN, text="by ben")
    commit(git_repo, "bot merge", author=("Merge Bot", "merge@bots.test"))
    assert codes(review.review(git_repo, "main", "HEAD")) == [("actor_commit_mismatch", "error")]


def test_shallow_clone_is_a_warning_not_an_error(project, tmp_path):
    repo, service, pg = project
    service.comment(pg.id, actor=BEN, text="by ben")
    commit(repo, "x", author=("Ben Okoro", "ben@example.com"))
    clone = tmp_path / "shallow"
    subprocess.run(["git", "clone", "-q", "--depth", "1", "--no-single-branch", repo.resolve().as_uri(), str(clone)],
                   check=True, capture_output=True, timeout=90)
    git(clone, "checkout", "-q", "feature")
    git(clone, "config", "user.email", "z@example.com")
    git(clone, "config", "user.name", "Z")
    result = codes(review.review(clone, "origin/main", "HEAD"))
    assert result and all(item == ("actor_unchecked", "warning") for item in result)


def test_backdated_event_is_out_of_order(project):
    repo, service, pg = project
    service.comment(pg.id, actor=ASHA, text="now")
    commit(repo, "ok")
    write_event(repo, pg.id, after_hash=current_hash(repo, pg), actor=ASHA, action="comment",
                when=datetime.now(timezone.utc) - timedelta(days=30))
    commit(repo, "backdated")
    assert ("event_out_of_order", "error") in codes(review.review(repo, "main", "HEAD"))


def test_event_far_in_the_future_is_a_warning(project):
    repo, service, pg = project
    write_event(repo, pg.id, after_hash=current_hash(repo, pg), actor=ASHA, action="comment",
                when=datetime.now(timezone.utc) + timedelta(days=3))
    commit(repo, "future")
    assert codes(review.review(repo, "main", "HEAD")) == [("event_in_future", "warning")]


def test_uncommitted_events_are_not_attributed(project):
    repo, service, pg = project
    write_event(repo, pg.id, after_hash=current_hash(repo, pg), actor=CEO, action="comment")
    assert codes(review.review(repo, "main"), "actor_commit_mismatch", "actor_unchecked") == []


def test_new_legacy_event_that_is_the_newest_is_an_error(project):
    repo, service, pg = project
    write_event(repo, pg.id, after_hash=None, actor=ASHA, action="comment", schema="1.0", chain=False)
    commit(repo, "legacy")
    assert ("legacy_event_added", "error") in codes(review.review(repo, "main", "HEAD"))
