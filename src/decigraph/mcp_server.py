"""MCP server: the decision tools a coding agent uses.

Every tool goes through DecisionService, so an agent gets the same checks,
all-or-nothing writes and journal as a person at the command line. The agent
always acts as an agent: it cannot approve, reject, deprecate or confirm.
"""
from __future__ import annotations

import argparse
import os
import re
from datetime import date
from pathlib import Path
from typing import Annotated, Any, Literal

from fastmcp import Context, FastMCP
from fastmcp.exceptions import ToolError
from pydantic import Field, ValidationError

from decigraph import __version__, gitio, overlap, review as review_module, serialize, trace
from decigraph.graph.merge import MergeAnalyzer
from decigraph.identity import git_identity
from decigraph.repositories.errors import RepositoryError
from decigraph.schema import Alternative, Decision, DecisionQuery, Scope
from decigraph.service import Actor, DecisionService, ServiceError

DIRECTORY = ".decisions"
Relation = Literal["depends_on", "conflicts_with", "related_to"]
Status = Literal["proposed", "accepted", "rejected", "deprecated", "superseded"]

INSTRUCTIONS = """DeciGraph is this repository's record of engineering decisions: what was decided, why,
by whom, and which code each decision governs.

Use it like this:
1. Before designing or editing code, call decisions_for_path for the files involved (or search_decisions
   for a topic). Follow accepted decisions. If the task conflicts with one, stop and tell the user.
2. When the user makes or approves a design choice, record it with propose_decision. Include the
   alternatives that were rejected and why, and the paths the decision governs.
3. If a new decision replaces an old one use supersede_decision; if it contradicts one that stays,
   link them with conflicts_with and tell the user.
4. After committing code that carries out a decision, add a "Decision: <id>" trailer to the commit
   message, or call record_implementation with the commit hash.

You act as an AI agent. You cannot approve, reject, deprecate or confirm decisions: a person does that
with the decigraph command line. Never edit files under .decisions by hand."""

mcp = FastMCP("decigraph", instructions=INSTRUCTIONS, version=__version__)

READ_ONLY = {"readOnlyHint": True, "idempotentHint": True, "openWorldHint": False}
WRITES = {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}


def _root() -> Path:
    configured = os.environ.get("DECIGRAPH_ROOT") or os.environ.get("CLAUDE_PROJECT_DIR")
    start = Path(configured).expanduser() if configured else Path.cwd()
    return (gitio.repository_root(start) or start).resolve()


def _service() -> DecisionService:
    root = _root()
    if not (root / DIRECTORY).is_dir():
        raise ToolError(
            f"This repository ({root}) does not record decisions yet. Ask the user to run "
            "'decigraph init' in it; do not create the .decisions folder yourself.")
    return DecisionService(root)


# Set by --agent-id; wins over the environment and over the name the MCP client announces.
_AGENT_ID_OPTION: str | None = None


def parse_agent_id(argv: list[str] | None = None) -> str | None:
    """Read --agent-id (alias --as-agent) from the command line and remember it for this server."""
    global _AGENT_ID_OPTION
    parser = argparse.ArgumentParser(prog="decigraph-mcp", description="DeciGraph MCP server (stdio)")
    parser.add_argument("--agent-id", "--as-agent", dest="agent_id", metavar="ID",
                        help="record this agent id on every action (default: $DECIGRAPH_AGENT_ID, then the client's name)")
    parser.add_argument("--root", metavar="DIR",
                        help="the repository to serve (default: $DECIGRAPH_ROOT, $CLAUDE_PROJECT_DIR, then the current directory)")
    parsed = parser.parse_args(argv)
    if parsed.root:
        os.environ["DECIGRAPH_ROOT"] = parsed.root
    _AGENT_ID_OPTION = (parsed.agent_id or "").strip() or None
    return _AGENT_ID_OPTION


