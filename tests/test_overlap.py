"""N1: propose-time overlap and duplicate detection, explicit amend scope, MCP agent identity."""
import asyncio
import json

import pytest
from fastmcp import Client

from conftest import decision
from decigraph import DecisionService
from decigraph.cli import main
from decigraph.mcp_server import mcp
from decigraph.overlap import find_overlaps, jaccard, lost_paths, normalise_title, paths_overlap
from decigraph.schema import DecisionStatus


# ---------------------------------------------------------------- unit: find_overlaps

def titles(found):
    return [item.decision.title for item in found]


def test_exact_duplicate_ignores_case_whitespace_and_punctuation():
    existing = decision("Use PostgreSQL for orders", status=DecisionStatus.ACCEPTED)
    report = find_overlaps([existing], [], "  use  postgresql, for ORDERS! ")
    assert [(d.kind, d.similarity) for d in report.duplicates] == [("exact", 1.0)]
    assert normalise_title("A--b  C") == "a b c"


def test_near_duplicate_at_threshold_and_no_false_positive():
    existing = decision("Use Redis for session cache storage today")        # 7 tokens
    near = find_overlaps([existing], [], "Use Redis for session cache storage")    # 6/7 = 0.857
    assert [(d.kind, d.similarity) for d in near.duplicates] == [("near", 0.86)]
    # 4 shared of 5 distinct tokens = 0.8 exactly: included; 0.75: excluded
    assert jaccard("a b c d".split(), "a b c d e".split()) == 0.8
    assert find_overlaps([decision("alpha beta gamma delta")], [], "alpha beta gamma delta epsilon").duplicates
    assert not find_overlaps([decision("alpha beta gamma delta")], [], "alpha beta gamma epsilon").duplicates
    different = find_overlaps([decision("Use PostgreSQL for orders")], [], "Adopt Kafka for event streaming")
    assert different.duplicates == [] and different.overlaps == []


def test_only_live_decisions_count_and_self_is_excluded():
    old = decision("Use PostgreSQL", status=DecisionStatus.REJECTED, paths=["src/db"])
    mine = decision("Use PostgreSQL", paths=["src/db"])
    report = find_overlaps([old, mine], ["src/db"], "Use PostgreSQL", exclude_id=mine.id)
    assert report.overlaps == [] and report.duplicates == []


@pytest.mark.parametrize("proposed, existing, expected", [
    (["src/db/models.py"], ["src/db"], True),             # folder prefix
    (["src/db"], ["src/db/models.py"], True),             # reverse prefix
    (["src/db/models.py"], ["src/**/*.py"], True),        # glob covers file
    (["src/*.py"], ["src/**"], True),                     # glob vs glob, nested literal folders
    (["src/api"], ["src/db"], False),
    (["src/database"], ["src/db"], False),                # not a string-prefix match
    (["src/api"], ["src/*.py"], False),                   # a glob on direct files does not reach a folder
    (["src/db"], ["."], True),                            # whole repository
])
def test_path_overlap_rules(proposed, existing, expected):
    found = find_overlaps([decision("Other", status=DecisionStatus.ACCEPTED, paths=existing)], proposed, "New thing")
    assert bool(found.overlaps) is expected
    assert paths_overlap(proposed[0], existing[0]) is expected


def test_component_overlap_and_ordering():
    accepted = decision("B accepted", status=DecisionStatus.ACCEPTED, components=["Billing"])
    proposed = decision("A proposed", components=["billing"])
    report = find_overlaps([proposed, accepted], [], "New", components=["BILLING"])
    assert titles(report.overlaps) == ["B accepted", "A proposed"]      # accepted first
    assert report.overlaps[0].reason == "component billing"


def test_lost_paths():
    assert lost_paths(["src/a", "src/b"], ["src/a"]) == ["src/b"]
    assert lost_paths(["src/a/x.py"], ["src"]) == []
    assert lost_paths(["src/a"], ["src/a", "docs"]) == []


# ---------------------------------------------------------------- service validate warning

def test_validate_warns_on_exact_duplicate_of_accepted_with_overlapping_scope(service, human):
    first = service.propose(decision("Use PostgreSQL", paths=["src/db"]), actor=human).decisions[0]
    service.accept(first.id, actor=human)
    service.propose(decision("use postgresql!", paths=["src/db/models"]), actor=human)
    service.propose(decision("Use PostgreSQL", paths=["docs"]), actor=human)           # no scope overlap
    service.propose(decision("Use PostgreSQL 16", paths=["src/db"]), actor=human)      # near, not exact
    codes = [(i.code, i.severity) for i in service.validate().issues if i.code == "duplicate_decision"]
    assert codes == [("duplicate_decision", "warning")]


# ---------------------------------------------------------------- CLI

@pytest.fixture
def cli(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)

    def run(*args, expect=0):
        code = main(list(args))
        captured = capsys.readouterr()
        assert code == expect, captured.err or captured.out
        return captured.out
    run.repo = git_repo
    return run


def seed_accepted(cli, title="Use PostgreSQL for orders", path="src/db"):
    cli("init")
    data = json.loads(cli("propose", "--title", title, "--summary", "S", "--path", path, "--json"))
    short = data["decisions"][0]["short_id"]
    cli("accept", short)
    return short


