"""X20: gaps the wave-5 builders reported. Each test fails before its fix."""
import json

import pytest

from decigraph import Decision, DecisionService, Scope, review
from decigraph.cli import main
from decigraph.service import Actor
from conftest import git

ASHA = Actor.human("asha@example.com", name="Asha Rao")


def commit(repo, message="change"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message)


def codes(report, code):
    return [f for f in report.findings if f.code == code]


@pytest.fixture
def project(git_repo):
    service = DecisionService(git_repo)
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    accepted = service.propose(Decision(title="Use PostgreSQL", summary="S", scope=Scope(paths=["src/db"])),
                               actor=ASHA).decisions[0]
    service.accept(accepted.id, actor=ASHA)
    commit(git_repo, "Start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    return git_repo, service, accepted


# --- 1. deleting the only/first journal event of a decision -------------------------------------------------

def test_deleted_only_event_of_a_proposed_decision_fails_verify_and_validate(git_repo, capsys, monkeypatch):
    service = DecisionService(git_repo)
    service.propose(Decision(title="Adopt GraphQL", summary="S"), actor=ASHA)
    events = sorted((git_repo / ".decisions" / "journal").glob("*.json"))
    assert len(events) == 1
    events[0].unlink()
    monkeypatch.chdir(git_repo)
    assert main(["verify", "--json"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert [i["code"] for i in out["issues"]] == ["unjournaled_record"] and out["issues"][0]["level"] == "error"
    assert main(["validate", "--json"]) == 1


def test_deleted_first_event_of_an_accepted_decision_fails_verify(project, monkeypatch):
    repo, service, accepted = project
    sorted((repo / ".decisions" / "journal").glob("*.json"))[0].unlink()
    monkeypatch.chdir(repo)
    assert main(["verify", "--json"]) == 1


def test_review_flags_deleted_event_and_whole_tree_verify_agrees(project):
    repo, service, accepted = project
    sorted((repo / ".decisions" / "journal").glob("*.json"))[0].unlink()
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    assert codes(report, "journal_deleted") and report.failed("errors")


# --- 2. rewriting accepted text while superseding it ---------------------------------------------------------

def test_superseding_without_touching_text_is_clean(project):
    repo, service, accepted = project
    service.supersede(accepted.id, Decision(title="Use Maria", summary="S2", scope=Scope(paths=["src/db"])),
                      actor=ASHA)
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    assert not codes(report, "accepted_content_changed")


def test_rewriting_text_while_superseding_is_an_error(project):
    repo, service, accepted = project
    service.supersede(accepted.id, Decision(title="Use Maria", summary="S2", scope=Scope(paths=["src/db"])),
                      actor=ASHA)
    path = service.decisions.path_for(accepted.id)
    path.write_text(path.read_text(encoding="utf-8").replace("title: Use PostgreSQL", "title: Use Whatever"),
                    encoding="utf-8")
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    found = codes(report, "accepted_content_changed")
    assert [f.level for f in found] == ["error"] and "title" in found[0].message
    assert report.failed("errors")
