"""The journal is append-only: review flags any existing event file that a change modifies or deletes."""
import json
import pytest
from decigraph import Decision, DecisionService, Scope, review
from decigraph.cli import main
from decigraph.service import Actor
from conftest import git

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")


BEN_GIT = ("Ben Okoro", "ben@example.com")     # events by Ben must be committed by Ben (A7)


def commit(repo, message="change", author=None):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message, author=author)


def codes(report, level=None):
    return [f.code for f in report.findings if level is None or f.level == level]


@pytest.fixture
def project(git_repo):
    service = DecisionService(git_repo)
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    d = service.propose(Decision(title="Use PostgreSQL", summary="S", scope=Scope(paths=["src/db"])), actor=ASHA).decisions[0]
    service.accept(d.id, actor=ASHA)
    commit(git_repo, "Start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    return git_repo, service


def journal_files(repo):
    return sorted((repo / ".decisions" / "journal").glob("*.json"))


def test_adding_an_event_normally_passes(project):
    repo, service = project
    service.propose(Decision(title="Use Redis", summary="S"), actor=BEN)
    commit(repo, author=BEN_GIT)
    report = review.review(repo, "main", "HEAD")
    assert "journal_modified" not in codes(report) and "journal_deleted" not in codes(report)
    assert not report.failed("conflicts") and not report.failed("errors")


def test_deleting_an_event_is_an_error_naming_the_file(project):
    repo, _ = project
    victim = journal_files(repo)[0]
    victim.unlink()
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    finding = next(f for f in report.findings if f.code == "journal_deleted")
    assert finding.level == "error" and finding.new and victim.name in finding.message and victim.name in finding.path
    assert report.failed("conflicts") and report.failed("errors")


def test_rewriting_an_actor_in_place_is_an_error(project):
    repo, _ = project
    victim = journal_files(repo)[-1]
    data = json.loads(victim.read_text(encoding="utf-8"))
    data["actor"] = {"kind": "human", "id": "ben@example.com", "name": "Ben Okoro"}
    victim.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    finding = next(f for f in report.findings if f.code == "journal_modified")
    assert finding.level == "error" and victim.name in finding.message
    assert report.failed("conflicts")


def test_backdating_a_timestamp_is_an_error(project):
    repo, _ = project
    victim = journal_files(repo)[0]
    data = json.loads(victim.read_text(encoding="utf-8"))
    data["timestamp"] = "2020-01-01T00:00:00Z"
    victim.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    assert codes(report, "error").count("journal_modified") == 1
    assert report.failed("conflicts") and report.failed("errors")


def test_uncommitted_tampering_is_caught_in_the_working_tree(project):
    repo, _ = project
    victim = journal_files(repo)[0]
    victim.write_text(victim.read_text(encoding="utf-8").replace("Asha", "Mallory"), encoding="utf-8")
    other = journal_files(repo)[1]
    other.unlink()
    report = review.review(repo, "main")
    assert {"journal_modified", "journal_deleted"} <= set(codes(report, "error"))


def test_deleting_an_event_and_adding_a_forged_one_is_still_caught(project):
    repo, service = project
    # Stage the independent event before deleting history, simulating a forger.
    # The normal service cannot append after the deletion.
    service.propose(Decision(title="Use Redis", summary="S"), actor=BEN)
    victim = journal_files(repo)[0]
    victim.unlink()
    commit(repo)
    assert "journal_deleted" in codes(review.review(repo, "main", "HEAD"), "error")


def test_an_event_already_broken_on_the_base_is_not_blamed_on_this_change(project):
    repo, _ = project
    git(repo, "checkout", "-q", "main")
    bad = repo / ".decisions" / "journal" / f"20200101T000000000000Z_{'0' * 32}.json"
    bad.write_text("{not json", encoding="utf-8")
    commit(repo, "broken event on main")
    git(repo, "checkout", "-q", "-b", "later")
    (repo / "README.md").write_text("x\n", encoding="utf-8")
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    assert [(f.code, f.new) for f in report.findings] == [("unreadable_record", False)]
    assert not report.failed("warnings")


def test_default_cli_check_fails_on_a_deleted_event(project, monkeypatch, capsys):
    repo, _ = project
    monkeypatch.chdir(repo)
    journal_files(repo)[0].unlink()
    commit(repo)
    assert main(["review", "--base", "main", "--head", "HEAD", "--format", "json"]) == 1
    assert "journal_deleted" in capsys.readouterr().out


# ---- legitimate workflows produce nothing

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
    run.json = lambda *args, **kwargs: json.loads(run(*args, "--json", **kwargs))
    return run


def short(cli, title, *extra, env=None):
    return cli.json("propose", "--title", title, "--summary", "S", *extra, env=env)["decisions"][0]["short_id"]


def test_full_legitimate_cli_workflow_on_a_feature_branch_has_zero_findings(cli):
    repo = cli.repo
    cli("init", "--allow-agent-accept")
    base = short(cli, "Use PostgreSQL", "--path", "src/db")
    cli("accept", base)
    other = short(cli, "Use Kafka", "--path", "src/events")
    cli("accept", other)
    commit(repo, "Start")
    git(repo, "checkout", "-q", "-b", "feature")

    ben = {"DECIGRAPH_ACTOR": "human:ben@example.com", "DECIGRAPH_ACTOR_NAME": "Ben Okoro"}
    agent = {"CLAUDECODE": "1"}
    draft = short(cli, "Cache with Redis", "--path", "src/cache")
    cli("comment", draft, "-m", "Sizing is covered in the doc")
    commit(repo, "Draft")
    cli("amend", draft, "--summary", "Redis for hot reads", env=ben)
    cli("accept", draft, env=ben)
    commit(repo, "Ben amends and accepts", author=("Ben Okoro", "ben@example.com"))
    cli("amend", draft, "--path", "src/cache2")                         # scope edit on an accepted decision
    replacement = short(cli, "Cache with Valkey", "--path", "src/cache2")
    cli("accept", replacement)
    cli("supersede", draft, "--with", replacement)
    cli("link", replacement, "depends_on", base)
    cli("link", replacement, "related_to", other)
    cli("unlink", replacement, "related_to", other)
    proposed = short(cli, "Queue with SQS", "--path", "src/queue", env=agent)
    cli("accept", proposed, env=agent)
    cli("confirm", proposed)
    cli("implement", base, "--commit", "abc1234", "--status", "in_progress")
    commit(repo, "Record decisions")

    report = review.review(repo, "main", "HEAD")
    assert [(f.code, f.level) for f in report.findings] == [], report.findings
    assert report.changes and not report.failed("warnings")


def test_working_tree_review_of_the_same_workflow_has_zero_findings(cli):
    repo = cli.repo
    cli("init")
    base = short(cli, "Use PostgreSQL", "--path", "src/db")
    cli("accept", base)
    commit(repo, "Start")
    git(repo, "checkout", "-q", "-b", "feature")
    nxt = short(cli, "Use Kafka", "--path", "src/events")
    cli("accept", nxt)
    assert review.review(repo, "main").findings == []
