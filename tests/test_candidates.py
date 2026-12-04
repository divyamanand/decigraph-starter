"""N2: review reports candidate conflicts and duplicates between new and accepted decisions."""
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from decigraph import Decision, DecisionService, Scope, candidates, review
from decigraph.service import Actor
from decigraph.service.policy import DecisionPolicy
from conftest import git

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")


def commit(repo, message="change"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message)


def codes(report, code=None):
    return [(f.code, f.level) for f in report.findings if code is None or f.code == code]


class Project:
    def __init__(self, repo):
        self.repo = repo
        self.service = DecisionService(repo)
        (repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")

    def add(self, title, *, paths=(), accept=True, summary="S", rationale="", actor=ASHA):
        decision = self.service.propose(Decision(title=title, summary=summary, rationale=rationale,
                                                 scope=Scope(paths=list(paths))), actor=actor).decisions[0]
        if accept:
            self.service.accept(decision.id, actor=ASHA)
        return decision

    def branch(self):
        commit(self.repo, "base")
        git(self.repo, "checkout", "-q", "-b", "feature")

    def review(self):
        commit(self.repo, "feature")
        return review.review(self.repo, "main", "HEAD")


@pytest.fixture
def project(git_repo):
    git(git_repo, "branch", "-M", "main")
    return Project(git_repo)


def test_postgres_vs_mongodb_on_the_same_path(project):
    project.add("Use PostgreSQL for orders", paths=["src/orders"])
    project.branch()
    project.add("Use MongoDB for orders", paths=["src/orders/store.py"])
    report = project.review()
    found = [f for f in report.findings if f.code == "candidate_conflict"]
    assert len(found) == 1 and found[0].level == "warning"
    assert "decigraph link" in found[0].message and "conflicts_with" in found[0].message
    assert "supersede" in found[0].message
    assert not report.failed("conflicts")            # a warning does not fail the default tier
    assert report.failed("warnings")


def test_exact_duplicate_accepted_in_the_pr_is_an_error(project):
    project.add("Use Kafka for event ingestion", paths=["src/events"])
    project.branch()
    project.add("Use Kafka for event ingestion", paths=["src/events/consumer"])
    report = project.review()
    assert codes(report, "duplicate_decision") == [("duplicate_decision", "error")]
    assert codes(report, "candidate_conflict") == []
    assert report.failed("errors")


def test_exact_duplicate_only_proposed_is_a_warning(project):
    project.add("Use Kafka for event ingestion", paths=["src/events"])
    project.branch()
    project.add("use kafka for event ingestion!", paths=["src/events"], accept=False)
    report = project.review()
    assert codes(report, "duplicate_decision") == []
    assert codes(report, "candidate_conflict") == [("candidate_conflict", "warning")]


def test_exact_duplicate_without_overlapping_scope_is_not_flagged(project):
    project.add("Use Kafka for event ingestion", paths=["src/events"])
    project.branch()
    project.add("Use Kafka for event ingestion", paths=["services/other"])
    assert [c for c in codes(project.review()) if c[0] in ("duplicate_decision", "candidate_conflict")] == []


def test_replacement_language_zustand_vs_redux(project):
    project.add("Adopt Redux Toolkit for global state", paths=["src/web"])
    project.branch()
    project.add("Use Zustand for client state", paths=["src/web/store"], accept=False,
                summary="Zustand is simpler. We will replace Redux Toolkit in all new screens.")
    report = project.review()
    found = [f for f in report.findings if f.code == "candidate_conflict"]
    assert len(found) == 1 and "replacement" in found[0].message and "redux" in found[0].message


def test_unrelated_decisions_with_overlapping_paths_are_not_flagged(project):
    project.add("Use PostgreSQL for orders", paths=["src"])
    project.add("Adopt Redux Toolkit for global state", paths=["src/web"])
    project.branch()
    project.add("Use structured JSON logging", paths=["src/web"])
    project.add("Rotate API keys every 90 days", paths=["src"])
    project.add("Use Redis for session cache", paths=["src/web"], summary="Instead of in-memory sessions.")
    project.add("Require code review for database migrations", paths=["src/orders"])
    report = project.review()
    assert codes(report, "candidate_conflict") == [] and codes(report, "duplicate_decision") == []


def test_already_linked_pair_is_not_reported_again(project):
    first = project.add("Use PostgreSQL for orders", paths=["src/orders"])
    project.branch()
    second = project.add("Use MongoDB for orders", paths=["src/orders"])
    project.service.link(second.id, "conflicts_with", first.id, actor=ASHA)
    report = project.review()
    assert codes(report, "candidate_conflict") == []


def test_unchanged_pairs_on_the_base_are_not_reported(project):
    project.add("Use PostgreSQL for orders", paths=["src/orders"])
    project.add("Use MongoDB for orders", paths=["src/orders"])
    project.branch()
    project.add("Use structured JSON logging", paths=["src/web"])
    assert codes(project.review(), "candidate_conflict") == []


def test_newly_accepted_proposal_is_checked(project):
    project.add("Use PostgreSQL for orders", paths=["src/orders"])
    waiting = project.add("Use MongoDB for orders", paths=["src/orders"], accept=False)
    project.branch()
    project.service.accept(waiting.id, actor=ASHA)
    assert codes(project.review(), "candidate_conflict") == [("candidate_conflict", "warning")]


def test_candidate_check_off_disables_it(project):
    (project.repo / ".decisions" / "config.yaml").write_text("candidate_check: off\n", encoding="utf-8")
    project.service = DecisionService(project.repo)
    project.add("Use PostgreSQL for orders", paths=["src/orders"])
    project.branch()
    project.add("Use MongoDB for orders", paths=["src/orders"])
    assert codes(project.review(), "candidate_conflict") == []


def test_unknown_candidate_check_is_rejected_by_the_config():
    from decigraph.service.errors import InvalidConfig
    assert DecisionPolicy.parse("candidate_check: heuristic\n").candidate_check == "heuristic"
    assert DecisionPolicy().candidate_check == "heuristic"
    with pytest.raises(InvalidConfig):
        DecisionPolicy.parse("candidate_check: embeddings\n")


def test_turning_the_check_off_counts_as_weakening():
    assert DecisionPolicy().weakened_by(DecisionPolicy(candidate_check="off")) == ["candidate_check turned off"]


def test_registered_checker_hook_is_called():
    seen = []
    candidates.register_checker("spy", lambda to_check, accepted, linked: seen.append(len(to_check)) or [])
    try:
        now = datetime.now(timezone.utc)
        new = Decision(title="Use X for Y", summary="S", scope=Scope(paths=["a"]))
        after = SimpleNamespace(decisions={new.id: new}, edges={})
        before = SimpleNamespace(decisions={}, edges={})
        candidates.review_findings(SimpleNamespace(candidate_check="spy"), before, after)
        assert seen == [1] and now
    finally:
        del candidates.CHECKERS["spy"]


@pytest.mark.parametrize("new_title, summary, other_title, expected", [
    ("Use Zustand for state", "Instead of Redux", "Adopt Redux Toolkit for state", True),
    ("Use Zustand for state", "Not instead of anything", "Adopt Redux Toolkit", False),
    ("Drop Celery", "No longer needed", "Use Celery for background jobs", True),
    ("Switch to Postgres", "We switch from MySQL", "Use MySQL for billing", True),
    ("Use Redis for sessions", "Rather than Memcached", "Use Memcached for sessions", True),
    ("Deprecate the legacy API", "Deprecated in favour of v2", "Use REST for the public API", False),
    ("Use Postgres for billing", "Drop the orders table", "Use Postgres for orders", False),
])
def test_heuristic_rules_on_titles_and_text(new_title, summary, other_title, expected):
    other = Decision(title=other_title, summary="S", status="accepted", decided_by="human:a", decided_at=datetime.now(timezone.utc),
                     scope=Scope(paths=["src"]))
    new = Decision(title=new_title, summary=summary, scope=Scope(paths=["src"]),
                   created_at=datetime.now(timezone.utc) + timedelta(seconds=1),
                   updated_at=datetime.now(timezone.utc) + timedelta(seconds=1))
    found = candidates.heuristic_checker([new], [other], set())
    assert bool(found) is expected, [f.message for f in found]


def test_search_over_2000_decisions_is_fast():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    pool = []
    for index in range(2000):
        pool.append(Decision(
            title=f"Use library{index} for feature{index % 97} handling", summary="S", status="accepted",
            decided_by="human:a", decided_at=start, created_at=start, updated_at=start,
            scope=Scope(paths=[f"src/area{index % 40}/mod{index}"])))
    new = [Decision(title=f"Use other{n} for feature{n} handling", summary="Instead of library5.",
                    scope=Scope(paths=["src"])) for n in range(3)]
    after = SimpleNamespace(decisions={d.id: d for d in [*pool, *new]}, edges={})
    before = SimpleNamespace(decisions={d.id: d for d in pool}, edges={})
    started = time.perf_counter()
    found = candidates.review_findings(DecisionPolicy(), before, after)
    elapsed = time.perf_counter() - started
    assert elapsed < 2.0, f"candidate search took {elapsed:.2f}s"
    assert found                                   # replacement of library5 and same-slot hits were found