def _agent_id(ctx: Context | None) -> str:
    # Order: --agent-id, DECIGRAPH_AGENT_ID, DECIGRAPH_AGENT (older name), the client's name, "agent".
    for explicit in (_AGENT_ID_OPTION, os.environ.get("DECIGRAPH_AGENT_ID"), os.environ.get("DECIGRAPH_AGENT")):
        if explicit and explicit.strip():
            return explicit.strip()
    name = None
    try:
        params = ctx.session.client_params
        info = getattr(params, "client_info", None) or getattr(params, "clientInfo", None)
        name = getattr(info, "name", None)
    except Exception:
        name = None
    slug = re.sub(r"[^a-z0-9._-]+", "-", (name or "").lower()).strip("-")
    return slug or "agent"


def _actor(service: DecisionService, ctx: Context | None) -> Actor:
    email, _ = git_identity(service.repository_root)
    return Actor.agent(_agent_id(ctx), on_behalf_of=email)


def _with_warnings(data: dict[str, Any], service: DecisionService, ids=None) -> dict[str, Any]:
    """Add a ``warnings`` field when a decision just read no longer matches its journal (local tampering notice)."""
    notes = service.tamper_warnings(ids)
    return {**data, "warnings": notes} if notes else data


def _guard(call):
    """Turn service errors into messages the agent can act on."""
    try:
        return call()
    except ToolError:
        raise
    except ValidationError as error:
        first = error.errors()[0]
        raise ToolError(f"Invalid {'.'.join(str(p) for p in first['loc']) or 'input'}: {first['msg']}") from None
    except (ServiceError, RepositoryError, gitio.GitError, ValueError) as error:
        raise ToolError(str(error) or error.__class__.__name__) from None


def _decision(title: str, summary: str, context: str, rationale: str, alternatives: list[dict] | None,
              consequences: list[str] | None, paths: list[str] | None, components: list[str] | None,
              tags: list[str] | None, review_by: str | None) -> Decision:
    options = [Alternative(name=item.get("name", ""), description=item.get("description", ""),
                           rejected_reason=item.get("why_not", item.get("rejected_reason", "")))
               for item in alternatives or []]
    return Decision(title=title, summary=summary, context=context, rationale=rationale, alternatives=options,
                    consequences=consequences or [],
                    scope=Scope(paths=paths or [], components=components or [], tags=tags or []),
                    review_by=date.fromisoformat(review_by) if review_by else None)


# ---------------------------------------------------------------------- reads

@mcp.tool(annotations=READ_ONLY)
def decisions_for_path(
    path: Annotated[str, Field(description="File or folder, relative to the repository root")],
    line: Annotated[int | None, Field(description="1-based line number, to see the decisions behind that exact line", ge=1)] = None,
) -> dict[str, Any]:
    """Which accepted decisions govern this file (and, with a line number, that line).

    Call this before editing a file. "file_decisions" come from decision scopes;
    "line_decisions" come from the commit that last changed the line.
    """
    def run():
        service = _service()
        found = trace.trace_file(service, path)
        return _with_warnings(serialize.line_trace(found, line) if line else serialize.file_trace(found), service)
    return _guard(run)


@mcp.tool(annotations=READ_ONLY)
def search_decisions(
    query: Annotated[str, Field(description="Words to look for; leave empty to list by filters")] = "",
    status: Annotated[list[Status] | None, Field(description="Only these statuses; default is every status")] = None,
    path: Annotated[str | None, Field(description="Only decisions whose scope touches this path")] = None,
    tag: str | None = None,
    component: str | None = None,
    limit: Annotated[int, Field(ge=1, le=1000)] = 10,
) -> dict[str, Any]:
    """Find decisions by words in their title, summary, reasoning or scope. Best match first.

    The result says how many decisions matched (total) and whether the list was cut (truncated)."""
    def run():
        filters = DecisionQuery(statuses=set(status) if status else None, tags=[tag] if tag else [],
                                component=component, path=path, limit=1_000_000)
        service = _service()
        matches = service.search(query, filters)
        return _with_warnings({"decisions": [serialize.brief(item) for item in matches[:limit]],
                               "total": len(matches), "truncated": len(matches) > limit}, service,
                              {item.id for item in matches[:limit]})
    return _guard(run)


