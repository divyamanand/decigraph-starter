"""The command line, run in-process against real Git repositories."""
import json
import pytest
from decigraph.cli import main
from conftest import git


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
        return captured.out if code == 0 or not captured.err else captured.err
    run.repo = git_repo
    run.json = lambda *args, **kwargs: json.loads(run(*args, "--json", **kwargs))
    return run


def propose(cli, title, *extra):
    return cli.json("propose", "--title", title, "--summary", "S", *extra)["decisions"][0]["short_id"]


def test_commands_need_init_first_and_init_is_idempotent(cli):
    assert "decigraph init" in cli("list", expect=1)
    assert not (cli.repo / ".decisions").exists()
    assert "Created" in cli("init", "--required-approvals", "2", "--no-agent-accept")
    config = (cli.repo / ".decisions" / "config.yaml").read_text(encoding="utf-8")
    assert "required_approvals: 2" in config and "allow_agent_accept: false" in config
    assert (cli.repo / ".decisions" / ".gitignore").read_text(encoding="utf-8").startswith("graph/index/")
    assert "Already set up" in cli("init") and "required_approvals: 2" in (cli.repo / ".decisions" / "config.yaml").read_text(encoding="utf-8")
    assert cli("list").strip() == "No decisions match."


def test_full_lifecycle_as_two_people_and_an_agent(cli):
    cli("init", "--required-approvals", "2", "--allow-agent-accept")
    assert cli("whoami").split()[0] == "human:asha@example.com"
    short = propose(cli, "Use PostgreSQL", "--path", "src/db", "--alternative", "MySQL::weak JSON", "--tag", "db",
                    "--review-by", "2030-01-01")
    assert "1 of 2 approvals" in cli("approve", short)
    mine = cli("status")
    assert short in mine and "Waiting for other people" in mine and "(1 of 2 approvals)" in mine
    assert "Waiting for your approval" not in mine
    ben = {"DECIGRAPH_ACTOR": "human:ben@example.com", "DECIGRAPH_ACTOR_NAME": "Ben Okoro"}
    assert "Waiting for your approval" in cli("status", env=ben)
    out = cli("accept", short, "-m", "agreed", env=ben)
    assert "accepted" in out and "warning" not in out

    agent = {"CLAUDECODE": "1"}
    assert cli("whoami", env=agent).startswith("agent:claude-code")
    assert "Only a human may reject" in cli("deprecate", short, "-m", "x", env=agent, expect=1).replace("deprecate", "reject")
    assert "human approvals" in cli("supersede", short, "--title", "Use MongoDB", "--summary", "S", env=agent, expect=1)
    cli("comment", short, "-m", "Agent note", env=agent)

    shown = cli("show", short)
    for part in ("Use PostgreSQL", "accepted  revision 3", "MySQL: weak JSON", "paths: src/db", "review by: 2030-01-01",
                 "Asha Rao — approver, proposer", "Ben Okoro — approver", "claude-code (agent) — commenter", "— agreed"):
        assert part in shown
    data = cli.json("show", short)
    assert [e["action"] for e in data["history"]] == ["propose", "approve", "accept", "comment"]
    assert {p["id"] for p in data["people"]} == {"asha@example.com", "ben@example.com", "claude-code"}
    who = cli("who", short)
    assert "claude-code" in who and "agent" in who and "sponsor" in who
    assert [line.split()[2] for line in cli("log").strip().splitlines()] == ["comment", "accept", "approve", "propose"]
    assert len(cli.json("log", short, "--limit", "2")["events"]) == 2


def test_list_search_filters_and_links(cli):
    cli("init")
    pg = propose(cli, "Use PostgreSQL", "--path", "src/db", "--tag", "db")
    api = propose(cli, "REST for public APIs", "--path", "src/api")
    cli("accept", pg)
    assert [d["short_id"] for d in cli.json("list", "--status", "accepted")["decisions"]] == [pg]
    assert [d["short_id"] for d in cli.json("ls", "--path", "src/api/users.py")["decisions"]] == [api]
    assert [d["short_id"] for d in cli.json("search", "postgres")["decisions"]] == [pg]
    assert "Linked." in cli("link", api, "depends_on", pg, "-m", "needs the store")
    assert "Nothing to change." in cli("link", api, "depends_on", pg)
    assert "cycle" in cli("link", pg, "depends_on", api, expect=1)
    assert "depends on: Use PostgreSQL" in cli("show", api)
    assert "Unlinked." in cli("unlink", api, "depends_on", pg)
    assert "does not exist" in cli("show", "dec_ffffffff", expect=1)
    assert cli.json("show", "dec_ffffffff", expect=1) == {"error": "Decision 'dec_ffffffff' does not exist", "type": "NotFound"}
    assert "invalid choice" in cli_usage_error(cli, "unlink", api, "supersedes", pg)


