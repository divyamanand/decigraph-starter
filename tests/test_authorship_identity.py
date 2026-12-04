"""X2 / X2b / X19: committer e-mail is untrusted; aliases, mailmap, trusted committers; timestamp window."""
import os
import subprocess
from datetime import datetime, timedelta, timezone

import pytest
from decigraph import Decision, DecisionService, Scope, review
from decigraph.service import Actor
from decigraph.service.policy import DecisionPolicy
from conftest import git
from forge import hash_of, write_event

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")
CEO = Actor.human("ceo@x.com", name="The CEO")
MALLORY = ("Mallory", "mallory@evil.test")


def commit(repo, message="change", author=None, committer=None, env_extra=None):
    git(repo, "add", "-A")
    env = {**os.environ}
    if author:
        env.update(GIT_AUTHOR_NAME=author[0], GIT_AUTHOR_EMAIL=author[1])
    if committer:
        env.update(GIT_COMMITTER_NAME=committer[0], GIT_COMMITTER_EMAIL=committer[1])
    env.update(env_extra or {})
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "--allow-empty", "-m", message],
                   check=True, env=env, capture_output=True)


def found(report, *wanted):
    return [(f.code, f.level) for f in report.findings if f.code in wanted]


AUTH = ("actor_commit_mismatch", "actor_unchecked", "commit_unsigned", "event_timestamp_skew")


