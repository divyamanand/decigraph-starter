"""X20.4: MCP search_decisions reports truncation and allows a larger limit."""
import pytest
from fastmcp.exceptions import ToolError

from decigraph import Decision, DecisionService
from decigraph.service import Actor
from test_mcp_server import call, repo  # noqa: F401  (fixture and helper)


@pytest.fixture
def many(repo):
    service = DecisionService(repo)
    for n in range(60):
        service.propose(Decision(title=f"Cache layer {n}", summary="S"), actor=Actor.human("asha"))
    return repo


def test_truncation_is_reported(many):
    out = call("search_decisions", query="cache", limit=10)
    assert len(out["decisions"]) == 10 and out["total"] == 60 and out["truncated"] is True


def test_limit_above_fifty_is_allowed_and_complete_result_is_not_truncated(many):
    out = call("search_decisions", query="cache", limit=100)
    assert len(out["decisions"]) == 60 and out["total"] == 60 and out["truncated"] is False


def test_limit_has_an_upper_bound(many):
    with pytest.raises(ToolError):
        call("search_decisions", query="cache", limit=100000)
