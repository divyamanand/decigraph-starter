"""Regression: everything the CLI legitimately does on a feature branch gives zero findings (no false positives)."""
import re

import pytest
from decigraph import review
from decigraph.cli import main
from conftest import git

AGENT = {"CLAUDECODE": "1"}
BEN = {"DECIGRAPH_ACTOR": "human:ben@example.com", "DECIGRAPH_ACTOR_NAME": "Ben Okoro"}
BOT_A = {"DECIGRAPH_AGENT": "bot-a"}


@pytest.fixture
def cli(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)

    def run(*args, env=None, expect=0):
        for key, value in (env or {}).items():
            monkeypatch.setenv(key, value)
        code = main(list(args))
        for key in env or {}:
            monkeypatch.delenv(key)
        captured = capsys.readouterr()
        assert code == expect, captured.err or captured.out
        return captured.out
    run.repo = git_repo
    return run


def new_id(out):
    return re.search(r"dec_[0-9a-f]{8}", out).group(0)


def commit(repo, message, author=None):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message, author=author)


BEN_GIT = ("Ben Okoro", "ben@example.com")     # events by Ben must be committed by Ben (A7)


def build_feature_branch(cli):
    """Run every legitimate workflow on a feature branch; returns the repository."""
    repo = cli.repo
    cli("init", "--allow-agent-accept")
    (repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    base = new_id(cli("propose", "--title", "Base store", "--summary", "S", "--path", "src/db"))
    cli("accept", base)
    commit(repo, "main")
    git(repo, "checkout", "-q", "-b", "feature")

    one = new_id(cli("propose", "--title", "Use REST", "--summary", "S", "--path", "src/api"))
    two = new_id(cli("propose", "--title", "Use queues", "--summary", "S", "--path", "src/jobs"))
    cli("amend", one, "--summary", "Public APIs use REST")
    commit(repo, "asha")
    cli("approve", one, env=BEN)
    commit(repo, "ben approves", author=BEN_GIT)
    cli("accept", two)
    cli("amend", base, "--add-path", "src/store")
    cli("comment", one, "-m", "a note")
    cli("link", one, "depends_on", base)
    cli("link", two, "related_to", one)
    cli("unlink", two, "related_to", one)
    cli("implement", one, "--commit", "abc1234", "--pr", "#7", "--status", "implemented")
    third = new_id(cli("propose", "--title", "Use gRPC", "--summary", "S", "--path", "src/api"))
    cli("accept", third)
    cli("supersede", one, "--with", third)
    cli("supersede", two, "--title", "Use streams", "--summary", "S")

    bot = new_id(cli("propose", "--title", "Cache pages", "--summary", "S", env=BOT_A))
    cli("accept", bot, env=BOT_A)
    bot2 = new_id(cli("propose", "--title", "Retry on 503", "--summary", "S", env=AGENT))
    cli("amend", bot2, "--summary", "Retry with backoff", env=AGENT)
    cli("comment", bot2, "-m", "agent note", env=AGENT)
    commit(repo, "asha again")
    cli("confirm", bot, env=BEN)
    commit(repo, "ben confirms", author=BEN_GIT)
    return repo


def test_review_gives_zero_findings_for_every_legitimate_workflow(cli):
    repo = build_feature_branch(cli)
    for head in ("HEAD", None):
        report = review.review(repo, "main", head)
        problems = [(f.code, f.level, f.message) for f in report.findings if f.level != "info"]
        assert problems == []
        assert not report.failed("warnings")
