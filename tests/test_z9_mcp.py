"""Z9 (H37): MCP has no `correct_decision` tool because correcting an accepted decision is a person's action;
the amend refusal and the tool text point at `decigraph correct` instead."""
import asyncio

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from decigraph import DecisionService
from decigraph.mcp_server import mcp
from test_mcp_server import call, repo  # noqa: F401  (fixture)


def test_no_mcp_tool_corrects_accepted_decisions_and_amend_documents_why():
    async def go():
        async with Client(mcp) as client:
            return await client.list_tools()
    tools = {tool.name: tool for tool in asyncio.run(go())}
    assert "correct_decision" not in tools                      # human-only action; an agent would only be refused
    assert "decigraph correct" in tools["amend_decision"].description


def test_amend_of_an_accepted_decision_points_at_correct(repo):
    DecisionService(repo)
    old = call("propose_decision", title="Use MySQL", summary="Stor")["decisions"][0]["id"]
    call("accept_decision", id=old)
    with pytest.raises(ToolError, match="decigraph correct"):
        call("amend_decision", id=old, summary="Store")
