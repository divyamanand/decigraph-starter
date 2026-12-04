"""Y3 (H21, H10): scope nesting vs technology categories, human-only triage waivers, init defaults, MCP hint."""
import asyncio

import pytest
from fastmcp import Client

from decigraph import Decision, DecisionService, Scope, overlap, review
from decigraph.cli import main
from decigraph.mcp_server import mcp
from decigraph.service import Actor
from decigraph.service.policy import DecisionPolicy
from conftest import git

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BOT = Actor.agent("wave8-y3", on_behalf_of="asha@example.com")


def commit(repo, message="change"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message)


class Project:
    def __init__(self, repo, triage=True):
        self.repo = repo
        if triage:
            (repo / ".decisions").mkdir(exist_ok=True)
            (repo / ".decisions" / "config.yaml").write_text("required_triage: true\n", encoding="utf-8")
        self.service = DecisionService(repo)
        (repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")

    def add(self, title, *, paths=("src",), summary="S", accept=True):
        decision = self.service.propose(Decision(title=title, summary=summary, scope=Scope(paths=list(paths))),
                                        actor=ASHA).decisions[0]
        if accept:
            self.service.accept(decision.id, actor=ASHA)
        return decision

    def branch(self):
        commit(self.repo, "base")
        git(self.repo, "checkout", "-q", "-b", "feature")

    def findings(self, *codes):
        commit(self.repo, "feature")
        report = review.review(self.repo, "main", "HEAD")
        return [f for f in report.findings if f.code in codes]


@pytest.fixture
def project(git_repo):
    git(git_repo, "branch", "-M", "main")
    return Project(git_repo)


# ------------------------------------------------------------------ H21: scope rule

def test_r6_public_graphql_next_to_internal_grpc_is_not_a_conflict(project):
    project.add("Use gRPC with protobuf for internal service APIs", paths=["api", "api/orders", "api/payments"])
    project.branch()
    project.add("Use GraphQL for the public API", paths=["api/public"], summary="Public API is GraphQL.")
    assert project.findings("triage_required", "candidate_conflict") == []


def test_same_path_with_different_api_style_is_still_a_conflict(project):
    project.add("Use gRPC with protobuf for internal service APIs", paths=["api"])
    project.branch()
    project.add("Use GraphQL for the public API", paths=["api"])
    assert [f.code for f in project.findings("triage_required", "candidate_conflict")] == ["triage_required"]


def test_sibling_subpaths_are_not_a_conflict(project):
    project.add("Use PostgreSQL for orders", paths=["src/orders"])
    project.branch()
    project.add("Use MongoDB for orders", paths=["src/billing"])
    assert project.findings("triage_required", "candidate_conflict") == []


def test_a_file_under_the_governed_folder_is_still_a_conflict(project):
    project.add("Use PostgreSQL for orders", paths=["src/orders"])
    project.branch()
    project.add("Use MongoDB for orders", paths=["src/orders/store.py"])
    assert [f.code for f in project.findings("triage_required", "candidate_conflict")] == ["triage_required"]


def test_nested_only_helper():
    assert overlap.nested_only(["api/public"], [], ["api"], [])
    assert not overlap.nested_only(["api"], [], ["api"], [])
    assert not overlap.nested_only(["api/public/x.py"], [], ["api/public"], [])
    assert not overlap.nested_only(["api/public"], ["web"], ["api"], ["web"])
    assert not overlap.nested_only(["api/**"], [], ["api"], [])


def test_polarity_conflicts_on_nested_scopes_still_count(project):
    project.add("Always validate request payloads", paths=["api"])
    project.branch()
    project.add("Never validate request payloads in handlers", paths=["api/public"])
    assert [f.code for f in project.findings("triage_required", "candidate_conflict")] == ["triage_required"]


# ------------------------------------------------------------------ H10: waivers, supersede

def test_an_agent_cannot_waive_triage(project):
    first = project.add("Use PostgreSQL for orders", paths=["src/orders"])
    project.branch()
    second = project.add("Use MongoDB for orders", paths=["src/orders"])
    project.service.link(second.id, "related_to", first.id, actor=BOT, note="independent: different context")
    found = project.findings("triage_required", "candidate_conflict")
    assert [f.code for f in found] == ["triage_required"]


def test_a_human_waiver_with_a_note_clears_triage(project):
    first = project.add("Use PostgreSQL for orders", paths=["src/orders"])
    project.branch()
    second = project.add("Use MongoDB for orders", paths=["src/orders"])
    project.service.link(second.id, "related_to", first.id, actor=Actor.human("cara@example.com"), note="independent: different context")
    assert project.findings("triage_required", "candidate_conflict") == []


def test_an_agent_may_still_record_a_conflicts_with_link(project):
    first = project.add("Use PostgreSQL for orders", paths=["src/orders"])
    project.branch()
    second = project.add("Use MongoDB for orders", paths=["src/orders"])
    project.service.link(second.id, "conflicts_with", first.id, actor=BOT, note="")
    assert project.findings("triage_required", "candidate_conflict") == []


def test_a_superseding_decision_is_never_a_triage_conflict_with_the_one_it_supersedes(project):
    old = project.add("Use PostgreSQL for orders", paths=["src/orders"])
    project.branch()
    new = project.add("Use MongoDB for orders instead of PostgreSQL", paths=["src/orders"])
    project.service.supersede(old.id, new.id, actor=ASHA)
    assert project.findings("triage_required", "candidate_conflict") == []


# ------------------------------------------------------------------ H10: init template, MCP

def test_init_writes_required_triage_and_candidate_check(tmp_path, monkeypatch, git_repo, capsys):
    monkeypatch.chdir(git_repo)
    main(["init"])
    text = (git_repo / ".decisions" / "config.yaml").read_text(encoding="utf-8")
    assert "required_triage: true" in text and "candidate_check: heuristic" in text
    policy = DecisionPolicy.load(git_repo / ".decisions")
    assert policy.required_triage is True and policy.candidate_check == "heuristic"


def test_mcp_propose_returns_candidate_conflicts(git_repo, monkeypatch):
    monkeypatch.setenv("DECIGRAPH_ROOT", str(git_repo))
    service = DecisionService(git_repo)
    first = service.propose(Decision(title="Use PostgreSQL for orders", summary="Orders in PostgreSQL.",
                                     scope=Scope(paths=["src/orders"])), actor=ASHA).decisions[0]
    service.accept(first.id, actor=ASHA)

    async def go():
        async with Client(mcp) as client:
            return (await client.call_tool("propose_decision", {
                "title": "Use MongoDB for orders", "summary": "Orders in MongoDB.", "paths": ["src/orders"]})).data
    result = asyncio.run(go())
    conflicts = result["candidate_conflicts"]
    assert [item["id"] for item in conflicts] == [first.id] and conflicts[0]["reasons"]
    assert "conflicts_with" in result["candidate_conflict_advice"]


def test_a_supersedes_edge_settles_the_pair_even_while_the_old_one_is_still_accepted():
    from types import SimpleNamespace
    from decigraph import candidates
    from decigraph.graph.models import Edge
    old = Decision(title="Use PostgreSQL for orders", summary="S", scope=Scope(paths=["src/orders"])).model_copy(update={"status": "accepted"})
    new = Decision(title="Use MongoDB for orders instead of PostgreSQL", summary="S",
                   scope=Scope(paths=["src/orders"]))
    before = SimpleNamespace(decisions={old.id: old}, edges={})
    bare = SimpleNamespace(decisions={old.id: old, new.id: new}, edges={})
    assert candidates.review_findings(DecisionPolicy(required_triage=True), before, bare)
    edge = Edge.create(new.id, "supersedes", old.id, created_by="agent:bot")
    after = SimpleNamespace(decisions={old.id: old, new.id: new}, edges={edge.edge_id: edge})
    assert [f for f in candidates.review_findings(DecisionPolicy(required_triage=True), before, after)
            if f.code in ("triage_required", "candidate_conflict")] == []
