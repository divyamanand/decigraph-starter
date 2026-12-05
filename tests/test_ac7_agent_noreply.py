"""AC7 (H63): agent commits authored as noreply@anthropic.com (and similar) get an onboarding hint, in the review
error and in `decigraph doctor`."""
import json

from test_authorship_events import found, mismatches
from test_authorship_identity import commit, make_project

from decigraph import review
from decigraph.cli import main
from decigraph.service import Actor

ASHA = Actor.human("asha@example.com", name="Asha Rao")
CLAUDE = ("Claude", "noreply@anthropic.com")


def test_error_for_an_agent_commit_names_the_onboarding_steps(git_repo):
    service, pg = make_project(git_repo)
    service.comment(pg.id, actor=ASHA, text="written by an agent that committed as Claude")
    commit(git_repo, "agent", author=CLAUDE)
    report = review.review(git_repo, "main", "HEAD")
    assert found(report) == [("actor_commit_mismatch", "error")]
    message = mismatches(report)[0].message
    assert "noreply@anthropic.com" in message and "looks like an agent" in message
    assert "author_aliases" in message and "noreply@anthropic.com: asha@example.com" in message
    assert "trusted_committers" in message and "separate" in message


def test_an_ordinary_mismatch_gets_no_agent_hint(git_repo):
    service, pg = make_project(git_repo)
    service.comment(pg.id, actor=ASHA, text="forged")
    commit(git_repo, "x", author=("Mallory", "mallory@evil.test"))
    assert "looks like an agent" not in mismatches(review.review(git_repo, "main", "HEAD"))[0].message


def doctor(monkeypatch, capsys, repo):
    monkeypatch.chdir(repo)
    capsys.readouterr()
    assert main(["doctor", "--json"]) == 0
    return json.loads(capsys.readouterr().out)["warnings"]


def test_doctor_warns_about_unmapped_agent_authors_in_history(git_repo, monkeypatch, capsys):
    service, pg = make_project(git_repo)
    service.comment(pg.id, actor=ASHA, text="agent")
    commit(git_repo, "agent", author=CLAUDE)
    warnings = doctor(monkeypatch, capsys, git_repo)
    assert any("noreply@anthropic.com" in w and "author_aliases" in w for w in warnings), warnings


def test_doctor_is_quiet_once_the_agent_address_is_mapped(git_repo, monkeypatch, capsys):
    service, pg = make_project(git_repo, "author_aliases:\n  noreply@anthropic.com: asha@example.com\n")
    service.comment(pg.id, actor=ASHA, text="agent")
    commit(git_repo, "agent", author=CLAUDE)
    assert not [w for w in doctor(monkeypatch, capsys, git_repo) if "noreply@anthropic.com" in w]
