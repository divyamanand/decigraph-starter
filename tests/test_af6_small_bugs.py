"""AF6: small bugs found by the round 10 reviewers (reject --dry-run, implement HEAD, commit display names,
stale base policy warning, merge-driver hint frequency, first-commit wording)."""
import json
import os
import subprocess

import pytest
from conftest import git

from decigraph import DecisionService
from decigraph.review import review
from decigraph.cli import main
from decigraph.identity import git_identity

ASHA = "human:asha@example.com"


@pytest.fixture
def repo(git_repo, monkeypatch):
    monkeypatch.chdir(git_repo)
    monkeypatch.setenv("DECIGRAPH_ACTOR", ASHA)
    assert main(["init"]) in (0, None)
    return git_repo


def cli(capsys, *args):
    capsys.readouterr()
    code = main(list(args))
    out = capsys.readouterr()
    return (code or 0), out.out, out.err


def new_decision(capsys, title="Use Redis for the cache"):
    code, out, err = cli(capsys, "propose", "--title", title, "--summary", f"{title}.", "--path", "src/cache", "--json")
    assert code == 0, err
    data = json.loads(out)
    return data["decisions"][0]["id"] if "decisions" in data else data["id"]


# --------------------------------------------------------------- reject --query --dry-run needs no reason

def test_reject_query_dry_run_does_not_ask_for_a_reason(repo, capsys):
    for title in ("Use Redis for the cache", "Use Redis for sessions"):
        new_decision(capsys, title)
    code, out, err = cli(capsys, "reject", "--query", "Redis", "--dry-run")
    assert code == 0, err
    assert "Would reject 2" in out and "nothing was written" in out
    assert "--reason" not in err


def test_reject_without_dry_run_still_needs_a_reason(repo, capsys):
    new_decision(capsys)
    code, out, err = cli(capsys, "reject", "--query", "Redis")
    assert code != 0 and "--reason" in err


# --------------------------------------------------------------- implement --commit HEAD

def test_implement_commit_head_stores_the_sha(repo, capsys):
    ident = new_decision(capsys)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "record")
    sha = git(repo, "rev-parse", "HEAD").strip()
    code, out, err = cli(capsys, "implement", ident, "--commit", "HEAD")
    assert code == 0, err
    assert DecisionService(repo).get(ident).implementation.commits == [sha]


def test_implement_refuses_a_ref_that_is_not_a_commit(repo, capsys):
    ident = new_decision(capsys)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "record")
    code, out, err = cli(capsys, "implement", ident, "--commit", "no-such-branch")
    assert code != 0 and "no-such-branch" in err
    assert DecisionService(repo).get(ident).implementation.commits == []


def test_implement_keeps_a_hex_id_as_given(repo, capsys):
    ident = new_decision(capsys)
    code, out, err = cli(capsys, "implement", ident, "--commit", "abc1234")
    assert code == 0, err
    assert DecisionService(repo).get(ident).implementation.commits == ["abc1234"]


# --------------------------------------------------------------- decigraph commit display names

def _commit_as(repo, name, email, message):
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", message, "--author", f"{name} <{email}>"],
                   check=True, env={**os.environ, "GIT_COMMITTER_NAME": "Asha Rao", "GIT_COMMITTER_EMAIL": "asha@example.com"})


def test_commit_name_comes_from_history_not_from_local_user_name(repo, capsys, monkeypatch):
    chen = "chen@example.com"
    (repo / "x.txt").write_text("x")
    git(repo, "add", "-A")
    _commit_as(repo, "chen", chen, "chen earlier")
    # a later wrong commit (the bug's own output) must not outvote the original name
    (repo / "y.txt").write_text("y")
    git(repo, "add", "-A")
    _commit_as(repo, "Asha Rao", chen, "wrong name")
    monkeypatch.setenv("DECIGRAPH_ACTOR", f"human:{chen}")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", chen)
    new_decision(capsys, "Use LMDB for the store")
    code, out, err = cli(capsys, "commit", "--final-message", "rest", "--json")
    assert code == 0, err
    authors = [entry["author"] for entry in json.loads(out)["commits"]]
    assert f"chen <{chen}>" in authors, authors


def test_git_identity_does_not_pair_an_env_email_with_the_local_user_name(repo, monkeypatch):
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "chen@example.com")
    monkeypatch.delenv("GIT_AUTHOR_NAME", raising=False)
    email, name = git_identity(repo)
    assert email == "chen@example.com" and name != "Asha Rao"


# --------------------------------------------------------------- stale base: the base tip's policy differs

def test_local_review_of_a_stale_branch_warns_when_the_base_policy_moved_on(repo):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "init decisions")
    git(repo, "checkout", "-q", "-b", "fork")
    (repo / "note.txt").write_text("fork work")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "fork work")
    git(repo, "checkout", "-q", "main")
    config = repo / ".decisions" / "config.yaml"
    config.write_text(config.read_text() + "\nrequired_approvals: 2\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "tighten")
    report = review(repo, "main", "fork", local=True)
    finding = [f for f in report.findings if f.code == "base_policy_moved_on"]
    assert finding and finding[0].level == "warning"
    assert "Merge main" in finding[0].message and "main" in finding[0].message


def test_no_stale_warning_when_the_base_policy_did_not_change(repo):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "init decisions")
    git(repo, "checkout", "-q", "-b", "fork")
    git(repo, "checkout", "-q", "main")
    (repo / "other.txt").write_text("other")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "unrelated")
    report = review(repo, "main", "fork", local=True)
    assert not [f for f in report.findings if f.code == "base_policy_moved_on"]


# --------------------------------------------------------------- merge driver hint: once per clone per day

def test_merge_driver_hint_is_printed_once_per_day(repo, capsys):
    subprocess.run(["git", "-C", str(repo), "config", "--unset", "merge.decigraph.driver"], check=False)
    first = cli(capsys, "propose", "--title", "One", "--summary", "One.")[2]
    second = cli(capsys, "propose", "--title", "Two", "--summary", "Two.")[2]
    assert "merge driver is not set up" in first
    assert "merge driver is not set up" not in second


# --------------------------------------------------------------- first commit wording

def test_commit_with_nothing_to_commit_says_what_was_checked(repo, capsys):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "init")
    code, out, err = cli(capsys, "commit")
    assert code == 0
    assert "Nothing to commit" in out and "already committed" in out


def test_commit_in_a_new_repository_names_the_first_commit_of_the_policy_files(repo, capsys):
    code, out, err = cli(capsys, "commit")
    assert code == 0
    assert "first commit of the policy files" in out and "Start recording decisions" in out
