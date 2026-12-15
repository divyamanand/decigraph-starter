"""The MCP server, driven through an in-memory MCP client."""
import asyncio

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from decigraph import DecisionService
from decigraph.mcp_server import mcp
from decigraph.service import Actor
from conftest import git


@pytest.fixture
def repo(git_repo, monkeypatch):
    monkeypatch.setenv("DECIGRAPH_ROOT", str(git_repo))
    return git_repo


def call(name, **arguments):
    async def go():
        async with Client(mcp) as client:
            return (await client.call_tool(name, arguments)).data
    return asyncio.run(go())


def test_tools_are_listed_with_read_only_hints():
    async def go():
        async with Client(mcp) as client:
            return await client.list_tools()
    tools = {tool.name: tool for tool in asyncio.run(go())}
    assert {"decisions_for_path", "search_decisions", "get_decision", "propose_decision", "accept_decision",
            "supersede_decision", "amend_decision", "link_decisions", "unlink_decisions",
            "record_implementation", "comment_on_decision", "decision_overview", "review_changes", "decision_impact"} == set(tools)
    assert tools["decision_impact"].annotations.read_only_hint is True
    assert tools["search_decisions"].annotations.read_only_hint is True
    assert tools["propose_decision"].annotations.read_only_hint is False
    # No tool lets an agent do what only a person may do.
    assert not {"approve_decision", "reject_decision", "confirm_decision", "deprecate_decision"} & set(tools)


def test_uninitialised_repository_gives_an_actionable_error(repo):
    with pytest.raises(ToolError, match="decigraph init"):
        call("search_decisions", query="anything")
    assert not (repo / ".decisions").exists()


def test_propose_records_the_agent_and_the_person_it_works_for(repo):
    DecisionService(repo)
    out = call("propose_decision", title="Use PostgreSQL", summary="Primary store", paths=["src/db"],
               alternatives=[{"name": "MySQL", "why_not": "weaker JSON support"}])
    saved = DecisionService(repo).get(out["decisions"][0]["id"])
    assert saved.status == "proposed" and saved.alternatives[0].rejected_reason == "weaker JSON support"
    event = DecisionService(repo).history(saved.id)[0]
    assert event.actor.kind == "agent" and event.actor.on_behalf_of == "asha@example.com"
    roles = {p.label: p.roles for p in DecisionService(repo).participants(saved.id)}
    assert roles["human:asha@example.com"] == ("sponsor",)


def test_agent_accept_follows_project_policy(repo):
    DecisionService(repo)
    first = call("propose_decision", title="Use Redis cache", summary="Cache reads")["decisions"][0]["id"]
    accepted = call("accept_decision", id=first)
    assert accepted["decisions"][0]["status"] == "accepted" and accepted["decisions"][0]["needs_human_confirmation"]
    assert call("decision_overview")["awaiting_human_confirmation"][0]["id"] == first

    (repo / ".decisions" / "config.yaml").write_text("allow_agent_accept: false\n", encoding="utf-8")
    second = call("propose_decision", title="Use Kafka", summary="Event bus")["decisions"][0]["id"]
    with pytest.raises(ToolError, match="allow_agent_accept"):
        call("accept_decision", id=second)
    assert call("decision_overview")["policy"]["agent_may_accept"] is False


def test_propose_links_and_reports_a_refused_link(repo):
    DecisionService(repo)
    auth = call("propose_decision", title="Central auth service", summary="Tokens")["decisions"][0]["id"]
    pay = call("propose_decision", title="Payments use auth", summary="S", depends_on=[auth])
    assert pay["linked"] == [{"relation": "depends_on", "target": auth}] and pay["link_errors"] == []
    with pytest.raises(ToolError, match="cycle"):
        call("link_decisions", source_id=auth, relation="depends_on", target_id=pay["decisions"][0]["id"])
    bad = call("propose_decision", title="Another one", summary="S", related_to=["dec_" + "0" * 32])
    assert bad["link_errors"][0]["relation"] == "related_to" and bad["decisions"][0]["status"] == "proposed"