@mcp.tool(annotations=READ_ONLY)
def get_decision(
    id: Annotated[str, Field(description="Decision ID, or a unique prefix such as dec_3fa9c1d2")],
) -> dict[str, Any]:
    """One decision in full: reasoning, alternatives, links, the people involved and its history."""
    def run():
        service = _service()
        decision = service.get(id)
        return _with_warnings({
            "decision": serialize.full(decision),
            "related": [serialize.related(item) for item in service.related(decision.id)],
            "people": [serialize.participant(item) for item in service.participants(decision.id)],
            "history": [serialize.event(item) for item in service.history(decision.id)],
        }, service, {decision.id})
    return _guard(run)


@mcp.tool(annotations=READ_ONLY)
def decision_impact(id: str, operation: Literal["change", "remove", "supersede"] = "change",
                    replacement_id: str | None = None, proposed_paths: list[str] | None = None,
                    proposed_components: list[str] | None = None, proposed_dependencies: list[str] | None = None,
                    explain_id: str | None = None) -> dict[str, Any]:
    """Simulate a decision change without writing records. Reachability is not proof of contradiction.
    Pass an empty proposed_dependencies list to remove all outgoing dependencies in the simulation.
    """
    def run():
        service = _service()
        report = service.impact(id, operation=operation, replacement_id=replacement_id,
                                proposed_paths=proposed_paths, proposed_components=proposed_components,
                                proposed_dependencies=proposed_dependencies)
        data = report.to_json()
        if explain_id is not None:
            identifier = service.get(explain_id).id
            data["explanation"] = {
                "downstream_before": report.dependency_path(identifier),
                "upstream_before": report.dependency_path(identifier, upstream=True),
                "downstream_after": report.dependency_path(identifier, proposed=True),
                "upstream_after": report.dependency_path(identifier, upstream=True, proposed=True),
                "simulation_cycle": report.simulation_cycle_path(identifier),
            }
        return _with_warnings(data, service)
    return _guard(run)


@mcp.tool(annotations=READ_ONLY)
def verify_formal_constraints(snapshot_json: str | None = None, decision_id: str | None = None,
                              timeout_ms: Annotated[int, Field(ge=1, le=60000)] = 5000,
                              ref: str | None = None) -> dict[str, Any]:
    """Verify exactly one supplied snapshot or committed repository ref, read-only.
    Results are advisory. A focused decision never restricts the constraint search.
    """
    from decigraph.formal_worker import run_isolated
    from decigraph.formal_scenarios import verify_repository

    def run():
        if (snapshot_json is None) == (ref is None):
            raise ValueError("supply exactly one of snapshot_json or ref")
        if ref is not None:
            return verify_repository(_root(), ref, decision_id=decision_id, timeout_ms=timeout_ms,
                                     directory=DIRECTORY)
        return run_isolated("verify", snapshot_json, decision_id=decision_id, timeout_ms=timeout_ms)
    return _guard(run)