def test_cli_propose_text_lists_governing_decisions_and_duplicates(cli):
    first = seed_accepted(cli)
    out = cli("propose", "--title", "Use PostgreSQL for orders", "--summary", "S", "--path", "src/db/models.py")
    lines = out.splitlines()
    assert lines[0] == "Proposed."
    assert any(first in line and "accepted" in line and "Use PostgreSQL for orders" in line for line in lines)
    assert f"repeats accepted decision {first}".lower() in out.lower()      # H58: an accepted twin is called a repeat
    assert "comment on or amend it" in out
    near = cli("propose", "--title", "Use PostgreSQL for the orders", "--summary", "S", "--path", "docs")
    assert "near-duplicate" in near and "Decisions already covering" not in near and "Repeats accepted decision" in near


def test_cli_propose_json_has_overlaps_and_duplicates_and_exits_zero(cli):
    first = seed_accepted(cli)
    data = json.loads(cli("propose", "--title", "Use PostgreSQL for orders", "--summary", "S",
                          "--path", "src/db", "--json"))
    assert [o["short_id"] for o in data["overlaps"]][0] == first
    assert data["overlaps"][0]["status"] == "accepted"
    assert data["duplicates"][0]["short_id"] == first and data["duplicates"][0]["kind"] == "exact"
    clean = json.loads(cli("propose", "--title", "Something else entirely", "--summary", "S",
                           "--path", "ui", "--json"))
    assert clean["overlaps"] == [] and clean["duplicates"] == []


# ---------------------------------------------------------------- MCP parity

def call(name, **arguments):
    async def go():
        async with Client(mcp) as client:
            return (await client.call_tool(name, arguments)).data
    return asyncio.run(go())


def test_mcp_propose_returns_the_same_overlap_data_as_the_cli(git_repo, monkeypatch, capsys):
    monkeypatch.setenv("DECIGRAPH_ROOT", str(git_repo))
    monkeypatch.chdir(git_repo)
    first = seed_accepted_in(git_repo, capsys)
    out = call("propose_decision", title="Use PostgreSQL for orders", summary="S", paths=["src/db"])
    cli_data = json.loads(run_cli(capsys, "propose", "--title", "Use PostgreSQL for orders", "--summary", "S",
                                  "--path", "src/db", "--json"))
    assert out["duplicates"][0]["short_id"] == first
    for key in ("overlaps", "duplicates"):
        stable = lambda items: [(i["short_id"], i["status"], i.get("kind"), i["title"]) for i in items
                                if i["status"] == "accepted"]
        assert stable(out[key]) == stable(cli_data[key])


def run_cli(capsys, *args):
    assert main(list(args)) == 0
    return capsys.readouterr().out


def seed_accepted_in(repo, capsys):
    run_cli(capsys, "init")
    short = json.loads(run_cli(capsys, "propose", "--title", "Use PostgreSQL for orders", "--summary", "S",
                               "--path", "src/db", "--json"))["decisions"][0]["short_id"]
    run_cli(capsys, "accept", short)
    return short


# ---------------------------------------------------------------- F15: amend scope

def test_amend_path_replaces_and_says_so_with_scope_loss_warning(cli):
    short = seed_accepted(cli, path="src/db")
    out = cli("amend", short, "--path", "src/api")
    assert "src/db" in out and "src/api" in out and "->" in out
    assert "no longer covers: src/db" in out
    data = json.loads(cli("amend", short, "--path", "src/other", "--json"))
    assert data["scope_change"] == {"old": ["src/api"], "new": ["src/other"]}
    assert [w["code"] for w in data["warnings"]] == ["scope_narrowed"]


def test_amend_add_path_appends_without_warning(cli):
    short = seed_accepted(cli, path="src/db")
    out = cli("amend", short, "--add-path", "src/api")
    assert "src/db, src/api" in out and "no longer covers" not in out
    data = json.loads(cli("amend", short, "--add-path", "src/db", "--add-path", "docs", "--json"))
    assert data["scope_change"]["new"] == ["src/db", "src/api", "docs"] and data["warnings"] == []
    # widening a replacement to a parent folder is not a loss
    assert "no longer covers" not in cli("amend", short, "--path", "src", "--path", "docs")


# ---------------------------------------------------------------- MCP identity

def test_mcp_records_agent_id_from_env_and_option(git_repo, monkeypatch):
    from decigraph import mcp_server
    monkeypatch.setenv("DECIGRAPH_ROOT", str(git_repo))
    monkeypatch.delenv("DECIGRAPH_AGENT", raising=False)
    DecisionService(git_repo)

    def author():
        out = call("propose_decision", title="T " + str(object()), summary="S")
        service = DecisionService(git_repo)
        return service.history(out["decisions"][0]["id"])[0].actor.label()

    assert author() != "agent:mcp"
    monkeypatch.setenv("DECIGRAPH_AGENT_ID", "swarm-7")
    assert author() == "agent:swarm-7"
    monkeypatch.setattr(mcp_server, "_AGENT_ID_OPTION", "cli-opt")      # option wins over env
    assert author() == "agent:cli-opt"
    assert mcp_server.parse_agent_id(["--agent-id", "from-argv"]) == "from-argv"
    assert mcp_server._AGENT_ID_OPTION == "from-argv"


def test_decigraph_mcp_command_passes_the_agent_id_through(monkeypatch):
    from decigraph import mcp_server
    seen = []
    monkeypatch.setattr(mcp_server.mcp, "run", lambda **kw: seen.append(mcp_server._AGENT_ID_OPTION))
    monkeypatch.setattr(mcp_server, "_AGENT_ID_OPTION", None)
    assert main(["mcp", "--agent-id", "bot-1"]) == 0
    assert main(["mcp", "--as-agent", "bot-2"]) == 0
    assert seen == ["bot-1", "bot-2"]