def test_decisions_for_path_reports_file_and_line_level(repo):
    service = DecisionService(repo)
    human = Actor.human("asha@example.com", name="Asha Rao")
    from decigraph import Decision, Scope
    store = service.propose(Decision(title="Use PostgreSQL", summary="S", scope=Scope(paths=["src"])), actor=human).decisions[0]
    service.accept(store.id, actor=human)
    index = service.propose(Decision(title="Index orders by customer", summary="S"), actor=human).decisions[0]
    service.accept(index.id, actor=human)
    (repo / "src").mkdir()
    (repo / "src" / "db.py").write_text("one = 1\n", encoding="utf-8")
    git(repo, "add", "-A"); git(repo, "commit", "-q", "-m", "Add db")
    (repo / "src" / "db.py").write_text("one = 1\ntwo = 2\n", encoding="utf-8")
    git(repo, "add", "-A"); git(repo, "commit", "-q", "-m", f"Add index\n\nDecision: {index.short_id}")

    whole = call("decisions_for_path", path="src/db.py")
    assert [d["id"] for d in whole["file_decisions"]] == [store.id]
    assert [(s["start"], s["end"], s["decisions"][0]["id"]) for s in whole["segments"]] == [(2, 2, index.id)]
    line = call("decisions_for_path", path="src/db.py", line=2)
    assert [d["id"] for d in line["line_decisions"]] == [index.id] and line["commit"]["author"] == "Asha Rao"
    assert call("decisions_for_path", path="src/db.py", line=1)["line_decisions"] == []


def test_supersede_amend_comment_and_implementation(repo):
    DecisionService(repo)
    old = call("propose_decision", title="Use MySQL", summary="Store")["decisions"][0]["id"]
    with pytest.raises(ToolError, match="proposed"):
        call("supersede_decision", old_id=old, title="Use PostgreSQL", summary="Better fit")
    assert call("amend_decision", id=old, paths=["src/db"])["decisions"][0]["paths"] == ["src/db"]   # still a proposal
    call("accept_decision", id=old)
    with pytest.raises(ToolError, match="only its scope"):
        call("amend_decision", id=old, summary="Changed my mind")
    with pytest.raises(ToolError, match="Only a human may change the scope"):
        call("amend_decision", id=old, paths=[])                 # an agent must not be able to switch a decision off
    out = call("supersede_decision", old_id=old, title="Use PostgreSQL", summary="Better fit", note="scaling")
    new_id = out["decisions"][0]["id"]
    assert [d["status"] for d in out["decisions"]] == ["accepted", "superseded"]
    call("comment_on_decision", id=new_id, text="Check connection limits")
    call("record_implementation", id=new_id, commits=["abc1234"])
    full = call("get_decision", id=new_id[:12])
    assert full["decision"]["implementation"] == {"status": "in_progress", "pull_requests": [], "commits": ["abc1234"], "notes": ""}
    assert [e["action"] for e in full["history"]] == ["supersede", "comment", "implement"]
    assert full["related"][0]["label"] == "supersedes"
    assert [d["title"] for d in call("search_decisions", query="postgres")["decisions"]] == ["Use PostgreSQL"]
    with pytest.raises(ToolError, match="does not exist"):
        call("get_decision", id="dec_ffffffff")


def test_decision_impact_read_only(repo):
    DecisionService(repo)
    store = call("propose_decision", title="Database", summary="Store records")["decisions"][0]["id"]
    api = call("propose_decision", title="API", summary="Uses database", depends_on=[store])["decisions"][0]["id"]
    result = call("decision_impact", id=store, operation="remove", explain_id=api)
    assert result["directly_affected"] == [api]
    assert result["explanation"]["downstream_before"] == [api, store]
    assert result["explanation"]["downstream_after"] is None
    assert call("get_decision", id=store)["decision"]["id"] == store