@mcp.tool(annotations=READ_ONLY)
def simulate_formal_constraints(base_snapshot_json: str | None = None, proposed_snapshot_json: str | None = None,
                                timeout_ms: Annotated[int, Field(ge=1, le=60000)] = 5000,
                                max_checks: Annotated[int, Field(ge=1, le=256)] = 64,
                                ref: str | None = None, decision_id: str | None = None,
                                operation: str | None = None, formalization_json: str | None = None,
                                replacement_id: str | None = None) -> dict[str, Any]:
    """Compare two supplied snapshots or a committed ref and hypothetical decision.
    Operations: change (formalization_json), accept, remove, supersede (replacement_id).
    No records are written or approvals granted. Incomplete search is not proof of absence.
    """
    from decigraph.formal_worker import run_isolated
    from decigraph.formal_scenarios import simulate_repository
    from decigraph.formal_io import parse_formalization

    def run():
        if ref is not None:
            if base_snapshot_json is not None or proposed_snapshot_json is not None or decision_id is None:
                raise ValueError("ref requires decision_id and excludes supplied snapshots")
            formal = parse_formalization(formalization_json) if formalization_json is not None else None
            return simulate_repository(_root(), ref, decision_id, operation=operation or "change",
                                       formalization=formal, replacement_id=replacement_id,
                                       timeout_ms=timeout_ms, max_checks=max_checks, directory=DIRECTORY)
        if (base_snapshot_json is None or proposed_snapshot_json is None or
                any(v is not None for v in (decision_id, operation, formalization_json, replacement_id))):
            raise ValueError("provide both snapshots without repository scenario parameters")
        return run_isolated("simulate", base_snapshot_json, proposed_json=proposed_snapshot_json,
                            timeout_ms=timeout_ms, max_checks=max_checks)
    return _guard(run)


@mcp.tool(annotations=READ_ONLY)
def decision_overview() -> dict[str, Any]:
    """Where things stand: counts, proposals waiting for a person, agent decisions awaiting confirmation, problems."""
    def run():
        service = _service()
        decisions, edges = service._load()
        policy = service.policy()
        report = service.validate(check_files=True, check_integrity=True)
        conflicts = [item for item in MergeAnalyzer().analyze(decisions, edges, overlaps=False).findings
                     if item.code == "accepted_decisions_conflict"]
        return _with_warnings({
            "counts": {name: sum(1 for item in decisions if item.status == name)
                       for name in ("proposed", "accepted", "rejected", "deprecated", "superseded")},
            "policy": {"agent_may_accept": policy.allow_agent_accept and policy.required_approvals == 1,
                       "required_approvals": policy.required_approvals},
            "proposed": [serialize.brief(item) for item in decisions if item.status == "proposed"],
            "awaiting_human_confirmation": [serialize.brief(item) for item in decisions
                                            if serialize.brief(item)["needs_human_confirmation"]],
            "problems": [serialize.issue(item) for item in [*report.issues, *conflicts]
                         if item.code != "unconfirmed_agent_decision"],
        }, service)
    return _guard(run)


@mcp.tool(annotations=READ_ONLY)
def review_changes(
    base: Annotated[str, Field(description="Branch or commit to compare with, e.g. main or origin/main")] = "main",
) -> dict[str, Any]:
    """What a pull request check would say about the current working tree compared with a base branch.

    Reports new decision conflicts, graph errors, decision changes, and the accepted
    decisions governing the files changed. Run it before opening a pull request.
    """
    def run():
        return review_module.to_json(review_module.review(_root(), base))
    return _guard(run)


# --------------------------------------------------------------------- writes