def make_project(repo, config=""):
    service = DecisionService(repo)
    (repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    if config:
        (repo / ".decisions" / "config.yaml").write_text(config, encoding="utf-8")
    pg = service.propose(Decision(title="Use PostgreSQL", summary="S", scope=Scope(paths=["src/db"])), actor=ASHA).decisions[0]
    commit(repo, "Start")
    git(repo, "checkout", "-q", "-b", "feature")
    return service, pg


def test_committer_email_alone_does_not_vouch_for_an_event(git_repo):
    service, pg = make_project(git_repo)
    service.comment(pg.id, actor=CEO, text="forged")
    commit(git_repo, author=MALLORY, committer=("CEO", "ceo@x.com"))
    assert found(review.review(git_repo, "main", "HEAD"), *AUTH) == [("actor_commit_mismatch", "error")]


def test_author_alias_maps_a_noreply_author_to_the_person(git_repo):
    service, pg = make_project(git_repo, "author_aliases:\n  12345+ben@users.noreply.github.com: ben@example.com\n")
    service.comment(pg.id, actor=BEN, text="by ben")
    commit(git_repo, author=("Ben", "12345+ben@users.noreply.github.com"))
    assert found(review.review(git_repo, "main", "HEAD"), *AUTH) == []


def test_alias_in_head_config_does_not_count_until_it_is_on_the_base(git_repo):
    service, pg = make_project(git_repo, "required_approvals: 1\n")
    (git_repo / ".decisions" / "config.yaml").write_text(
        "author_aliases:\n  mallory@evil.test: ceo@x.com\n", encoding="utf-8")
    service.comment(pg.id, actor=CEO, text="forged")
    commit(git_repo, author=MALLORY)
    assert ("actor_commit_mismatch", "error") in found(review.review(git_repo, "main", "HEAD"), *AUTH)


def test_mailmap_is_respected(git_repo):
    service, pg = make_project(git_repo)
    (git_repo / ".mailmap").write_text("Ben Okoro <ben@example.com> <old.ben@elsewhere.test>\n", encoding="utf-8")
    service.comment(pg.id, actor=BEN, text="by ben")
    commit(git_repo, author=("Ben", "old.ben@elsewhere.test"))
    assert found(review.review(git_repo, "main", "HEAD"), *AUTH) == []


def test_co_authored_by_trailer_vouches_for_an_aliased_person(git_repo):
    service, pg = make_project(git_repo, "author_aliases:\n  12+ben@users.noreply.github.com: ben@example.com\n")
    service.comment(pg.id, actor=BEN, text="pair work")
    commit(git_repo, "pair\n\nCo-authored-by: Ben Okoro <ben@example.com>", author=MALLORY)
    assert found(review.review(git_repo, "main", "HEAD"), *AUTH) == []


def test_trusted_committer_bot_may_carry_events_for_anyone(git_repo):
    service, pg = make_project(git_repo, "trusted_committers:\n  - sync@bots.test\n")
    service.comment(pg.id, actor=BEN, text="by ben, committed by the sync bot")
    commit(git_repo, author=("Sync", "sync@bots.test"))
    assert found(review.review(git_repo, "main", "HEAD"), *AUTH) == []


def test_untrusted_bot_looking_committer_is_not_enough(git_repo):
    service, pg = make_project(git_repo)
    service.comment(pg.id, actor=CEO, text="forged")
    commit(git_repo, author=MALLORY, committer=("Bot", "x[bot]@users.noreply.github.com"))
    assert found(review.review(git_repo, "main", "HEAD"), *AUTH) == [("actor_commit_mismatch", "error")]


def test_squash_with_many_events_is_one_finding_not_a_flood(git_repo):
    service, pg = make_project(git_repo)
    for i in range(6):
        service.comment(pg.id, actor=ASHA if i % 2 else BEN, text=f"n{i}")
    commit(git_repo, "squash", author=("Sam", "sam@example.com"))
    assert found(review.review(git_repo, "main", "HEAD"), *AUTH) == [("actor_commit_mismatch", "error")]


def test_squash_is_still_an_error_when_every_person_is_mapped(git_repo):
    service, pg = make_project(
        git_repo, "identities:\n  asha@example.com: asha-r\n  ben@example.com: ben-o\n")
    for i in range(4):
        service.comment(pg.id, actor=ASHA if i % 2 else BEN, text=f"n{i}")
    commit(git_repo, "squash", author=("Sam", "sam@example.com"))
    assert found(review.review(git_repo, "main", "HEAD"), *AUTH) == [("actor_commit_mismatch", "error")]


def test_require_signed_commits_rejects_unsigned_commits(git_repo):
    service, pg = make_project(git_repo, "require_signed_commits: true\n")
    service.comment(pg.id, actor=ASHA, text="mine")
    commit(git_repo)
    report = review.review(git_repo, "main", "HEAD")
    assert found(report, *AUTH) == [("commit_unsigned", "error")]
    assert report.failed("errors")


def test_require_signed_commits_accepts_a_good_signature(git_repo, monkeypatch):
    from decigraph import authorship
    service, pg = make_project(git_repo, "require_signed_commits: true\n")
    service.comment(pg.id, actor=ASHA, text="mine")
    commit(git_repo)
    monkeypatch.setattr(authorship, "_signature_status", lambda root, sha: "G")
    assert found(review.review(git_repo, "main", "HEAD"), *AUTH) == []


def test_unsigned_commits_are_fine_without_the_policy(git_repo):
    service, pg = make_project(git_repo)
    service.comment(pg.id, actor=ASHA, text="mine")
    commit(git_repo)
    assert found(review.review(git_repo, "main", "HEAD"), *AUTH) == []


def test_turning_off_require_signed_commits_is_a_weakening():
    old = DecisionPolicy.parse("require_signed_commits: true\n")
    assert old.weakened_by(DecisionPolicy()) == ["require_signed_commits turned off"]


def test_backdated_event_outside_the_commit_window_is_flagged(git_repo):
    service, pg = make_project(git_repo)
    write_event(git_repo, pg.id, after_hash=hash_of(git_repo / ".decisions" / "decisions" / f"{pg.id}.md"),
                actor=ASHA, action="comment", when=datetime.now(timezone.utc) - timedelta(days=60))
    commit(git_repo)
    assert ("event_timestamp_skew", "warning") in found(review.review(git_repo, "main", "HEAD"), *AUTH)
    assert review.review(git_repo, "main", "HEAD").failed("tamper")


def test_event_inside_the_window_is_fine_even_when_the_commit_is_old(git_repo):
    service, pg = make_project(git_repo)
    service.comment(pg.id, actor=ASHA, text="mine")
    old = (datetime.now(timezone.utc) - timedelta(days=40)).isoformat()
    commit(git_repo, env_extra={"GIT_AUTHOR_DATE": old, "GIT_COMMITTER_DATE": old})
    assert ("event_timestamp_skew", "warning") in found(review.review(git_repo, "main", "HEAD"), *AUTH)
    # a rebase keeps the old author date but moves the committer date to now: the window spans both
    service2 = DecisionService(git_repo)
    service2.comment(pg.id, actor=ASHA, text="again")
    old2 = (datetime.now(timezone.utc) - timedelta(days=2, hours=1)).isoformat()
    commit(git_repo, env_extra={"GIT_AUTHOR_DATE": old2})
    skew = [f for f in review.review(git_repo, "main", "HEAD").findings if f.code == "event_timestamp_skew"]
    assert len(skew) == 1       # only the first (40 day old) commit
