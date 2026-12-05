"""Wave 15 AF5: the env-actor tripwire (DECIGRAPH_ACTOR from an agent shell) and triage/policy friction."""
import json

import pytest
from conftest import git

from decigraph import Decision, DecisionService, Scope, review
from decigraph.cli import main
from decigraph.service import Actor
from test_authorship_identity import commit, make_project

ASHA = "human:asha@example.com"
BEN = Actor.human("ben@example.com", name="Ben Okoro")
ASHA_ACTOR = Actor.human("asha@example.com", name="Asha Rao")


def cli(monkeypatch, capsys, who, *args, agent=False):
    monkeypatch.setenv("DECIGRAPH_ACTOR", who)
    if agent:
        monkeypatch.setenv("CLAUDECODE", "1")
    else:
        monkeypatch.delenv("CLAUDECODE", raising=False)
        monkeypatch.delenv("CURSOR_AGENT", raising=False)
        monkeypatch.delenv("DECIGRAPH_AGENT", raising=False)
    capsys.readouterr()
    code = main(list(args))
    out = capsys.readouterr()
    return (code or 0), out.out, out.err


def events(repo, action=None):
    found = [json.loads(p.read_text()) for p in sorted((repo / ".decisions" / "journal").glob("*.json"))]
    return [e for e in found if action is None or e["action"] == action]


@pytest.fixture
def repo(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    assert cli(monkeypatch, capsys, ASHA, "init")[0] == 0
    return git_repo


# ------------------------------------------------------------------ H83: the env-actor marker

def test_decigraph_actor_in_an_agent_shell_marks_the_event(repo, monkeypatch, capsys):
    code, out, err = cli(monkeypatch, capsys, ASHA, "propose", "--title", "Use Redis", "--summary", "S.",
                         "--path", "src/cache", agent=True)
    assert code == 0, err
    note = events(repo, "propose")[-1]["note"]
    assert "[env-actor]" in note


def test_decigraph_actor_in_a_normal_shell_is_not_marked(repo, monkeypatch, capsys):
    assert cli(monkeypatch, capsys, ASHA, "propose", "--title", "Use Redis", "--summary", "S.",
               "--path", "src/cache")[0] == 0
    assert all("[env-actor]" not in e["note"] for e in events(repo))


def test_an_agent_actor_is_not_marked(repo, monkeypatch, capsys):
    assert cli(monkeypatch, capsys, "agent:bot", "propose", "--title", "Use Redis", "--summary", "S.",
               "--path", "src/cache", agent=True)[0] == 0
    assert all("[env-actor]" not in e["note"] for e in events(repo))


def test_review_reports_actor_env_override_as_a_warning(git_repo, monkeypatch):
    service, pg = make_project(git_repo)
    monkeypatch.setenv("DECIGRAPH_ACTOR", ASHA)
    monkeypatch.setenv("CLAUDECODE", "1")
    service.comment(pg.id, actor=ASHA_ACTOR, text="looks fine")
    commit(git_repo, "comment", author=("Asha Rao", "asha@example.com"))
    report = review.review(git_repo, "main", "HEAD")
    found = [f for f in report.findings if f.code == "actor_env_override"]
    assert len(found) == 1 and found[0].level == "warning"
    assert "asha@example.com" in found[0].message and "DECIGRAPH_ACTOR" in found[0].message
    assert report.failed("warnings") and not report.failed("errors")


def test_review_without_the_marker_has_no_env_override(git_repo, monkeypatch):
    service, pg = make_project(git_repo)
    monkeypatch.delenv("CLAUDECODE", raising=False)
    service.comment(pg.id, actor=ASHA_ACTOR, text="looks fine")
    commit(git_repo, "comment", author=("Asha Rao", "asha@example.com"))
    assert [f for f in review.review(git_repo, "main", "HEAD").findings if f.code == "actor_env_override"] == []


def test_decigraph_commit_refuses_to_author_an_env_actor_event_as_the_named_person(repo, monkeypatch, capsys):
    assert cli(monkeypatch, capsys, ASHA, "propose", "--title", "Use Redis", "--summary", "S.",
               "--path", "src/cache", agent=True)[0] == 0
    code, out, err = cli(monkeypatch, capsys, ASHA, "commit")
    assert code != 0
    assert "--allow-env-actor" in (out + err) and "asha@example.com" in (out + err)
    assert git(repo, "status", "--porcelain").strip()          # nothing was committed


def test_decigraph_commit_allows_it_with_the_flag(repo, monkeypatch, capsys):
    assert cli(monkeypatch, capsys, ASHA, "propose", "--title", "Use Redis", "--summary", "S.",
               "--path", "src/cache", agent=True)[0] == 0
    code, out, err = cli(monkeypatch, capsys, ASHA, "commit", "--allow-env-actor")
    assert code == 0, err