@mcp.tool(annotations=WRITES)
def propose_decision(
    ctx: Context,
    title: Annotated[str, Field(description="The decision in a few words, e.g. 'Use PostgreSQL for orders'", min_length=3, max_length=240)],
    summary: Annotated[str, Field(description="One or two sentences stating what was decided", min_length=1)],
    context: Annotated[str, Field(description="The problem or situation that forced a choice")] = "",
    rationale: Annotated[str, Field(description="Why this option was chosen")] = "",
    alternatives: Annotated[list[dict[str, str]] | None, Field(description="Rejected options, each {name, why_not}")] = None,
    consequences: Annotated[list[str] | None, Field(description="What follows from this decision, good and bad")] = None,
    paths: Annotated[list[str] | None, Field(description="Files, folders or globs this decision governs")] = None,
    components: list[str] | None = None,
    tags: list[str] | None = None,
    depends_on: Annotated[list[str] | None, Field(description="IDs of decisions this one relies on")] = None,
    conflicts_with: Annotated[list[str] | None, Field(description="IDs of decisions this one contradicts")] = None,
    related_to: list[str] | None = None,
    review_by: Annotated[str | None, Field(description="Date (YYYY-MM-DD) after which the decision should be re-checked")] = None,
) -> dict[str, Any]:
    """Record a design decision as a proposal.

    Use it when the user makes or approves a choice worth remembering: a technology,
    a pattern, a constraint, an API shape. Search first so you do not duplicate an
    existing decision. A person accepts it later, unless this project lets agents
    accept (see accept_decision).
    """
    def run():
        service = _service()
        actor = _actor(service, ctx)
        result = service.propose(_decision(title, summary, context, rationale, alternatives, consequences,
                                           paths, components, tags, review_by), actor=actor)
        saved = result.decisions[0]
        linked, link_errors = [], []
        for relation, targets in (("depends_on", depends_on), ("conflicts_with", conflicts_with),
                                  ("related_to", related_to)):
            for target in targets or []:
                try:
                    service.link(saved.id, relation, target, actor=actor)
                    linked.append({"relation": relation, "target": target})
                except (ServiceError, RepositoryError) as error:
                    link_errors.append({"relation": relation, "target": target, "error": str(error)})
        found = service.overlaps_for(saved)
        governing = [serialize.brief(item.decision) for item in found.overlaps if item.decision.status == "accepted"][:5]
        return {**serialize.result(result), "linked": linked, "link_errors": link_errors,
                "accepted_decisions_covering_the_same_paths": governing, **overlap.to_json(found),
                "next": "A person must accept this with 'decigraph accept " + saved.short_id
                        + "' unless the project lets agents accept."}
    return _guard(run)


@mcp.tool(annotations=WRITES)
def accept_decision(ctx: Context, id: str, note: str = "") -> dict[str, Any]:
    """Accept a proposed decision yourself, when the user told you to go ahead and the project allows it.

    The decision is marked as accepted by an agent and stays flagged until a person
    runs 'decigraph confirm'. If the project does not allow it you get an error:
    then ask the user to accept it.
    """
    def run():
        service = _service()
        return serialize.result(service.accept(id, actor=_actor(service, ctx), note=note))
    return _guard(run)


@mcp.tool(annotations=WRITES)
def supersede_decision(
    ctx: Context,
    old_id: Annotated[str, Field(description="The accepted decision being replaced")],
    replacement_id: Annotated[str | None, Field(description="An already accepted decision that replaces it")] = None,
    title: str | None = None,
    summary: str | None = None,
    context: str = "",
    rationale: str = "",
    alternatives: list[dict[str, str]] | None = None,
    consequences: list[str] | None = None,
    paths: list[str] | None = None,
    components: list[str] | None = None,
    tags: list[str] | None = None,
    note: Annotated[str, Field(description="Why the old decision is being replaced")] = "",
) -> dict[str, Any]:
    """Replace an accepted decision with a new one, keeping the old one in history.

    Give either replacement_id, or title and summary for a new decision. The old
    decision becomes 'superseded' and the two are linked in the same step.
    """
    def run():
        service = _service()
        if replacement_id:
            new: Decision | str = replacement_id
        elif title and summary:
            new = _decision(title, summary, context, rationale, alternatives, consequences, paths, components,
                            tags, None)
        else:
            raise ToolError("Give replacement_id, or both title and summary for the new decision")
        return serialize.result(service.supersede(old_id, new, actor=_actor(service, ctx), note=note))
    return _guard(run)