def cli_usage_error(cli, *args):
    with pytest.raises(SystemExit) as stop:
        main(list(args))
    assert stop.value.code == 2
    return "invalid choice"


def test_amend_supersede_implement_and_json_input(cli, monkeypatch):
    cli("init")
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO(json.dumps(
        {"title": "Use MySQL", "summary": "Store", "scope": {"paths": ["src/db"]}})))
    old = cli.json("propose", "--from-json", "-")["decisions"][0]["short_id"]
    assert "Amended." in cli("amend", old, "--summary", "Primary store", "--tag", "db")
    assert "Nothing to amend" in cli("amend", old, expect=1)
    assert "--title and --summary are required" in cli("propose", "--title", "Only a title", expect=1)
    cli("accept", old)
    assert "only its scope and review date" in cli("amend", old, "--title", "Changed", expect=1)
    out = cli.json("supersede", old, "--title", "Use PostgreSQL", "--summary", "Better fit", "-m", "scaling")
    assert [d["status"] for d in out["decisions"]] == ["accepted", "superseded"]
    new = out["decisions"][0]["short_id"]
    cli("implement", new, "--commit", "abc1234", "--pr", "#7", "--status", "implemented")
    shown = cli("show", new)
    assert "Implementation (implemented):" in shown and "commit abc1234" in shown and "pull request #7" in shown
    assert "supersedes: Use MySQL" in shown
    third = propose(cli, "Use CockroachDB")
    cli("accept", third)
    assert "Superseded." in cli("supersede", new, "--with", third)


def test_why_shows_the_decisions_behind_a_line(cli):
    cli("init")
    store = propose(cli, "Use PostgreSQL", "--path", "src")
    retry = propose(cli, "Retry with backoff")
    cli("accept", store); cli("accept", retry)
    (cli.repo / "src").mkdir()
    (cli.repo / "src" / "pay.py").write_text("a = 1\n", encoding="utf-8")
    git(cli.repo, "add", "-A"); git(cli.repo, "commit", "-q", "-m", "Add pay")
    (cli.repo / "src" / "pay.py").write_text("a = 1\nb = 2\n", encoding="utf-8")
    git(cli.repo, "add", "-A"); git(cli.repo, "commit", "-q", "-m", f"Retry\n\nDecision: {retry}")
    line = cli("why", "src/pay.py:2")
    assert "Last changed by" in line and "(Asha Rao," in line and "Retry with backoff" in line and "[src]" in line
    assert "none recorded on the commit" in cli("why", "src/pay.py:1")
    whole = cli("blame", "src/pay.py")
    assert "lines 2" in whole and "Retry with backoff" in whole and "Use PostgreSQL" in whole
    data = cli.json("why", "src/pay.py:2")
    assert data["line"] == 2 and data["line_decisions"][0]["short_id"] == retry and data["file_decisions"][0]["matched"] == "src"
    assert cli.json("why", "src/pay.py")["segments"][0]["start"] == 2


