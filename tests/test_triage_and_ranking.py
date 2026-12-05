"""X8: required_triage, superseded re-proposal warning, ranked and capped propose output."""
import json

import pytest

from decigraph import Decision, DecisionService, Scope, candidates, overlap, review
from decigraph.cli import main
from decigraph.service import Actor
from decigraph.service.policy import DecisionPolicy
from conftest import git

ASHA = Actor.human("asha@example.com", name="Asha Rao")


def commit(repo, message="change"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message)


class Project:
    def __init__(self, repo):
        self.repo = repo
        self.service = DecisionService(repo)
        (repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")

    def add(self, title, *, paths=("src",), accept=True, summary="S"):
        decision = self.service.propose(Decision(title=title, summary=summary, scope=Scope(paths=list(paths))),
                                        actor=ASHA).decisions[0]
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


def test_paraphrased_contradiction_is_now_a_candidate(project):
    project.add("All request handlers are asynchronous", summary="Handlers use async/await end to end.")
    project.branch()
    project.add("Keep request handlers synchronous", summary="We do not use async in the request path.")
    found = [f for f in project.review().findings if f.code == "candidate_conflict"]
    assert len(found) == 1 and "synchronous" in found[0].message


def test_required_triage_turns_unresolved_candidates_into_errors(project):
    (project.repo / ".decisions" / "config.yaml").write_text("required_triage: true\n", encoding="utf-8")
    project.service = DecisionService(project.repo)
    first = project.add("Use PostgreSQL for orders", paths=["src/orders"])
    project.branch()
    second = project.add("Use MongoDB for orders", paths=["src/orders"])
    report = project.review()
    found = [f for f in report.findings if f.code == "triage_required"]
    assert len(found) == 1 and found[0].level == "error" and "decigraph link" in found[0].message
    assert report.failed("errors")


def test_required_triage_is_satisfied_by_any_link(project):
    (project.repo / ".decisions" / "config.yaml").write_text("required_triage: true\n", encoding="utf-8")
    project.service = DecisionService(project.repo)
    first = project.add("Use PostgreSQL for orders", paths=["src/orders"])
    project.branch()
    second = project.add("Use MongoDB for orders", paths=["src/orders"])
    project.service.link(second.id, "related_to", first.id, actor=Actor.human("cara@example.com"), note="independent: different bounded context")
    report = project.review()
    assert not [f for f in report.findings if f.code in ("triage_required", "candidate_conflict")]


def test_without_required_triage_candidates_stay_warnings(project):
    project.add("Use PostgreSQL for orders", paths=["src/orders"])
    project.branch()
    project.add("Use MongoDB for orders", paths=["src/orders"])
    report = project.review()
    assert [(f.code, f.level) for f in report.findings if f.code.startswith(("triage", "candidate"))] == [
        ("candidate_conflict", "warning")]


def test_disabling_required_triage_is_a_weakening():
    assert "required_triage turned off" in DecisionPolicy(required_triage=True).weakened_by(DecisionPolicy())


def test_re_proposing_a_superseded_decision_is_flagged_in_review(project):
    old = project.add("Use Memcached for session cache", paths=["src/web"])
    new = project.add("Use Redis for session cache", paths=["src/web"])
    project.service.supersede(old.id, new.id, actor=ASHA)
    project.branch()
    project.add("Use Memcached for session caching", paths=["src/web"], accept=False)
    found = [f for f in project.review().findings if f.code == "revives_retired_decision"]
    assert len(found) == 1 and found[0].level == "warning" and "superseded" in found[0].message


def test_propose_warns_about_superseded_match(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    service = DecisionService(git_repo)
    old = service.propose(Decision(title="Use Memcached for session cache", summary="S"), actor=ASHA).decisions[0]
    service.accept(old.id, actor=ASHA)
    new = service.propose(Decision(title="Use Redis for session cache", summary="S"), actor=ASHA).decisions[0]
    service.accept(new.id, actor=ASHA)
    service.supersede(old.id, new.id, actor=ASHA)
    assert main(["propose", "--title", "Use Memcached for session cache", "--summary", "S", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert [item["short_id"] for item in data["superseded_matches"]] == [old.short_id]
    assert main(["propose", "--title", "Use Memcached for session cache!", "--summary", "S"]) == 0
    assert "superseded" in capsys.readouterr().out


def test_propose_same_scope_list_is_ranked_and_capped(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    service = DecisionService(git_repo)
    for i in range(30):
        service.propose(Decision(title=f"Convention number {i} for widgets", summary="S",
                                 scope=Scope(paths=["src"])), actor=ASHA)
    relevant = service.propose(Decision(title="All request handlers are asynchronous", summary="Handlers use async/await.",
                                        scope=Scope(paths=["src"])), actor=ASHA).decisions[0]
    service.accept(relevant.id, actor=ASHA)
    assert main(["propose", "--title", "Keep request handlers synchronous", "--summary",
                 "We do not use async in handlers.", "--path", "src", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert len(data["overlaps"]) == overlap.MAX_OVERLAPS
    assert data["overlaps_total"] == 31 and data["overlaps"][0]["short_id"] == relevant.short_id
    assert "contradict" in data["overlaps"][0]["why"] or "opposite" in data["overlaps"][0]["why"]
    assert main(["propose", "--title", "Another thing", "--summary", "S", "--path", "src"]) == 0
    assert "more" in capsys.readouterr().out


def test_find_overlaps_without_a_new_decision_keeps_old_order_and_no_cap():
    decisions = [Decision(title=f"Decision {i}", summary="S", scope=Scope(paths=["src"])) for i in range(20)]
    report = overlap.find_overlaps(decisions, ["src"], "New")
    assert len(report.overlaps) == 20 and report.total_overlaps == 20