@mcp.tool(annotations=WRITES)
def amend_decision(
    ctx: Context,
    id: str,
    title: str | None = None,
    summary: str | None = None,
    context: str | None = None,
    rationale: str | None = None,
    alternatives: list[dict[str, str]] | None = None,
    consequences: list[str] | None = None,
    paths: Annotated[list[str] | None, Field(description="Replaces the whole list of governed paths")] = None,
    components: list[str] | None = None,
    tags: list[str] | None = None,
    review_by: str | None = None,
    note: str = "",
    expected_revision: Annotated[int | None, Field(
        description="Refuse if the decision is no longer at this revision (as read from get_decision)")] = None,
) -> dict[str, Any]:
    """Correct a proposal that has not been accepted yet. Changing it drops approvals already given.

    An accepted decision cannot be amended by an agent. To change what it says, use
    supersede_decision. To fix a typo or wording in an accepted decision, ask the user to run:
    decigraph correct <id> --field summary --value "..." --reason "..." (there is no MCP tool for it:
    correcting an accepted decision is a person's action). To change which paths it governs (for example after files moved),
    ask the user to run: decigraph amend <id> --path <new path>
    """
    def run():
        service = _service()
        fields: dict[str, Any] = {name: value for name, value in
                                  (("title", title), ("summary", summary), ("context", context),
                                   ("rationale", rationale), ("consequences", consequences)) if value is not None}
        if alternatives is not None:
            fields["alternatives"] = [{"name": item.get("name", ""), "description": item.get("description", ""),
                                       "rejected_reason": item.get("why_not", item.get("rejected_reason", ""))}
                                      for item in alternatives]
        if paths is not None or components is not None or tags is not None:
            current = service.get(id).scope
            fields["scope"] = Scope(paths=current.paths if paths is None else paths,
                                    components=current.components if components is None else components,
                                    tags=current.tags if tags is None else tags)
        if review_by is not None:
            fields["review_by"] = date.fromisoformat(review_by) if review_by else None
        if not fields:
            raise ToolError("Nothing to amend: pass at least one field to change")
        return serialize.result(service.amend(id, actor=_actor(service, ctx), note=note,
                                             expected_revision=expected_revision, **fields))
    return _guard(run)


@mcp.tool(annotations=WRITES)
def link_decisions(ctx: Context, source_id: str, relation: Relation, target_id: str, note: str = "") -> dict[str, Any]:
    """Relate two decisions: depends_on (source needs target), conflicts_with, or related_to.

    A depends_on link that would create a loop is refused and the loop is shown.
    """
    def run():
        service = _service()
        return serialize.result(service.link(source_id, relation, target_id, actor=_actor(service, ctx), note=note))
    return _guard(run)


@mcp.tool(annotations={**WRITES, "destructiveHint": True})
def unlink_decisions(ctx: Context, source_id: str, relation: Relation, target_id: str) -> dict[str, Any]:
    """Remove a relationship between two decisions."""
    def run():
        service = _service()
        return serialize.result(service.unlink(source_id, relation, target_id, actor=_actor(service, ctx)))
    return _guard(run)


@mcp.tool(annotations=WRITES)
def record_implementation(
    ctx: Context,
    id: str,
    commits: Annotated[list[str] | None, Field(description="Commit hashes that carry out the decision")] = None,
    pull_requests: list[str] | None = None,
    status: Literal["not_started", "in_progress", "implemented", "blocked"] | None = None,
    notes: str | None = None,
) -> dict[str, Any]:
    """Attach commits or pull requests to a decision, so each changed line can be traced back to it."""
    def run():
        service = _service()
        return serialize.result(service.implement(id, actor=_actor(service, ctx), commits=commits or [],
                                                  pull_requests=pull_requests or [], status=status, notes=notes))
    return _guard(run)


@mcp.tool(annotations=WRITES)
def comment_on_decision(ctx: Context, id: str, text: str) -> dict[str, Any]:
    """Add a remark to a decision's history, for example a concern or the result of a discussion."""
    def run():
        service = _service()
        return serialize.result(service.comment(id, actor=_actor(service, ctx), text=text))
    return _guard(run)


def main(argv: list[str] | None = None) -> None:
    parse_agent_id(argv)
    mcp.run(show_banner=False)


if __name__ == "__main__":
    main()