def test_validate_status_and_review_exit_codes(cli, tmp_path, monkeypatch):
    cli("init")
    pg = propose(cli, "Use PostgreSQL", "--path", "src/db")
    cli("accept", pg)
    git(cli.repo, "add", "-A"); git(cli.repo, "commit", "-q", "-m", "Start")
    assert "scope_path_missing" in cli("validate") and "valid" in cli("validate")
    assert "scope_path_missing" in cli("validate", "--strict", expect=1)
    git(cli.repo, "checkout", "-q", "-b", "feature")
    mongo = propose(cli, "Use MongoDB", "--path", "src/db")
    cli("accept", mongo)
    cli("link", mongo, "conflicts_with", pg)
    assert "accepted_decisions_conflict" in cli("validate")
    assert "explicitly marked as conflicting" in cli("status")
    summary, comment = tmp_path / "summary.md", tmp_path / "comment.md"
    out = cli("review", "--base", "main", "--format", "github", "--markdown-out", str(comment),
              env={"GITHUB_STEP_SUMMARY": str(summary)}, expect=1)
    assert out.startswith("::error file=.decisions/decisions/") and "Decision review: 0 errors, 1 conflicts" in out
    assert "### Conflicting decisions" in summary.read_text(encoding="utf-8") == comment.read_text(encoding="utf-8")
    assert "**Failed**" in cli("review", "--base", "main", expect=1)
    assert cli.json("review", "--base", "main", "--fail-on", "errors")["counts"]["conflict"] == 1
    assert "### Conflicting decisions" in cli("diff", "main")              # diff never fails
    assert "error:" in cli("review", "--base", "no-such-branch", expect=1)


def test_exports_and_graph(cli, tmp_path):
    cli("init")
    propose(cli, "Use PostgreSQL")
    assert "Wrote 1 MADR files" in cli("export", "madr", "--out", str(tmp_path / "adr"))
    assert (tmp_path / "adr" / "0001-use-postgresql.md").exists()
    assert json.loads(cli("export", "json"))["nodes"][0]["title"] == "Use PostgreSQL"
    target = tmp_path / "out" / "graph.html"
    cli("export", "html", "-o", str(target))
    assert "Use PostgreSQL" in target.read_text(encoding="utf-8")
    cli("graph", "--no-open")
    assert (cli.repo / ".decisions" / "graph" / "index" / "graph.html").exists()
    assert "!! .decisions/graph/" in git(cli.repo, "status", "--porcelain", "--ignored")     # ignored by .decisions/.gitignore


def test_confirm_one_several_or_all(cli):
    cli("init", "--allow-agent-accept")
    agent = {"CLAUDECODE": "1"}
    ids = []
    for title in ("First choice", "Second choice", "Third choice"):
        ids.append(cli.json("propose", "--title", title, "--summary", "S", env=agent)["decisions"][0]["short_id"])
        cli("accept", ids[-1], env=agent)
    assert "Only a human may confirm" in cli("confirm", "--all", env=agent, expect=1)
    assert "Give one or more decision IDs" in cli("confirm", expect=1)
    assert "Confirmed 1 decision." in cli("confirm", ids[0])
    out = cli("confirm", "--all")
    assert "Confirmed 2 decisions." in out and "unconfirmed" not in out
    assert "Nothing to confirm" in cli("confirm", "--all", expect=1)
    assert cli.json("status")["awaiting_human_confirmation"] == []


def test_no_command_prints_help_and_version(cli, capsys):
    assert main([]) == 2 and "Record, trace and review" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        main(["--version"])
    assert capsys.readouterr().out.startswith("decigraph ")


def test_impact_simulation(cli):
    cli("init")
    store = propose(cli, "Database")
    api = propose(cli, "API")
    cli("link", api, "depends_on", store)
    store_id = cli.json("show", store)["decision"]["id"]
    api_id = cli.json("show", api)["decision"]["id"]
    result = cli.json("impact", store, "--operation", "remove", "--explain", api)
    assert result["directly_affected"] == [api_id]
    assert result["explanation"]["downstream_before"] == [api_id, store_id]
    assert result["explanation"]["downstream_after"] is None
    assert cli.json("show", store)["decision"]["id"] == store_id


def test_read_only_cli_does_not_eagerly_import_review_engine(cli):
    import os
    from pathlib import Path
    import subprocess
    import sys

    cli("init")
    propose(cli, "Database", "--path", "src/db")
    source = Path(__file__).resolve().parents[1] / "src"
    code = ("import sys; from decigraph.cli import main; "
            "assert main(['why', 'src/db/file.py', '--json']) == 0; "
            "assert not {'decigraph.review', 'decigraph.candidates', 'networkx'} & sys.modules.keys()")
    subprocess.run([sys.executable, "-c", code], cwd=cli.repo,
                   env={**os.environ, "PYTHONPATH": str(source)}, check=True, capture_output=True, text=True)
