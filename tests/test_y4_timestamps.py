"""H13: work committed days after it was recorded is info, not a failing warning; real backdating stays flagged."""
import os
import subprocess
from datetime import datetime, timedelta, timezone

from conftest import git

from decigraph import Decision, DecisionService, Scope, review
from decigraph.service import Actor

ASHA = Actor.human("asha@example.com", name="Asha Rao")
NOW = datetime.now(timezone.utc)


def days_ago(n):
    return NOW - timedelta(days=n)


def commit(repo, message="change", when=None):
    git(repo, "add", "-A")
    env = {**os.environ}
    if when is not None:
        env.update(GIT_AUTHOR_DATE=when.isoformat(), GIT_COMMITTER_DATE=when.isoformat())
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "--allow-empty", "-m", message],
                   check=True, env=env, capture_output=True)


def codes(report, *wanted):
    return [(f.code, f.level) for f in report.findings if f.code in wanted]


WANT = ("event_timestamp_skew", "event_recorded_earlier", "event_out_of_order")


def project(repo, *, base_when, proposed_when):
    (repo / ".decisions").mkdir(exist_ok=True)
    service = DecisionService(repo, clock=lambda: proposed_when)
    (repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    pg = service.propose(Decision(title="Use PostgreSQL", summary="S", scope=Scope(paths=["src/db"])),
                         actor=ASHA).decisions[0]
    commit(repo, "Start", when=base_when)
    git(repo, "checkout", "-q", "-b", "feature")
    return pg


def test_event_recorded_days_before_the_commit_is_info(git_repo):
    pg = project(git_repo, base_when=days_ago(10), proposed_when=days_ago(9))
    DecisionService(git_repo, clock=lambda: days_ago(3)).comment(pg.id, actor=ASHA, text="worked on it")
    commit(git_repo)                                                  # committed now, three days later
    report = review.review(git_repo, "main", "HEAD")
    assert codes(report, *WANT) == [("event_recorded_earlier", "info")]
    assert not report.failed("tamper")


def test_event_older_than_the_base_commit_stays_a_warning(git_repo):
    pg = project(git_repo, base_when=days_ago(10), proposed_when=days_ago(30))
    DecisionService(git_repo, clock=lambda: days_ago(20)).comment(pg.id, actor=ASHA, text="backdated")
    commit(git_repo)
    report = review.review(git_repo, "main", "HEAD")
    assert ("event_timestamp_skew", "warning") in codes(report, *WANT)
    assert report.failed("tamper")


def test_event_older_than_its_chain_predecessor_stays_flagged(git_repo):
    pg = project(git_repo, base_when=days_ago(20), proposed_when=days_ago(5))
    DecisionService(git_repo, clock=lambda: days_ago(8)).comment(pg.id, actor=ASHA, text="backdated in chain")
    commit(git_repo)
    report = review.review(git_repo, "main", "HEAD")
    found = codes(report, *WANT)
    assert ("event_out_of_order", "error") in found and ("event_timestamp_skew", "warning") in found
    assert report.failed("errors")


def test_event_dated_after_its_commit_stays_a_warning(git_repo):
    pg = project(git_repo, base_when=days_ago(10), proposed_when=days_ago(9))
    DecisionService(git_repo, clock=lambda: NOW + timedelta(days=5)).comment(pg.id, actor=ASHA, text="future")
    commit(git_repo)
    assert ("event_timestamp_skew", "warning") in codes(review.review(git_repo, "main", "HEAD"), *WANT)
