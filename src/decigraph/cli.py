"""The decigraph command line: git-style commands over the Decision Service."""
from __future__ import annotations

import argparse
import dataclasses
import json
import os
import re
import sys
import webbrowser
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable

from pydantic import ValidationError

from decigraph import (__version__, doctor as doctor_module, merge_driver, meta_files, export, gitio, overlap, quorum as quorum_module,
                       serialize, trace)
from decigraph import importer
from decigraph import verify as verify_module
from decigraph.diagnose import describe_validation_error
from decigraph.identity import current_actor, explain_actor
from decigraph.repositories.errors import RepositoryError
from decigraph.review_policy import FAIL_LEVELS
from decigraph.schema import Alternative, Decision, DecisionQuery, Scope
from decigraph.service import DecisionService, ServiceError
from decigraph.service.policy import CONFIG_FILENAME

DIRECTORY = ".decisions"
RELATIONS = ("depends_on", "conflicts_with", "related_to")
LINK_RELATIONS = (*RELATIONS, "supersedes")      # supersedes: a proposed replacement onto an accepted decision only
STATUSES = ("proposed", "accepted", "rejected", "deprecated", "superseded")

_CONFIG_TEMPLATE = """# DeciGraph settings for this repository.

# May an AI agent accept a decision on its own? Its decisions stay flagged
# until a person confirms them.
allow_agent_accept: {allow_agent_accept}

# How many people must approve a proposal before it is accepted. (default: 1; written commented out unless you
# chose another number, so adding the key later never repeats it. Change a key by editing its line, never by
# appending a second copy: a key written twice is a policy_invalid error.)
required_approvals: {required_approvals}

# Optional settings are written commented out so that adding one later never repeats a key (a key written twice
# is a policy_invalid error). Remove the "# " to switch one on; the values shown are the defaults unless noted.

# Who may approve, reject, deprecate, confirm and supersede (their commit e-mail addresses).
# Not set: everyone may, so any e-mail address (one nobody has seen) counts as a person. Set this before you rely
# on the gate: `decigraph doctor --strict` lists it as missing. Decisions accepted before you set it keep standing.
# approvers: [asha@example.com, ben@example.com]

# May people approve their own proposals? (default: true; set false so a second person must approve)
# allow_self_approval: true

# Check that approvals come from the GitHub account they claim. Needs `identities` below
# and a GitHub repository and pull request given to `decigraph review` (the Action does this).
# verify_approvals: false

# Map each Git e-mail address to a GitHub login (needed by verify_approvals).
# identities:
#   dev@example.com: octocat

# Candidate conflicts: `decigraph review` compares each new decision with accepted ones that cover the same
# scope (heuristic = built-in word-level check, off = disabled). With required_triage every unresolved candidate
# is an error until the pair is linked (conflicts_with, supersedes, or a HUMAN's
# `decigraph link A related_to B -m "independent: why"`; an agent's related_to is ignored).
# Written by `decigraph init`; a repository set up earlier should add these two lines to opt in.
# candidate_check: heuristic     # the default; "off" disables the check
required_triage: true

# Per-path ownership: who may decide on decisions whose scope touches a path. `decigraph review`
# replays every approve/accept/reject/deprecate/supersede/confirm and re-scope against these rules.
# path_approvers:
#   - path: services/billing/**
#     approvers: [bill@example.com]
# component_paths:             # lets a component-only scope be judged by path
#   billing: [services/billing]
# lead_approvers: [lead@example.com]   # for scopes that cannot be placed under a path
"""
_IGNORE = meta_files.IGNORE_TEXT
# Records are compared byte for byte across machines; keep Git from rewriting their line endings.
_ATTRIBUTES = meta_files.ATTRIBUTES_BASE


class CliError(Exception):
    """A problem to report to the user without a traceback."""


# ------------------------------------------------------------------ helpers

def find_root(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()
    configured = os.environ.get("DECIGRAPH_ROOT") or os.environ.get("CLAUDE_PROJECT_DIR")
    start = Path(configured).expanduser() if configured else Path.cwd()
    return (gitio.repository_root(start) or start).resolve()


def open_service(args: argparse.Namespace) -> DecisionService:
    root = find_root(args.root)
    if not (root / DIRECTORY).is_dir():
        raise CliError(f"No decisions in {root} yet. Run: decigraph init")
    service = DecisionService(root)
    args._service = service
    return service


def when(value: str | datetime | None) -> str:
    if value is None:
        return ""
    moment = datetime.fromisoformat(value) if isinstance(value, str) else value
    return moment.strftime("%Y-%m-%d %H:%M")


def person(label: str | None) -> str:
    if not label:
        return "—"
    kind, _, identifier = label.partition(":")
    return f"{identifier} (agent)" if kind == "agent" else identifier or label


_LOCAL_READS = frozenset({"cmd_impact", "cmd_show", "cmd_why", "cmd_status", "cmd_list", "cmd_search"})


def emit(args: argparse.Namespace, data: Any, text: str) -> None:
    service = getattr(args, "_service", None)
    if service is not None and getattr(getattr(args, "handler", None), "__name__", "") in _LOCAL_READS:
        notes = service.tamper_warnings(getattr(args, "_warn_ids", None))
        for note in notes:
            print(f"warning: {note}", file=sys.stderr)
        if notes and args.json and isinstance(data, dict):
            data = {**data, "warnings": notes}
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    elif text:
        print(text)


def same_author(proposed_by: str | None, wanted: str) -> bool:
    """Match "agent:bot1" exactly, or just "bot1" / an e-mail address without the kind prefix."""
    if not proposed_by:
        return False
    have, want = proposed_by.lower(), wanted.strip().lower()
    return have == want or have.split(":", 1)[-1] == want


def decision_row(item: dict) -> str:
    flag = "  (agent, unconfirmed)" if item.get("needs_human_confirmation") else ""
    return f"{item['short_id']}  {item['status']:<10}  {item['title']}{flag}"


def report_result(args: argparse.Namespace, result, done: str, *, extra: dict | None = None,
                  extra_lines: list[str] | None = None) -> None:
    data = {**serialize.result(result), **(extra or {})}
    lines = [done if result.event is not None else "Nothing to change."]
    lines += [f"  {decision_row(item)}" for item in data["decisions"]]
    lines += extra_lines or []
    lines += [f"  warning: {warning['message']}" for warning in data["warnings"]]
    emit(args, data, "\n".join(lines))


def split_path_and_line(target: str) -> tuple[str, int | None]:
    path, separator, tail = target.rpartition(":")
    if separator and tail.isdigit() and path:
        return path, int(tail)
    return target, None


def build_scope(args: argparse.Namespace) -> Scope:
    return Scope(paths=args.path or [], components=args.component or [], tags=args.tag or [])


def parse_alternatives(values: list[str] | None) -> list[Alternative]:
    options = []
    for value in values or []:
        name, _, reason = value.partition("::")
        options.append(Alternative(name=name.strip(), rejected_reason=reason.strip()))
    return options


def decision_from_args(args: argparse.Namespace) -> Decision | list:
    if getattr(args, "from_json", None):
        text = sys.stdin.read() if args.from_json == "-" else Path(args.from_json).read_text(encoding="utf-8")
        payload = json.loads(text)
        if isinstance(payload, list):
            return payload
        if not isinstance(payload, dict):
            raise CliError("The JSON input must be one object (or a list of objects) with at least title and summary")
        return Decision.model_validate(payload)
    if not args.title or not args.summary:
        raise CliError("--title and --summary are required (or pass --from-json)")
    return Decision(
        title=args.title, summary=args.summary, context=args.context or "", rationale=args.rationale or "",
        alternatives=parse_alternatives(args.alternative), consequences=args.consequence or [],
        scope=build_scope(args), review_by=date.fromisoformat(args.review_by) if args.review_by else None,
    )


# ----------------------------------------------------------------- commands

def cmd_init(args: argparse.Namespace) -> None:
    root = find_root(args.root)
    base = root / DIRECTORY
    existed = base.is_dir()
    DecisionService(root)
    config = base / CONFIG_FILENAME
    if not config.exists():
        config.write_text(_CONFIG_TEMPLATE.format(
            allow_agent_accept="true" if args.allow_agent_accept else "false",
            required_approvals=args.required_approvals).replace(
                *(("\nrequired_approvals: 1\n", "\n# required_approvals: 1\n") if args.required_approvals == 1 else ("", ""))),
            encoding="utf-8", newline="\n")
    ignore = base / ".gitignore"
    if not ignore.exists():
        ignore.write_text(_IGNORE, encoding="utf-8", newline="\n")
    attributes = base / ".gitattributes"
    if not attributes.exists():
        attributes.write_text(_ATTRIBUTES, encoding="utf-8", newline="\n")
    installed = merge_driver.install(root, DIRECTORY)
    text = (f"{'Already set up' if existed else 'Created'}: {base}\n"
            "Next:\n"
            '  decigraph propose --title "..." --summary "..." --path src/area\n'
            "  git add .decisions && git commit -m \"Start recording decisions\"\n"
            "Commit .decisions/config.yaml and .decisions/.gitattributes in the FIRST commit (`git add .decisions` does; "
            "`decigraph commit` does too): the rules in force must be on record before the decisions they govern.\n\n"
            + doctor_module.CODEOWNERS_ADVICE)
    emit(args, {"root": str(root), "created": not existed}, text)


def cmd_doctor(args: argparse.Namespace) -> None:
    service = open_service(args)
    policy = service.policy()
    fixed = merge_driver.install(service.repository_root, DIRECTORY) if getattr(args, "fix", False) else []
    data = doctor_module.inspect(service.repository_root, policy.verify_approvals, policy, service._load()[0])
    data["fixed"] = fixed
    strict = bool(getattr(args, "strict", False))
    failures = doctor_module.strict_failures(data) if strict else []
    if strict:
        data["strict"] = True
        data["strict_failures"] = failures
        data["strict_per_clone"] = doctor_module.per_clone_failures(failures)
    text = doctor_module.to_text(data)
    emit(args, data, text + ("\n\nFixed:\n" + "\n".join(f"  - {item}" for item in fixed) if fixed else ""))
    if failures:
        raise SystemExit(1)


def cmd_merge_driver(args: argparse.Namespace) -> None:
    """Called by Git (see ``decigraph.merge_driver``): merge two versions of a decision or edge file.

    ``--install`` sets the driver up in this clone (idempotent): git config is per clone, so a fresh clone needs it.
    """
    if getattr(args, "install", False):
        root = find_root(args.root)
        if not (root / DIRECTORY).is_dir():
            raise CliError(f"No decisions in {root} yet. Run: decigraph init")
        done = merge_driver.install(root, DIRECTORY)
        emit(args, {"installed": done, "merge_driver": merge_driver.installed(root, DIRECTORY)},
             "\n".join(done) if done else "The merge driver is already installed in this clone.")
        return
    if not (args.base and args.ours and args.theirs and args.path):
        raise CliError("merge-driver takes BASE OURS THEIRS PATH (Git passes them), or --install to set it up in this clone")
    code = merge_driver.run(args.base, args.ours, args.theirs, args.path)
    if code:
        raise SystemExit(code)


def cmd_whoami(args: argparse.Namespace) -> None:
    actor = current_actor(find_root(args.root), agent_id=args.as_agent)
    why = explain_actor(actor, agent_id=args.as_agent)
    emit(args, {**actor.model_dump(mode="json"), "why": why}, f"{actor.label()}  {actor.display()}\n{why}")


def cmd_commit(args: argparse.Namespace) -> None:
    from decigraph import commit_helper
    service = open_service(args)
    try:
        data = commit_helper.run(service.repository_root, service.policy(), final_message=args.final_message,
                                 dry_run=args.dry_run, as_me=args.as_me, paths=args.path,
                                 allow_env_actor=args.allow_env_actor)
    except commit_helper.CommitRefused as error:
        raise CliError(str(error)) from None
    emit(args, data, commit_helper.to_text(data))


def cmd_propose(args: argparse.Namespace) -> None:
    service = open_service(args)
    actor = current_actor(service.repository_root, agent_id=args.as_agent)
    decision = decision_from_args(args)
    if isinstance(decision, list):
        links: list[tuple[str, str]] = []
        items, inferred = importer.with_inferred_scope(_decisions_from_payload(decision, "the JSON list", links),
                                                       service.repository_root)
        _report_bulk(args, service.propose_many(items, actor=actor, supersedes=links), inferred=inferred, imported=items)
        return
    result = service.propose(decision, actor=actor)
    # Information, not a block: the exit code stays 0 whatever is found.
    found = service.overlaps_for(result.decisions[0])
    lines = overlap.to_lines(found)
    if overlap.scope_less(result.decisions[0]):
        lines.append("Note: this decision has no path or component scope, so `decigraph why <path>` will not show it and "
                     "review matches it to other decisions by title words only; add --path or --component.")
    report_result(args, result, "Proposed.", extra=overlap.to_json(found), extra_lines=lines)


def _decisions_from_payload(items: list, where: str, links: list[tuple[str, str]] | None = None) -> list[Decision]:
    """The import entries as decisions; ``links`` (when given) collects their (superseding, superseded) references."""
    try:
        decisions, pairs = importer.parse_items(items, where)
    except ValueError as error:
        raise CliError(str(error)) from None
    if links is not None:
        links.extend(pairs)
    return decisions


def _report_bulk(args: argparse.Namespace, result, skipped: int = 0, notes: dict | None = None, inferred: int = 0,
                 imported: list[Decision] | None = None) -> None:
    count = len(result.decisions)
    data = {"proposed": count, "skipped": skipped, "ids": [item.id for item in result.decisions],
            "warnings": [{"code": w.code, "message": w.message} for w in result.warnings]}
    unscoped = [item for item in result.decisions if overlap.scope_less(item)]
    data["inferred_paths"] = inferred
    data["unscoped"] = [{"id": item.id, "title": item.title} for item in unscoped]
    text = f"Proposed {count} decision(s) as proposed (none accepted)." if count else "Nothing to import."
    if getattr(result, "edges", None):
        data["supersedes_links"] = len(result.edges)
        text += f" Recorded {len(result.edges)} supersedes link(s) from the legacy records."
    if notes:
        data["skipped_files"] = notes
        text += f"\n  skipped {len(notes)} file(s) that are not ADRs: " + ", ".join(
            f"{name} ({why})" for name, why in list(notes.items())[:5])
    if skipped:
        text += f" Skipped {skipped} that already existed."
    if inferred:
        text += f"\n  {inferred} decision(s) had no scope; the existing file or folder paths named in their text were used as the scope."
    if unscoped:
        text += (f"\n  warning: {len(unscoped)} imported decision(s) have no path or component scope, so `decigraph why <path>` "
                 "will not show them and review checks them against other decisions by title words only: "
                 + ", ".join(f"'{item.title}'" for item in unscoped[:10]) + (f" and {len(unscoped) - 10} more" if len(unscoped) > 10 else "")
                 + ". Add a scope with `decigraph amend <id> --path <path>`.")
    text += "".join(f"\n  warning: {w.message}" for w in result.warnings[:10])
    emit(args, data, text)


def cmd_import(args: argparse.Namespace) -> None:
    """Bulk importer: JSON files (list or object) and Markdown ADRs, or a folder of them; one lock, one event per
    decision, proposed only."""
    source = Path(args.source)
    if source.is_dir():
        files = importer.batch_files(source)
        if not files:
            raise CliError(f"No .json or .md files in {source}")
    elif source.is_file():
        files = [source]
    else:
        raise CliError(f"Not found: {source}")
    decisions: list[Decision] = []
    links: list[tuple[str, str]] = []
    notes: dict[str, str] = {}
    for path in files:
        try:
            payload, why = importer.read_file(path)
        except (OSError, ValueError) as error:
            kind = "Markdown" if path.suffix.lower() == ".md" else "JSON"
            raise CliError(f"{path}: cannot read {kind} ({error})") from None
        if why:
            notes[str(path.name)] = why
            continue
        decisions += _decisions_from_payload(payload, str(path), links)
    if not decisions and notes and source.is_file():
        raise CliError(f"{source}: {next(iter(notes.values()))}")
    service = open_service(args)
    actor = current_actor(service.repository_root, agent_id=args.as_agent)
    decisions, inferred = importer.with_inferred_scope(decisions, service.repository_root)
    result = service.propose_many(decisions, actor=actor, skip_existing=args.skip_existing, supersedes=links)
    _report_bulk(args, result, skipped=len(decisions) - len(result.decisions), notes=notes, inferred=inferred)


def cmd_list(args: argparse.Namespace) -> None:
    service = open_service(args)
    by = getattr(args, "by", None)
    # Fetch everything that matches, then cut: the notice needs the true total, and filtering by
    # author happens after the search.
    query = DecisionQuery(statuses=set(args.status) if args.status else None, tags=args.tag or [],
                          component=args.component, path=args.path, limit=1_000_000)
    matches = service.search(getattr(args, "text", None), query)
    if by:
        matches = [decision for decision in matches if same_author(decision.proposed_by, by)]
    total = len(matches)
    shown = matches if getattr(args, "all", False) else matches[:args.limit]
    found = [serialize.brief(decision) for decision in shown]
    truncated = len(shown) < total
    lines = [decision_row(item) for item in found] or ["No decisions match."]
    if truncated:
        lines.append(f"Showing {len(shown)} of {total} matching decisions; use --all (or a larger --limit) to see the rest.")
    emit(args, {"decisions": found, "total": total, "truncated": truncated}, "\n".join(lines))


def collapse_merge_lines(items: list[dict]) -> list[dict]:
    """``decigraph repair`` chains one ``merge`` event to each merged branch; show them as one history line per merge."""
    seen: set[tuple] = set()
    kept = []
    for item in items:
        if item["action"] == "merge":
            key = (tuple(item["decision_ids"][:1]), item["note"])
            if key in seen:
                continue
            seen.add(key)
        kept.append(item)
    return kept


def _approvals_needed(required: int, decision) -> int:
    """A proposal sent back by a guarded `correct` keeps its corrector's approval and needs a second person even
    when the project requires one."""
    return max(required, 2 if decision.approvals else 1)


def cmd_show(args: argparse.Namespace) -> None:
    service = open_service(args)
    decision = service.get(args.id)
    related = [serialize.related(item) for item in service.related(decision.id)]
    history = [serialize.event(item) for item in service.history(decision.id)]
    people = [serialize.participant(item) for item in service.participants(decision.id)]
    args._warn_ids = {decision.id, *(item["decision"]["id"] for item in related)}
    data = {"decision": serialize.full(decision), "related": related, "history": history, "people": people}
    needed = service.policy().required_approvals
    lines = [f"{decision.title}", f"{decision.id}  {decision.status}  revision {decision.revision}", "",
             decision.summary]
    for heading, body in (("Context", decision.context), ("Rationale", decision.rationale)):
        if body:
            lines += ["", f"{heading}:", f"  {body}"]
    if decision.alternatives:
        lines += ["", "Alternatives considered:"]
        lines += [f"  - {option.name}" + (f": {option.rejected_reason}" if option.rejected_reason else "")
                  for option in decision.alternatives]
    if decision.consequences:
        lines += ["", "Consequences:"] + [f"  - {item}" for item in decision.consequences]
    scope = decision.scope
    if scope.paths or scope.components or scope.tags:
        lines += ["", "Scope:"]
        lines += [f"  {name}: {', '.join(values)}" for name, values in
                  (("paths", scope.paths), ("components", scope.components), ("tags", scope.tags)) if values]
    lines += ["", "People:"]
    lines += [f"  {item['name'] or item['id']}{' (agent)' if item['kind'] == 'agent' else ''} — {', '.join(item['roles'])}"
              for item in people] or ["  —"]
    if decision.status == "proposed":
        needed = _approvals_needed(needed, decision)
        have = len(decision.approvals)
        lines.append(f"  approvals: {have} of {needed}" + (f" (needs {needed - have} more)" if needed > have else ""))
    if data["decision"].get("approval") and decision.approval.mode == "agent":
        lines.append(f"  confirmed by a person: {person(decision.approval.confirmed_by) if decision.approval.confirmed_by else 'not yet'}")
    if decision.review_by:
        lines.append(f"  review by: {decision.review_by.isoformat()}")
    if related:
        lines += ["", "Related:"]
        lines += [f"  {item['label'].replace('_', ' ')}: {item['decision']['title']} ({item['decision']['short_id']})"
                  for item in related]
    if decision.implementation.commits or decision.implementation.pull_requests:
        lines += ["", f"Implementation ({decision.implementation.status}):"]
        lines += [f"  commit {commit}" for commit in decision.implementation.commits]
        lines += [f"  pull request {number}" for number in decision.implementation.pull_requests]
    lines += ["", "History:"]
    lines += [f"  {when(item['at'])}  {item['action']:<10} {person(item['actor'])}"
              + (f"  — {item['note']}" if item["note"] else "") for item in collapse_merge_lines(history)]
    emit(args, data, "\n".join(lines))


def _single(name: str, done: str, call: Callable, reading=None) -> Callable[[argparse.Namespace], None]:
    def handler(args: argparse.Namespace) -> None:
        service = open_service(args)
        actor = current_actor(service.repository_root, agent_id=args.as_agent)
        result = call(service, args, actor)
        extra, lines = reading(service, result) if reading is not None else (None, None)
        report_result(args, result, done, extra=extra, extra_lines=lines)
    handler.__name__ = f"cmd_{name}"
    return handler


def _accepted_now(service) -> list:
    return service.accepted_rows()          # light rows: the listing reads id, title, status and scope only


def _retired_now(service) -> list:
    from decigraph import candidates
    rows = service.rows_with_status(candidates.RETIRED_STATUSES)
    skip = service.non_merit_rejections(row.id for row in rows if row.status == "rejected")    # a duplicate/withdrawn reject is no retired choice
    return [row for row in rows if row.id not in skip]


def _read_heading(*, recorded: bool) -> str:
    if recorded:
        return ("Read these now: your accept is ALREADY recorded (this run was not interactive, so the list could not come first). "
                "These accepted decisions cover the same scope or topic; if one clashes, `decigraph link <new> conflicts_with <old>`, "
                "supersede it, or deprecate the new decision:")
    return ("Read these before you accept (accepted decisions that cover the same scope or topic, and retired decisions it "
            "may bring back; if one clashes, answer n and use `decigraph link <new> conflicts_with <old>` or supersede it):")


def _coverage_for(service, decisions: list):
    from decigraph import candidates
    return candidates.covering_accepted(decisions, _accepted_now(service), retired=_retired_now(service))


def _read_before_signing(service, result) -> tuple[dict, list[str]]:
    """AD1: the other accepted decisions that cover the accepted decision's scope or topic (a person reads them; no wording check)."""
    from decigraph import candidates
    chosen = [d for d in result.decisions if d.status == "accepted"]
    entry = _coverage_for(service, chosen).get(chosen[0].id) if chosen else None
    data = {"read_before_signing": candidates.cover_json(entry) if entry else [],
            "read_before_signing_total": entry.total if entry else 0}
    if entry is None or not entry.covered_by:
        return data, []
    return data, [_read_heading(recorded=True), *candidates.cover_lines(entry)]


def _interactive(args: argparse.Namespace) -> bool:
    return not (args.json or getattr(args, "yes", False)) and sys.stdin.isatty() and sys.stdout.isatty()


def _screen_single_accept(args: argparse.Namespace, reference: str) -> None:
    """H77: a single accept gets the screen a bulk accept gets (the propose-time detector, so the two agree), and where a
    person is at the terminal the covering list comes BEFORE the accept is recorded."""
    from decigraph import candidates
    service = open_service(args)
    try:
        decision = service.get_light(reference)
    except Exception:
        return                      # the accept itself reports an unknown id
    if decision.status != "proposed":
        return
    found = service.overlaps_for(decision)
    relevant = {item.decision.id: item.decision for item in (*found.overlaps, *found.elsewhere) if item.decision.status == "accepted"}
    relevant.update({item.decision.id: item.decision for item in found.duplicates if item.decision.status == "accepted"})
    linked = {frozenset((e.source_id, e.target_id)) for e in service.edges.list_all()
              if decision.id in (e.source_id, e.target_id)}
    held = _clash_pairs([decision], list(relevant.values()), linked).get(decision.id)
    if held is not None and not args.include_conflicts:
        partner = held.partners[0]
        raise CliError(f"Not accepted: '{decision.title}' ({decision.short_id}) may conflict with accepted '{partner['title']}' "
                       f"({partner['short_id']}). If they conflict: `decigraph link {decision.short_id} conflicts_with "
                       f"{partner['short_id']}` or supersede it. If they are independent, a person who proposed neither links them "
                       f"with `decigraph link {decision.short_id} related_to {partner['short_id']} -m \"independent: why\"`. "
                       "To accept anyway add --include-conflicts.")
    if not _interactive(args):
        return
    entry = _coverage_for(service, [decision]).get(decision.id)
    if entry is not None and entry.covered_by:
        print("\n".join([_read_heading(recorded=False), *candidates.cover_lines(entry)]))
    try:
        answer = input(f"Record your accept of '{decision.title}'? [y/N] ")
    except EOFError:
        answer = ""
    if answer.strip().lower() not in ("y", "yes"):
        raise CliError("Not accepted (you answered no). Nothing was recorded.")


def _bulk_sign_off(name: str, done: str, call: Callable, reading=None) -> Callable[[argparse.Namespace], None]:
    """accept / approve: one id as before; several ids or a selector (H50) judge every decision on its own."""
    single = _single(name, done, call, reading)

    def handler(args: argparse.Namespace) -> None:
        ids = list(args.ids)
        by_rule = bool(args.all_ready or args.query or args.from_import or args.tag)
        if len(ids) == 1 and not by_rule:
            args.id = ids[0]
            if name == "accept":
                _screen_single_accept(args, ids[0])
            return single(args)
        if not ids and not by_rule:
            raise CliError(f"Give a decision id (or several), or choose some with --all-ready, --query TEXT, "
                           f"--from-import BATCH or --tag TAG: decigraph {name} --all-ready")
        if args.expected_revision is not None:
            raise CliError("--expected-revision names one decision's revision; use it with a single id")
        service = open_service(args)
        actor = current_actor(service.repository_root, agent_id=args.as_agent)
        chosen: list[str] = []
        if by_rule:
            if args.from_import:
                try:
                    wanted_ids, wanted_titles = importer.batch_references(args.from_import)
                except (OSError, ValueError) as error:
                    raise CliError(f"{args.from_import}: cannot read the import batch ({error})") from None
                titles = set(wanted_titles)
                found = [d for d in service.list(DecisionQuery(limit=1_000_000))
                         if d.id in set(wanted_ids) or d.title.strip() in titles]
            else:
                found = service.search(args.query, DecisionQuery(
                    statuses={"proposed"}, tags=args.tag or [], limit=1_000_000))
            if args.from_import and (args.query or args.tag):
                narrowed = {d.id for d in service.search(args.query, DecisionQuery(
                    statuses={"proposed"}, tags=args.tag or [], limit=1_000_000))}
                found = [d for d in found if d.id in narrowed]
            chosen = [d.id for d in found]
            if not chosen:
                raise CliError("No decisions matched the selection; nothing to " + name)
        held: list = []
        unchecked = 0
        if name == "accept" and chosen and not args.include_conflicts:
            held, unchecked = _hold_back_conflicts(service, [d for d in found if d.status == "proposed"],
                                                   include_legacy=args.include_legacy)
        held_ids = {item.reference for item in held}
        result = service.sign_off_many(
            name, [*ids, *(i for i in chosen if i not in held_ids)], actor=actor, note=args.note or "",
            skip_legacy=() if args.include_legacy else chosen)
        if held:
            result = dataclasses.replace(result, skipped=[*result.skipped, *held])
        _report_sign_off(args, result, unchecked=unchecked, service=service if name == "accept" else None)
    handler.__name__ = f"cmd_{name}"
    return handler


_UUID_IN_REASON = re.compile(r"dec_[0-9a-f]{32}")
_OTHER_DECISION = re.compile(r"'[^']*' \([^)]*\)")
_LINK_COMMAND = re.compile(r"decigraph link \S+ conflicts_with \S+")
SKIP_GROUPS_SHOWN = 8
CLASH_LINES_SHOWN = 10         # held conflict pairs the text summary names one by one (--json has every one)


def _reason_key(reason: str) -> str:
    """One key per kind of skip: ids, titles and short ids of the other decision do not split a group."""
    return _LINK_COMMAND.sub("decigraph link A conflicts_with B", _OTHER_DECISION.sub("<other>", _UUID_IN_REASON.sub("<id>", reason)))
CONFLICT_CHECK_MAX = 10_000   # above this many chosen decisions the conflict look-up is left to `decigraph review` (about 6 ms each)


def _clash_pairs(ready: list, accepted: list, linked: set) -> dict:
    """The screen a bulk accept and a single accept share: each proposal in ``ready`` as if accepted, against ``accepted`` (and
    each other), by the candidate check. Returns {proposal id: SkippedDecision naming both decisions}."""
    from decigraph import candidates
    from decigraph.service.results import SkippedDecision
    pretend = [d.model_copy(update={"status": "accepted"}) for d in ready]
    pool = {d.id: d for d in accepted}
    pool.update({d.id: d for d in pretend})
    held: dict[str, SkippedDecision] = {}
    for finding in candidates.heuristic_checker(pretend, list(pool.values()), linked):
        if finding.code not in (candidates.CONFLICT_CODE, candidates.DUPLICATE_CODE) or len(finding.decision_ids) != 2:
            continue
        new, other = finding.decision_ids
        if new in held:
            continue
        mine, theirs = pool[new], pool[other]
        where = "accepted" if theirs.id not in {d.id for d in ready} else "chosen in this same batch"
        held[new] = SkippedDecision(new, mine.title, (
            f"'{mine.title}' ({mine.short_id}) may conflict with '{theirs.title}' ({theirs.short_id}), which is {where}: "
            f"not accepted in bulk. Decide with `decigraph link {mine.short_id} conflicts_with {theirs.short_id}`, supersede it, "
            f"or `decigraph link {mine.short_id} related_to {theirs.short_id} -m \"independent: why\"`; or use --include-conflicts."),
            ({"id": theirs.id, "short_id": theirs.short_id, "title": theirs.title, "status": where},))
    return held


def _hold_back_conflicts(service, proposals: list, *, include_legacy: bool) -> tuple[list, int]:
    """H62: chosen proposals that the candidate check flags against an accepted decision (or each other), so a bulk
    accept does not sign off contradictions silently. Returns (skipped entries, number of decisions not checked)."""
    from decigraph import importer
    from decigraph.service.results import SkippedDecision
    ready = [d for d in proposals if include_legacy or importer.legacy_skip_reason(d) is None]
    if not ready:
        return [], 0
    if len(ready) > CONFLICT_CHECK_MAX:
        return [], len(ready)
    accepted = service.list(DecisionQuery(statuses={"accepted"}, limit=1_000_000))
    linked = {frozenset((e.source_id, e.target_id)) for e in service.edges.list_all()}
    held = _clash_pairs(ready, accepted, linked)
    return list(held.values()), 0


COVER_LISTED_DECISIONS = 8      # decisions whose covering decisions the text summary spells out (--json has every one)


def _report_sign_off(args: argparse.Namespace, result, unchecked: int = 0, service=None) -> None:
    from decigraph import candidates
    accepted = [d for d in result.decisions if d.status == "accepted"]
    waiting = [d for d in result.decisions if d.status != "accepted"]
    groups: dict[str, list] = {}
    for item in result.skipped:
        groups.setdefault(_reason_key(item.reason), []).append(item)
    data = {"action": result.action, "done": len(result.decisions), "accepted": len(accepted),
            "awaiting_more_approvals": len(waiting), "skipped": len(result.skipped),
            "ids": [d.id for d in result.decisions],
            "decisions": [{"id": d.id, "title": d.title} for d in result.decisions],
            "skipped_decisions": [{"id": item.reference, "title": item.title, "reason": item.reason,
                                   **({"partners": list(item.partners)} if item.partners else {})}
                                  for item in result.skipped],
            "warnings": [{"code": w.code, "message": w.message} for w in result.warnings
                         if w.code != "awaiting_approvals"]}
    verb = "Accepted" if result.action == "accept" else "Recorded your approval on"
    lines = [f"{verb} {len(result.decisions)} decision(s) in one step (one journal event each)."
             if result.decisions else f"Nothing was {'accepted' if result.action == 'accept' else 'approved'}."]
    unscoped = [d for d in accepted if overlap.scope_less(d)]
    data["accepted_without_scope"] = len(unscoped)
    if unscoped:
        lines.append(f"  {len(unscoped)} of the {len(accepted)} accepted decision(s) have no path or component scope: "
                     "`decigraph why <path>` will not show them and review checks them against other decisions by title words "
                     "only. Add a scope with `decigraph amend <id> --path <path>`.")
    if waiting:
        lines.append(f"  {len(waiting)} of them stay proposed until enough approvals are in "
                     f"({len(accepted)} became accepted).")
    clashing = [item for item in result.skipped if item.partners]
    if clashing:
        # H77: name BOTH decisions of every held pair (the first CLASH_LINES_SHOWN here, every one with --json)
        lines.append(f"Held back {len(clashing)} that may conflict with another decision (--json names every pair):")
        for item in clashing[:CLASH_LINES_SHOWN]:
            partner = item.partners[0]
            lines.append(f"  '{item.title}' ({item.reference[:12]}) may conflict with '{partner['title']}' ({partner['short_id']}, {partner['status']})")
        if len(clashing) > CLASH_LINES_SHOWN:
            lines.append(f"  ... and {len(clashing) - CLASH_LINES_SHOWN} more held pairs")
        first = clashing[0]
        lines.append(f"  Decide each, for example `decigraph link {first.reference[:12]} conflicts_with {first.partners[0]['short_id']}`, "
                     "supersede, or a related_to link with \"independent: why\" by a person who proposed neither; or accept with "
                     "--include-conflicts.")
        groups = {}
        for item in result.skipped:
            if not item.partners:
                groups.setdefault(_reason_key(item.reason), []).append(item)
    if groups:
        lines.append(f"Skipped {sum(len(items) for items in groups.values())} (each judged on its own; the rest went through):")
        ordered = sorted(groups.items(), key=lambda pair: -len(pair[1]))
        for reason, items in ordered[:SKIP_GROUPS_SHOWN]:
            reason = reason.replace("<other>", "another decision").replace("<id>", "its id")
            sample = ", ".join(f"{item.title or item.reference} ({item.reference[:12]})" for item in items[:3])
            lines.append(f"  {len(items)} x {reason}" + (f"\n      e.g. {sample}" if sample else ""))
        if len(ordered) > SKIP_GROUPS_SHOWN:
            lines.append(f"  ... and {sum(len(items) for _, items in ordered[SKIP_GROUPS_SHOWN:])} more skipped decisions "
                         f"in {len(ordered) - SKIP_GROUPS_SHOWN} other groups (`--json` lists every one with its reason)")
    if unchecked:
        data["not_checked_for_conflicts"] = unchecked
        lines.append(f"Not checked for conflicts: {unchecked} decisions (more than {CONFLICT_CHECK_MAX} chosen at once). "
                     f"Accept them in batches of at most {CONFLICT_CHECK_MAX} so each batch is checked (for example "
                     "`decigraph accept --query TEXT` or `decigraph accept --tag TAG` for part of them), or run "
                     "`decigraph review`, which lists the candidate conflicts among them.")
    covered = []
    if service is not None and accepted:
        entries = candidates.covering_accepted(accepted, _accepted_now(service), retired=_retired_now(service))
        covered = [entries[d.id] for d in accepted if entries[d.id].covered_by]
        data["read_before_signing"] = [{"id": e.decision.id, "title": e.decision.title, "total": e.total,
                                        "covering": candidates.cover_json(e)} for e in covered]
    if covered:
        lines.append("Read these now: the accepts above are ALREADY recorded (a bulk accept cannot stop to ask). Accepted decisions that "
                     "cover the same scope or topic as the ones you just accepted, and retired decisions they may bring back:")
        for entry in covered[:COVER_LISTED_DECISIONS]:
            lines.append(f"  {entry.decision.short_id}  {entry.decision.title}")
            lines += candidates.cover_lines(entry, "    ")
        if len(covered) > COVER_LISTED_DECISIONS:
            lines.append(f"  ... and {len(covered) - COVER_LISTED_DECISIONS} more accepted decisions have covering decisions (--json lists them all)")
    emit(args, data, "\n".join(lines))
    if not result.decisions and result.skipped:
        raise SystemExit(1)


cmd_accept = _bulk_sign_off("accept", "Recorded.", lambda s, a, actor: s.accept(a.id, actor=actor, note=a.note or "", expected_revision=a.expected_revision),
                            _read_before_signing)
cmd_approve = _bulk_sign_off("approve", "Approval recorded.", lambda s, a, actor: s.approve(a.id, actor=actor, note=a.note or "", expected_revision=a.expected_revision))
def _need_reason(args: argparse.Namespace, verb: str) -> str:
    """H54: a missing --reason is a decigraph message, not an argparse usage error."""
    reason = getattr(args, "reason", None)
    if not isinstance(reason, str) or not reason.strip():
        raise CliError(f'--reason "why" is required to {verb} a decision (for example: decigraph {verb} <id> --reason "typo"; '
                       "--note and -m are the same flag)")
    return reason


def _retire_reason(args: argparse.Namespace, verb: str, service) -> str:
    """The reason (event note) of reject/deprecate. ``reject --duplicate-of ID`` / ``--withdrawn`` records the class in the note
    (``[class: duplicate]`` / ``[class: withdrawn]``; the free text after it stays yours): such a rejection is no decision against the
    idea, so a later proposal of it does not count as reviving a retired choice. Without a flag the class is ``merits``."""
    duplicate, withdrawn = getattr(args, "duplicate_of", None), getattr(args, "withdrawn", False)
    if verb != "reject" or not (duplicate or withdrawn):
        return _need_reason(args, verb)
    if duplicate and withdrawn:
        raise CliError("Give only one of --duplicate-of and --withdrawn (a rejection has one class).")
    reason = (getattr(args, "reason", None) or "").strip()
    if duplicate:
        try:
            twin = service.get_light(duplicate)
        except ServiceError as error:
            raise CliError(f"--duplicate-of {duplicate}: {error} (not found; name the decision this one repeats)") from None
        if args.ids and any(twin.id == getattr(service.get_light(ref), "id", None) for ref in args.ids):
            raise CliError("--duplicate-of cannot name the decision itself; name the one it repeats.")
        return f"[class: duplicate] duplicate of {twin.id}" + (f": {reason}" if reason else "")
    return "[class: withdrawn] withdrawn by its proposer" + (f": {reason}" if reason else "")


def _bulk_retire(name: str, done: str, call: Callable, chosen_status: str) -> Callable[[argparse.Namespace], None]:
    """reject / deprecate: one id as before; several ids, or --query / --tag / --from-import, judge every decision on its own
    (a rule chooses proposals for reject and accepted decisions for deprecate)."""
    single = _single(name, done, call)

    def handler(args: argparse.Namespace) -> None:
        ids = list(args.ids)
        by_rule = bool(args.query or args.from_import or args.tag)
        if len(ids) == 1 and not by_rule and not args.dry_run:
            args.id = ids[0]
            if name == "accept":
                _screen_single_accept(args, ids[0])
            return single(args)
        if not ids and not by_rule:
            raise CliError(f"Give a decision id (or several), or choose some with --query TEXT, --from-import BATCH or "
                           f'--tag TAG: decigraph {name} --tag legacy-status:rejected --reason "why"')
        if args.expected_revision is not None:
            raise CliError("--expected-revision names one decision's revision; use it with a single id")
        service = open_service(args)
        reason = "" if args.dry_run else _retire_reason(args, name, service)      # a preview writes nothing, so it needs no reason
        actor = current_actor(service.repository_root, agent_id=args.as_agent)
        chosen: list[str] = []
        if by_rule:
            # A tag or an import batch names a known set (legacy Deprecated/Superseded ADRs arrive as proposals), so
            # deprecate may retire proposed and rejected ones too; a loose --query only ever reaches accepted ones.
            chosen_states = ({"accepted", "proposed", "rejected"}
                             if name == "deprecate" and (args.tag or args.from_import) else {chosen_status})
            wanted = DecisionQuery(statuses=chosen_states, tags=args.tag or [], limit=1_000_000)
            if args.from_import:
                try:
                    wanted_ids, wanted_titles = importer.batch_references(args.from_import)
                except (OSError, ValueError) as error:
                    raise CliError(f"{args.from_import}: cannot read the import batch ({error})") from None
                titles, known = set(wanted_titles), set(wanted_ids)
                found = [d for d in service.list(DecisionQuery(statuses=chosen_states, limit=1_000_000))
                         if d.id in known or d.title.strip() in titles]
                if args.query or args.tag:
                    narrowed = {d.id for d in service.search(args.query, wanted)}
                    found = [d for d in found if d.id in narrowed]
            else:
                found = service.search(args.query, wanted)
            chosen = [d.id for d in found]
            if not chosen and not ids:
                raise CliError(f"No decisions matched the selection; nothing to {name}")
        if by_rule or args.dry_run:
            listed = list(found) if by_rule else []
            for reference in ids:
                try:
                    listed.append(service.get(reference))
                except ServiceError as error:
                    raise CliError(str(error)) from None
            _confirm_retire(args, name, listed)
        _report_retire(args, service.retire_many(name, [*ids, *chosen], actor=actor, reason=reason))
    handler.__name__ = f"cmd_{name}"
    return handler


_RETIRE_LIST_CAP = 25


def _title_lines(decisions, cap: int = _RETIRE_LIST_CAP) -> list[str]:
    lines = [f"  {d.title} ({d.id[:12]})" for d in decisions[:cap]]
    if len(decisions) > cap:
        lines.append(f"  ... and {len(decisions) - cap} more (--json lists every one)")
    return lines


def _confirm_retire(args: argparse.Namespace, name: str, found: list) -> None:
    """--query is a loose word match: beyond 3 hits show the titles and ask for --yes (or stop at --dry-run)."""
    verb = "reject" if name == "reject" else "deprecate"
    if args.dry_run:
        emit(args, {"action": name, "dry_run": True, "would": len(found),
                    "decisions": [{"id": d.id, "title": d.title} for d in found]},
             f"Would {verb} {len(found)} decision(s); nothing was written:\n" + "\n".join(_title_lines(found)))
        raise SystemExit(0)
    if not (args.query and len(found) > 3) or args.yes:
        return
    quoted = args.query.replace('"', '\\"')
    command = f'decigraph {name} --query "{quoted}" --reason "..." --yes'
    message = (f"--query {args.query!r} matches {len(found)} decisions (a loose word match, and {verb} cannot be undone). "
               f"Nothing was changed:\n" + "\n".join(_title_lines(found)) +
               f"\nCheck the list, then run: {command}\nOr add --dry-run to see this list without changing anything; "
               f"or name the decisions by id.")
    if sys.stdin.isatty() and sys.stdout.isatty():
        print(message)
        if input(f"{verb.capitalize()} all {len(found)}? [y/N] ").strip().lower() in ("y", "yes"):
            return
        raise SystemExit(1)
    raise CliError(message)


def _report_retire(args: argparse.Namespace, result) -> None:
    groups: dict[str, list] = {}
    for item in result.skipped:
        groups.setdefault(_UUID_IN_REASON.sub("<id>", item.reason), []).append(item)
    data = {"action": result.action, "done": len(result.decisions), "skipped": len(result.skipped),
            "ids": [d.id for d in result.decisions],
            "decisions": [{"id": d.id, "title": d.title} for d in result.decisions],
            "skipped_decisions": [{"id": item.reference, "title": item.title, "reason": item.reason}
                                  for item in result.skipped]}
    verb = "Rejected" if result.action == "reject" else "Deprecated"
    lines = [f"{verb} {len(result.decisions)} decision(s) in one step (one journal event each)."
             if result.decisions else f"Nothing was {verb.lower()}."]
    lines.extend(_title_lines(list(result.decisions)))
    if result.skipped:
        lines.append(f"Skipped {len(result.skipped)} (each judged on its own; the rest went through):")
        for reason, items in sorted(groups.items(), key=lambda pair: -len(pair[1])):
            sample = ", ".join(f"{item.title or item.reference} ({item.reference[:12]})" for item in items[:3])
            lines.append(f"  {len(items)} x {reason}" + (f"\n      e.g. {sample}" if sample else ""))
    emit(args, data, "\n".join(lines))
    if not result.decisions and result.skipped:
        raise SystemExit(1)


cmd_reject = _bulk_retire("reject", "Rejected.", lambda s, a, actor: s.reject(a.id, actor=actor, reason=_retire_reason(a, "reject", s), expected_revision=a.expected_revision), "proposed")
cmd_deprecate = _bulk_retire("deprecate", "Deprecated.", lambda s, a, actor: s.deprecate(a.id, actor=actor, reason=_need_reason(a, "deprecate"), expected_revision=a.expected_revision), "accepted")
cmd_comment = _single("comment", "Comment added.", lambda s, a, actor: s.comment(a.id, actor=actor, text=a.message))
def cmd_link(args: argparse.Namespace) -> None:
    service = open_service(args)
    actor = current_actor(service.repository_root, agent_id=args.as_agent)
    result = service.link(args.source, args.relation, args.target, actor=actor, note=args.note or "")
    # H25: never say "Linked." when review will ignore the link as a triage waiver.
    ignored = any(item.code == "waiver_not_counted" for item in result.warnings)
    report_result(args, result, "Link recorded, but it does NOT count as a triage waiver." if ignored else "Linked.")
def cmd_triage(args: argparse.Namespace) -> None:
    """H41: one journaled bulk waiver of every candidate-conflict pair among the chosen decisions."""
    service = open_service(args)
    actor = current_actor(service.repository_root, agent_id=args.as_agent)
    chosen = [bool(args.from_import), bool(args.all_pairs_in), bool(args.query), bool(args.ids)]
    if sum(chosen) != 1:
        raise CliError("Choose exactly one of --from-import BATCH, --all-pairs-in FILE, --query TEXT or --ids ID [ID ...]")
    everything = service.list(DecisionQuery(statuses={"proposed", "accepted"}, limit=1_000_000))
    if args.from_import:
        try:
            ids, titles = importer.batch_references(args.from_import)
        except (OSError, ValueError) as error:
            raise CliError(f"{args.from_import}: cannot read the import batch ({error})") from None
        wanted, wanted_titles = set(ids), {title for title in titles}
        selected = [d for d in everything if d.id in wanted or d.title.strip() in wanted_titles]
    elif args.ids:
        selected = [service.get(reference) for reference in args.ids]
    elif args.all_pairs_in:
        try:
            text = Path(args.all_pairs_in).read_text(encoding="utf-8")
        except OSError as error:
            raise CliError(f"{args.all_pairs_in}: {error}") from None
        try:
            payload = json.loads(text)
            references = [str(item) for item in payload] if isinstance(payload, list) else [str(payload)]
        except ValueError:
            references = [line.strip() for line in text.splitlines() if line.strip() and not line.startswith("#")]
        selected = [service.get(reference) for reference in references]
    else:
        selected = [d for d in service.search(args.query, DecisionQuery(statuses={"proposed", "accepted"}, limit=1_000_000))]
    if not selected:
        raise CliError("No decisions matched; nothing to waive")
    result = service.waive_candidate_pairs([d.id for d in selected], actor=actor, note=args.message, around=args.around)
    count = len(result.edges)
    data = {"waived_pairs": count, "decisions": len(selected), "event": result.event.event_id if result.event else None,
            "warnings": [{"code": w.code, "message": w.message} for w in result.warnings]}
    text = (f"Waived triage for {count} candidate pair(s) among {len(selected)} decision(s) in one journaled event."
            " New pairs that appear later still need triage." if count else "Nothing waived.")
    text += "".join(f"\n  warning: {w.message}" for w in result.warnings)
    emit(args, data, text)


cmd_unlink = _single("unlink", "Unlinked.", lambda s, a, actor: s.unlink(a.source, a.relation, a.target, actor=actor, reason=a.reason or ""))
_HEX_COMMIT = re.compile(r"[0-9a-fA-F]{4,64}")


def _resolve_commits(root: Path, values: list[str]) -> list[str]:
    """`--commit HEAD` means a different commit tomorrow: a symbolic ref is stored as the SHA it names today.
    A hex id is kept as given (it may name a commit this clone does not have yet); anything else must resolve."""
    resolved = []
    for value in values:
        text = value.strip()
        if not text or _HEX_COMMIT.fullmatch(text):
            resolved.append(text)
            continue
        try:
            resolved.append(gitio.run(root, "rev-parse", "--verify", "--end-of-options", f"{text}^{{commit}}").strip())
        except gitio.GitError:
            raise CliError(f"--commit {text!r} is not a commit this clone knows. Give a commit id (a branch or HEAD is stored as the "
                           "commit it points to today).") from None
    return resolved


cmd_implement = _single("implement", "Implementation recorded.", lambda s, a, actor: s.implement(
    a.id, actor=actor, commits=_resolve_commits(s.repository_root, a.commit or []), pull_requests=a.pr or [],
    status=a.status, notes=a.notes))


def cmd_confirm(args: argparse.Namespace) -> None:
    service = open_service(args)
    actor = current_actor(service.repository_root, agent_id=args.as_agent)
    targets = list(args.ids)
    if args.all:
        decisions, _ = service._load()
        targets = [decision.id for decision in decisions if serialize.brief(decision)["needs_human_confirmation"]]
    if not targets:
        raise CliError("Nothing to confirm" if args.all else "Give one or more decision IDs, or --all")
    results = [service.confirm(target, actor=actor) for target in targets]
    data = {"action": "confirm", "changed": True,
            "decisions": [item for result in results for item in serialize.result(result)["decisions"]], "warnings": []}
    emit(args, data, "\n".join([f"Confirmed {len(results)} decision{'s' * (len(results) != 1)}."]
                               + [f"  {decision_row(item)}" for item in data["decisions"]]))


def cmd_supersede(args: argparse.Namespace) -> None:
    service = open_service(args)
    actor = current_actor(service.repository_root, agent_id=args.as_agent)
    replacement = getattr(args, "with") or decision_from_args(args)
    result = service.supersede(args.id, replacement, actor=actor, note=args.note or "")
    report_result(args, result, "Superseded.")


def cmd_amend(args: argparse.Namespace) -> None:
    service = open_service(args)
    actor = current_actor(service.repository_root, agent_id=args.as_agent)
    fields: dict[str, Any] = {name: getattr(args, name) for name in ("title", "summary", "context", "rationale")
                              if getattr(args, name) is not None}
    if args.alternative is not None:
        fields["alternatives"] = [option.model_dump() for option in parse_alternatives(args.alternative)]
    if args.consequence is not None:
        fields["consequences"] = args.consequence
    if args.formalization is not None:
        from decigraph.formal_io import parse_formalization, read_snapshot_bytes
        fields["formalization"] = parse_formalization(read_snapshot_bytes(args.formalization))
    elif args.clear_formalization:
        fields["formalization"] = None
    extra: dict[str, Any] = {}
    extra_lines: list[str] = []
    if args.path is not None or args.add_path or args.component is not None or args.tag is not None:
        current = service.get(args.id).scope
        # --path replaces the whole list; --add-path appends to it (or to what --path gave).
        base = current.paths if args.path is None else args.path
        paths = list(dict.fromkeys([*base, *(args.add_path or [])]))
        fields["scope"] = Scope(paths=paths, components=current.components if args.component is None else args.component,
                                tags=current.tags if args.tag is None else args.tag)
        if paths != current.paths:
            extra["scope_change"] = {"old": current.paths, "new": paths}
            extra_lines.append(f"  scope paths: {', '.join(current.paths) or '(none)'} -> {', '.join(paths) or '(none)'}"
                               + ("" if args.add_path else "  (--path replaces the scope; --add-path appends)"))
    if args.review_by is not None:
        fields["review_by"] = date.fromisoformat(args.review_by) if args.review_by else None
    if not fields:
        raise CliError("Nothing to amend: pass at least one field to change")
    seen = service.get(args.id).revision          # read before the lock is taken
    result = service.amend(args.id, actor=actor, note=args.note or "", expected_revision=args.expected_revision,
                           **fields)
    extra["overwrote"] = None
    if result.event is not None:
        acted_on = result.decisions[0].revision - 1
        extra_lines.append(f"  revision {result.decisions[0].revision}")
        if acted_on != seen:
            writer = next((item.actor.label() for item in reversed(service.history(args.id))
                           if any(c.after_revision == acted_on and c.record_id == result.decisions[0].id
                                  for c in item.changes)), "unknown")
            extra["overwrote"] = {"revision": acted_on, "by": writer}
            print(f"note: overwrote revision {acted_on} written by {writer}", file=sys.stderr)
    report_result(args, result, "Amended.", extra=extra, extra_lines=extra_lines)


def cmd_correct(args: argparse.Namespace) -> None:
    service = open_service(args)
    actor = current_actor(service.repository_root, agent_id=args.as_agent)
    _need_reason(args, "correct")
    names, values = list(args.field or []), list(args.value or [])
    if len(names) != len(values):
        raise CliError("Give one --value for every --field (for example: --field summary --value 'the fixed text')")
    fields = dict(zip(names, values))
    for name in ("title", "summary", "rationale", "context"):
        if getattr(args, name) is not None:
            fields[name] = getattr(args, name)
    if not fields:
        raise CliError("Nothing to correct: pass --field NAME --value TEXT (NAME is title, summary, rationale or context)")
    result = service.correct(args.id, actor=actor, reason=args.reason, expected_revision=args.expected_revision, **fields)
    report_result(args, result, "Corrected.")


def cmd_log(args: argparse.Namespace) -> None:
    service = open_service(args)
    events = service.history(args.id) if args.id else service.journal.list_all()
    decisions, _ = service._load()
    titles = {decision.id: decision.title for decision in decisions}
    items = [serialize.event(item) for item in events][-args.limit:]
    lines = []
    for item in reversed(collapse_merge_lines(items)):
        about = ", ".join(titles.get(identifier, identifier[:12]) for identifier in item["decision_ids"][:2])
        lines.append(f"{when(item['at'])}  {item['action']:<10} {person(item['actor']):<32} {about}"
                     + (f"  — {item['note']}" if item["note"] else ""))
    emit(args, {"events": items}, "\n".join(lines) or "No history yet.")


def cmd_who(args: argparse.Namespace) -> None:
    service = open_service(args)
    people = [serialize.participant(item) for item in service.participants(args.id)]
    lines = [f"{item['name'] or item['id']:<32} {'agent' if item['kind'] == 'agent' else 'person':<7} "
             f"{', '.join(item['roles'])}  ({when(item['first_at'])})" for item in people]
    emit(args, {"people": people}, "\n".join(lines) or "Nobody yet.")


def cmd_why(args: argparse.Namespace) -> None:
    service = open_service(args)
    path, line = split_path_and_line(args.target)
    found = trace.trace_file(service, path)
    if line is None:
        data = serialize.file_trace(found)
        lines = [found.path]
        if not found.tracked:
            lines.append("  (not committed yet, so only path-level decisions are known)")
        lines.append("  Decisions covering this file:")
        lines += [f"    {decision_row(item)}  [{item['matched']}]" for item in data["file_decisions"]] or ["    none"]
        if data["segments"]:
            lines.append("  Decisions behind specific lines:")
            for item in data["segments"]:
                span = f"{item['start']}" if item["start"] == item["end"] else f"{item['start']}-{item['end']}"
                names = "; ".join(d["title"] for d in item["decisions"]) or ", ".join(item["unresolved"])
                lines.append(f"    lines {span:<9} {(item['commit'] or 'uncommitted')[:8]}  {names}")
        emit(args, data, "\n".join(lines))
        return
    data = serialize.line_trace(found, line)
    lines = [f"{found.path}:{line}"]
    commit = data["commit"]
    if commit and commit["commit"]:
        lines.append(f"  Last changed by {commit['commit'][:8]} ({commit['author']}, {when(commit['date'])}): {commit['summary']}")
    elif commit:
        lines.append("  This line is not committed yet.")
    lines.append("  Decisions behind this line:")
    lines += [f"    {decision_row(item)}" for item in data["line_decisions"]] or ["    none recorded on the commit"]
    lines.append("  Decisions covering this file:")
    lines += [f"    {decision_row(item)}  [{item['matched']}]" for item in data["file_decisions"]] or ["    none"]
    emit(args, data, "\n".join(lines))


ISSUE_CAP = 10     # lines per finding code in text output; --json always has every issue


def capped_lines(entries: list[tuple[str, str]], cap: int = ISSUE_CAP) -> list[str]:
    """(code, line) pairs as lines: the first ``cap`` of each code, then one "N more" line for the rest of that code."""
    seen: dict[str, int] = {}
    out: list[str] = []
    total: dict[str, int] = {}
    for code, _ in entries:
        total[code] = total.get(code, 0) + 1
    for code, line in entries:
        seen[code] = seen.get(code, 0) + 1
        if seen[code] <= cap:
            out.append(line)
        elif seen[code] == cap + 1:
            out.append(f"{'':<8} {code}: ... and {total[code] - cap} more (use --json for all of them)")
    return out


def cmd_validate(args: argparse.Namespace) -> None:
    from decigraph import review as review_module
    service = open_service(args)
    report = service.validate(check_files=True)
    from decigraph.graph.merge import MergeAnalyzer
    findings = MergeAnalyzer().analyze(*service._load(), overlaps=bool(args.overlaps)).findings
    conflicts = [item for item in findings if item.code == "accepted_decisions_conflict"]
    overlaps = [item for item in findings if item.code == "accepted_scope_overlap"]
    from decigraph.graph.validation import ValidationIssue
    config_warnings = [ValidationIssue(code, "warning", text) for code, text in service.policy().diagnostics()]
    from decigraph import reachability
    stuck = [ValidationIssue("quorum_unreachable", "warning", text.partition(": ")[2])
             for text in reachability.policy_problems(service.policy())]
    stuck += [ValidationIssue("quorum_unreachable", "warning", text, (decision.id,))
              for decision, text in reachability.decision_problems(service.policy(), service._load()[0])]
    shown = [*report.issues, *conflicts, *config_warnings, *stuck, *(overlaps if args.overlaps else [])]
    state = review_module.worktree_state(service.repository_root, DIRECTORY)
    from decigraph import approval_evidence, merge_driver
    from decigraph.merge_evidence import MergeEvidence
    lookup = approval_evidence.snapshot_lookup(service.repository_root, DIRECTORY, states=(state,))
    integrity = verify_module.verify_history(
        state.hashed_events(), state.decision_hashes,
        {identifier: item.title for identifier, item in state.decisions.items()}, state.unreadable, sorted(state.stray),
        service.policy().clock_skew,
        statuses={identifier: getattr(item.status, "value", item.status) for identifier, item in state.decisions.items()},
        merge_parents=merge_driver.unrepaired_parents(service.base_dir, state.decision_hashes),
        evidence=MergeEvidence(lookup, service.policy().required_approvals,
                               historical_policy=lambda: quorum_module.policy_history(service.repository_root, DIRECTORY)))
    quorum = quorum_module.check_accepted(state.decisions, state.events, service.policy(),
                                          required_at=quorum_module.required_history(service.repository_root, DIRECTORY),
                                          policy_at=quorum_module.policy_history(
                                              service.repository_root, DIRECTORY, defaults_before_first=True),
                                          approval_lookup=lookup)
    integrity.issues.extend(quorum.issues)
    integrity.issues.extend(verify_module.edge_issues(
        state.edges, state.edge_hashes, state.hashed_events(),
        {identifier: item.title for identifier, item in state.decisions.items()}))
    integrity.issues.extend(review_module.replay_issues(service.repository_root, DIRECTORY, state, service.policy()))
    # One tally over everything printed, integrity and quorum errors included.
    levels = [item.severity for item in shown] + [issue.level for issue in integrity.issues]
    tally = {level: levels.count(level) for level in ("error", "warning", "info")}
    counts = {"errors": tally["error"], "warnings": tally["warning"], "notes": tally["info"]}
    data = {"valid": report.is_valid and integrity.ok, "issues": [serialize.issue(item) for item in shown],
            "counts": counts, "verify": integrity.to_dict(),
            "quorum": {"checked": quorum.checked, "unverified": quorum.unverified, "unconfirmed": quorum.unconfirmed,
                          "grandfathered": quorum.grandfathered}}
    lines = capped_lines([(item.code, f"{item.severity:<8} {item.code}: {item.message}") for item in shown])
    lines += capped_lines([(issue.code, f"{issue.level:<8} {issue.code}: {issue.message}") for issue in integrity.issues])
    lines.append("The decision graph is valid." if report.is_valid and integrity.ok else "The decision graph has errors.")
    lines.append(integrity.summary())
    lines.append(quorum.summary())
    lines.append(f"{counts['errors']} error{'s' * (counts['errors'] != 1)}, "
                 f"{counts['warnings']} warning{'s' * (counts['warnings'] != 1)}, "
                 f"{counts['notes']} note{'s' * (counts['notes'] != 1)}")
    emit(args, data, "\n".join(lines))
    if not report.is_valid or not integrity.ok or (args.strict and any(item.severity != "info" for item in shown)):
        raise SystemExit(1)


def cmd_verify(args: argparse.Namespace) -> None:
    from decigraph import review as review_module
    root = find_root(args.root)
    if not (root / DIRECTORY).is_dir():
        raise CliError(f"No decisions in {root} yet. Run: decigraph init")
    result = review_module.verify_worktree(root, DIRECTORY)
    lines = [f"{issue.level:<8} {issue.code}: {issue.message}" for issue in result.issues] + [result.summary()]
    emit(args, result.to_dict(), "\n".join(lines))
    if not result.ok:
        raise SystemExit(1)


def cmd_verify_constraints(args: argparse.Namespace) -> None:
    from decigraph.formal_io import read_snapshot_bytes, result_exit_code
    from decigraph.formal_worker import run_isolated
    if args.ref is not None:
        from decigraph.formal_scenarios import verify_repository
        result = verify_repository(find_root(args.root), args.ref, directory=DIRECTORY,
                                   decision_id=args.decision, timeout_ms=args.timeout_ms)
    else:
        result = run_isolated("verify", read_snapshot_bytes(args.snapshot),
                              decision_id=args.decision, timeout_ms=args.timeout_ms)
    emit(args, result, json.dumps(result, indent=2))
    raise SystemExit(result_exit_code(result))


def cmd_simulate_constraints(args: argparse.Namespace) -> None:
    from decigraph.formal_io import read_snapshot_bytes, result_exit_code
    from decigraph.formal_worker import run_isolated
    if args.ref is not None:
        from decigraph.formal_scenarios import simulate_repository
        from decigraph.formal_io import parse_formalization
        if args.proposal is not None or args.decision is None:
            raise CliError("--ref requires --decision and cannot use --proposal")
        formalization = (parse_formalization(read_snapshot_bytes(args.formalization))
                         if args.formalization is not None else None)
        result = simulate_repository(find_root(args.root), args.ref, args.decision,
                                     operation=args.operation or "change", formalization=formalization,
                                     replacement_id=args.replacement, directory=DIRECTORY,
                                     timeout_ms=args.timeout_ms, max_checks=args.max_checks)
    else:
        if args.proposal is None or any(v is not None for v in (args.decision, args.operation,
                                                               args.formalization, args.replacement)):
            raise CliError("--base-snapshot requires --proposal and no repository scenario options")
        result = run_isolated("simulate", read_snapshot_bytes(args.base_snapshot),
                              proposed_json=read_snapshot_bytes(args.proposal),
                              timeout_ms=args.timeout_ms, max_checks=args.max_checks)
    emit(args, result, json.dumps(result, indent=2))
    code = result_exit_code(result["proposed"])
    raise SystemExit(2 if code == 0 and not result["comparison_complete"] else code)


def cmd_repair(args: argparse.Namespace) -> None:
    from decigraph import review as review_module
    from decigraph import repair as repair_module
    from decigraph.service.policy import DecisionPolicy
    root = find_root(args.root)
    if not (root / DIRECTORY).is_dir():
        raise CliError(f"No decisions in {root} yet. Run: decigraph init")
    for name in getattr(args, "keep_over_rejection", None) or ():
        if not repair_module.keep_name_ok(name):
            raise CliError(
                f"--keep-over-rejection needs the id (or an unambiguous prefix) of the decision, at least "
                f"{repair_module.MIN_KEEP_PREFIX} hex characters after dec_ (for example dec_3fa9c1d2); '{name}' would match every "
                "decision. Name one decision per flag: the id is in the refusal message of `decigraph repair`.")
    items = repair_module.plan(root, DIRECTORY, acknowledge=bool(getattr(args, "acknowledge", False)),
                               keep_over_rejection=tuple(getattr(args, "keep_over_rejection", None) or ()))
    data: dict[str, Any] = {"items": [{"decision_id": i.decision_id, "title": i.title, "action": i.action,
                                       "reason": i.reason, "kept_status": i.kept_status} for i in items],
                            "dry_run": bool(args.dry_run)}
    refused = [item for item in items if item.action == "refuse"]
    conflicted = review_module.worktree_state(root, DIRECTORY).conflicted
    if conflicted:
        data["conflict_markers"] = list(conflicted)
        emit(args, data, "\n".join([*(repair_module.describe(item) for item in items),
                                    *(f"conflict_markers: {verify_module.conflict_message(path)}" for path in conflicted)]))
        raise CliError(f"{len(conflicted)} record file(s) still hold merge conflict markers: " + ", ".join(conflicted)
                       + ". Resolve them first (keep one side, then add the file); repair cannot work on a file it "
                       "cannot read, and nothing was recorded.")
    if not items:
        dropped = repair_module.dropped_in_tree(root, DIRECTORY)
        data["dropped"] = dropped
        forked = [issue for issue in review_module.verify_worktree(root, DIRECTORY).issues
                  if issue.code == "chain_forked" and verify_module.SETTLED_TEXT not in issue.message]
        data["chain_forked"] = len(forked)
        message = "Nothing to repair: every decision file matches its newest journal event."
        if forked and getattr(args, "acknowledge", False):
            message += (f" {len(forked)} chain_forked note(s) remain open: no justified causal join could be "
                        "planned. Inspect the journal before attempting further writes.")
        elif forked:
            message += (f" {len(forked)} chain_forked note(s) (info) are still shown; run `decigraph repair "
                        "--acknowledge` to record merges that need no repair as settled.")
        elif getattr(args, "acknowledge", False):
            message += " No chain_forked note is open: every merged fork is settled."
        emit(args, data, "\n".join([*dropped, message]))
        return
    data["dropped"] = [line for item in items for line in item.dropped]
    lines = [repair_module.describe(item) for item in items]
    if not args.dry_run:
        actor = current_actor(root, agent_id=args.as_agent)
        written = repair_module.apply(root, items, actor, DecisionPolicy.load(root / DIRECTORY), DIRECTORY)
        data["events"] = [event.event_id for event in written]
        if written:
            lines.append(f"Recorded {len(written)} relink/merge event(s). Review the result, then commit .decisions/journal.")
            if getattr(args, "acknowledge", False):
                lines.append("Explicit causal joins settle chain_forked notes for the joined heads, even when both "
                             "branches ended on the same file. Unrelated open forks still require repair.")
        elif refused:
            lines.append("Nothing was recorded: every item above was refused (repair only chooses between versions the "
                         "branches wrote).")
    emit(args, data, "\n".join(lines))
    if refused and not args.dry_run:
        raise CliError("; ".join(f"'{item.title}': {item.reason}" for item in refused))


GROUP_CAP = 10


def group_by_author(decisions: list[Decision]) -> dict[str, list[Decision]]:
    """Humans first, then each agent, each group in the order given."""
    groups: dict[str, list[Decision]] = {}
    for decision in decisions:
        groups.setdefault(decision.proposed_by or "unknown", []).append(decision)
    return dict(sorted(groups.items(), key=lambda item: (item[0].startswith("agent:"), item[0])))


def _status_filtered(args: argparse.Namespace) -> bool:
    return bool(args.tag or args.path or args.legacy or args.no_legacy or args.mine)


def _filter_status_list(args: argparse.Namespace, proposed: list[Decision], me) -> list[Decision]:
    """The proposals that match `status --tag/--path/--legacy/--no-legacy/--mine` (all of them without filters)."""
    if args.legacy and args.no_legacy:
        raise CliError("--legacy and --no-legacy exclude each other")
    if args.mine and me is None:
        raise CliError("--mine needs to know who you are (set git user.email)")
    if not _status_filtered(args):
        return proposed
    query = DecisionQuery(tags=args.tag or [], path=args.path, limit=1_000_000)
    kept = []
    for decision in proposed:
        if (args.tag or args.path) and not DecisionService._matches_query(decision, query):
            continue
        legacy = importer.legacy_status_of(decision) is not None
        if (args.legacy and not legacy) or (args.no_legacy and legacy):
            continue
        if args.mine and not same_author(decision.proposed_by, me.id):
            continue
        kept.append(decision)
    return kept


def cmd_status(args: argparse.Namespace) -> None:
    service = open_service(args)
    root = service.repository_root
    try:
        me = current_actor(root, agent_id=args.as_agent)
    except ServiceError:
        me = None
    decisions, edges = service._load()
    policy = service.policy()
    counts = {status: sum(1 for decision in decisions if decision.status == status) for status in STATUSES}
    proposed = [decision for decision in decisions if decision.status == "proposed"]
    matched = _filter_status_list(args, proposed, me)
    proposed = matched[:args.limit] if args.limit else matched
    waiting_for_me = [decision for decision in proposed
                      if me is not None and service.may_approve(decision, me, policy)]
    waiting_ids = {decision.id for decision in waiting_for_me}
    unconfirmed = [decision for decision in decisions if serialize.brief(decision)["needs_human_confirmation"]]
    # All records were just read strictly by _load. Validate that same
    # snapshot rather than reading every decision and edge a second time.
    report = service._validate_snapshot(decisions, edges, check_files=True)
    from decigraph.graph.merge import MergeAnalyzer
    conflicts = [item for item in MergeAnalyzer().analyze(decisions, edges, overlaps=False).findings
                 if item.code == "accepted_decisions_conflict"]
    problems = [*[item for item in report.issues if item.code != "unconfirmed_agent_decision"], *conflicts]
    by_author = {author: len(group) for author, group in group_by_author(matched).items()}
    data = {
        "you": me.label() if me else None,
        "counts": counts,
        "required_approvals": policy.required_approvals,
        "awaiting_your_approval": [serialize.brief(decision) for decision in waiting_for_me],
        "proposed": [serialize.brief(decision) for decision in proposed],
        "proposed_total": len(matched),
        "proposed_by_author": by_author,
        "awaiting_human_confirmation": [serialize.brief(decision) for decision in unconfirmed],
        "problems": [serialize.issue(item) for item in problems],
    }
    lines = [f"You are {me.label()}" if me else "You are not identified (set git user.email)",
             "Decisions: " + ", ".join(f"{count} {status}" for status, count in counts.items() if count) or "none"]
    if matched:
        lines.append("Proposed by: " + ", ".join(f"{author} {count}" for author, count in by_author.items())
                     + (f" (filtered: {len(matched)} of {counts['proposed']} proposed)" if _status_filtered(args) else ""))
    if len(proposed) < len(matched):
        lines.append(f"Showing {len(proposed)} of {len(matched)} proposed; raise --limit, or narrow with "
                     "--tag, --path, --mine, --no-legacy.")

    def proposal_row(decision: Decision) -> str:
        return f"  {decision_row(serialize.brief(decision))}  ({len(decision.approvals)} of {_approvals_needed(policy.required_approvals, decision)} approvals)"

    def grouped(heading: str, items: list[Decision]) -> list[str]:
        out = ["", heading]
        for author, group in group_by_author(items).items():
            out.append(f" {author} ({len(group)})")
            out += [proposal_row(d) for d in group[:GROUP_CAP]]
            if len(group) > GROUP_CAP:
                out.append(f"  ... and {len(group) - GROUP_CAP} more "
                           f"(use `decigraph list --status proposed --by {author}`)")
        return out

    if waiting_for_me:
        lines += grouped("Waiting for your approval:", waiting_for_me)
    others = [decision for decision in proposed if decision.id not in waiting_ids]
    if others:
        lines += grouped("Waiting for other people:", others)
    if unconfirmed:
        lines += ["", "Accepted by an agent, not confirmed by a person:"]
        lines += [f"  {decision_row(serialize.brief(d))}" for d in unconfirmed]
    if problems:
        lines += ["", "Problems:"] + capped_lines(
            [(item.code, f"  {item.severity}: {item.message}") for item in problems])
    emit(args, data, "\n".join(lines))


def _platform_info(args: argparse.Namespace, root: Path):
    """GitHub coordinates for approval verification, or None when none were given."""
    repo, pr = getattr(args, "github_repo", None), getattr(args, "pr", None)
    if repo is None and pr is None:
        return None
    if repo is None or pr is None:
        raise CliError("--github-repo and --pr must be given together")
    from decigraph.approvals_check import PlatformInfo
    from decigraph.platform_github import DEFAULT_API_URL
    head_sha = args.github_head_sha or gitio.run(root, "rev-parse", "--verify", f"{args.head or 'HEAD'}^{{commit}}").strip()
    return PlatformInfo(repo, pr, os.environ.get("GITHUB_TOKEN", ""), head_sha,
                        args.github_api_url or DEFAULT_API_URL)


CI_VARIABLES = ("CI", "GITHUB_ACTIONS", "GITLAB_CI", "BUILDKITE", "CIRCLECI", "JENKINS_URL", "TF_BUILD")


def running_in_ci() -> bool:
    """H54: any of the usual CI variables counts (CI=true, GITHUB_ACTIONS, GITLAB_CI, BUILDKITE, CIRCLECI, JENKINS_URL,
    TF_BUILD); a value of "", "0" or "false" does not."""
    return any(os.environ.get(name, "").strip().lower() not in ("", "0", "false") for name in CI_VARIABLES)


def cmd_review(args: argparse.Namespace) -> None:
    from decigraph import review as review_module
    root = find_root(args.root)
    if not gitio.is_repository(root):
        raise CliError(f"{root} is not a Git repository")
    platform = _platform_info(args, root)
    # A local preflight: asked for with --local, or implied when there is no pull request information and this is
    # not CI. In CI (GITHUB_ACTIONS) or with --github-repo, a review that cannot verify approvals stays an error.
    in_ci = running_in_ci()
    local = platform is None and not in_ci          # --local states it; it is also the default off CI (never in CI)
    merge_group = bool(getattr(args, "merge_group", False)) or (
        in_ci and os.environ.get("GITHUB_EVENT_NAME", "") == "merge_group")
    report = review_module.review(root, args.base, args.head, platform=platform, local=local,
                                  merge_group=merge_group and platform is None)
    markdown = review_module.to_markdown(report, fail_on=args.fail_on, show_existing=args.show_existing,
                                         show_all=bool(getattr(args, "show_all", False)))
    if args.markdown_out:
        Path(args.markdown_out).write_text(markdown, encoding="utf-8", newline="\n")
    if args.json or args.format == "json":
        print(json.dumps(review_module.to_json(report, fail_on=args.fail_on), ensure_ascii=False, indent=2))
    elif args.format == "github":
        sys.stdout.write(review_module.to_annotations(report))
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary:
            with open(summary, "a", encoding="utf-8", newline="\n") as handle:
                handle.write(markdown)
        print(f"Decision review: {report.count('error')} errors, {report.count('conflict')} conflicts, "
              f"{report.count('warning')} warnings")
    else:
        print(markdown, end="")
    if report.failed(args.fail_on):
        raise SystemExit(1)


def cmd_audit(args: argparse.Namespace) -> None:
    from decigraph import audit as audit_module
    root = find_root(args.root)
    if not gitio.is_repository(root):
        raise CliError(f"{root} is not a Git repository")
    try:
        data = audit_module.audit(root, args.from_ref, args.to_ref, DIRECTORY)
    except gitio.GitError as error:
        raise CliError(str(error)) from None
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print(audit_module.to_text(data), end="")
    if data["errors"]:
        raise SystemExit(1)


def cmd_anchor(args: argparse.Namespace) -> None:
    from decigraph import review as review_module
    from decigraph import anchor as anchor_module
    root = find_root(args.root)
    if not (root / DIRECTORY).is_dir():
        raise CliError(f"No decisions in {root} yet. Run: decigraph init")
    state = (review_module.state_at(root, args.ref, DIRECTORY) if args.ref
             else review_module.worktree_state(root, DIRECTORY))
    hashes = [item.file_hash for item in verify_module.ordered(state.hashed_events())]
    head = args.ref or "HEAD"

    def resolved(ref: str) -> str | None:
        try:
            return gitio.run(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}").strip() or None
        except gitio.GitError:
            return None

    if args.verify:
        try:
            matches, why = anchor_module.check(hashes, args.verify)
            commit = anchor_module.pinned_commit(args.verify)
        except ValueError as error:
            raise CliError(str(error)) from None
        if not matches and commit:
            def hashes_at(sha: str) -> list[str]:
                then = review_module.state_at(root, sha, DIRECTORY)
                return [item.file_hash for item in verify_module.ordered(then.hashed_events())]
            matches, detail = anchor_module.check_ancestry(
                commit, args.verify, hashes,
                exists=lambda sha: resolved(sha) is not None,
                is_ancestor=lambda sha: _is_ancestor(root, resolved(sha), head),
                hashes_at=hashes_at)
            why = detail if matches else f"{why}; {detail}"
        elif not matches:
            why += (". This anchor names no commit, so an honest merge of an older branch cannot be told from an edit: "
                    "pin with `decigraph anchor` again (it records the commit) or verify with --ref <pinned commit>")
        emit(args, {"matches": matches, "detail": why}, ("anchor matches: " if matches else "anchor does not match: ") + why)
        if not matches:
            raise SystemExit(1)
        return
    commit = resolved(head) if _journal_committed(root, args.ref) else None
    value = anchor_module.compute(hashes)
    if commit:
        value = anchor_module.format_anchor(len(hashes), anchor_module.digest(hashes), commit)
    emit(args, {"anchor": value, "events": len(hashes), "commit": commit}, value)


def _is_ancestor(root: Path, commit: str | None, head: str) -> bool:
    if commit is None:
        return False
    try:
        gitio.run(root, "merge-base", "--is-ancestor", commit, head)
        return True
    except gitio.GitError:
        return False


def _journal_committed(root: Path, ref: str | None) -> bool:
    """Is the journal the anchor is computed from exactly what the commit holds (no uncommitted records)?"""
    if ref:
        return True
    try:
        return not gitio.run(root, "status", "--porcelain", "--", DIRECTORY).strip()
    except gitio.GitError:
        return False


def cmd_export(args: argparse.Namespace) -> None:
    service = open_service(args)
    if args.format == "madr":
        if args.impact is not None:
            raise CliError("--impact is supported only for JSON and HTML graph exports")
        written = export.export_madr(service, args.out or "docs/decisions")
        emit(args, {"files": [str(path) for path in written]}, f"Wrote {len(written)} MADR files to {args.out or 'docs/decisions'}")
        return
    payload = export.graph_payload(service, impact_id=args.impact)
    content = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
               if args.format == "json" else export.to_html(service, payload))
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(content, encoding="utf-8", newline="\n")
        emit(args, {"file": args.out}, f"Wrote {args.out}")
    else:
        sys.stdout.write(content)


def cmd_impact(args: argparse.Namespace) -> None:
    service = open_service(args)
    report = service.impact(args.id, operation=args.operation, replacement_id=args.replacement,
                            proposed_paths=args.scope_path, proposed_components=args.scope_component,
                            proposed_dependencies=[] if args.clear_dependencies else args.dependency)
    data = report.to_json()
    lines = [f"Impact of {report.operation}: {report.subject_id}"]
    for key in ("directly_affected", "transitively_affected", "upstream_dependencies",
                "revalidation_required", "no_identified_impact", "potentially_affected_paths",
                "potentially_affected_components"):
        items = data[key]
        lines.append(f"{key.replace('_', ' ').capitalize()} ({len(items)}):")
        lines.extend(f"  {item}" for item in items[:20])
        if len(items) > 20:
            lines.append("  ... use --json for all entries")
    for invalidation in report.invalidated_explicit_requirements:
        lines.append(f"Invalidated dependency: {invalidation['decision_id']} -> {invalidation['missing_target']}")
    for identifier, status in report.proposed_status_changes.items():
        lines.append(f"Hypothetical lifecycle: {identifier} -> {status or 'removed'}")
    if report.supersession:
        for item in report.supersession.dependency_revalidations[:20]:
            lines.append(f"Revalidate {item['decision_id']} dependency on {item['old_target']}"
                         + (" (rewiring to replacement would create a cycle)" if item['rewire_would_cycle'] else ""))
    lines.extend(f"Simulation: {issue}" for issue in report.simulation_issues)
    if args.explain:
        identifier = service.get(args.explain).id
        data["explanation"] = {
            "downstream_before": report.dependency_path(identifier),
            "upstream_before": report.dependency_path(identifier, upstream=True),
            "downstream_after": report.dependency_path(identifier, proposed=True),
            "upstream_after": report.dependency_path(identifier, upstream=True, proposed=True),
            "simulation_cycle": report.simulation_cycle_path(identifier),
        }
        lines.extend(f"{key}: {' -> '.join(path) if path else 'no path'}"
                     for key, path in data["explanation"].items())
    emit(args, data, "\n".join(lines))


def cmd_graph(args: argparse.Namespace) -> None:
    service = open_service(args)
    out = Path(args.out) if args.out else service.base_dir / "graph" / "index" / "graph.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(export.to_html(service, export.graph_payload(service, impact_id=args.impact)), encoding="utf-8", newline="\n")
    if not args.no_open:
        webbrowser.open(out.resolve().as_uri())
    emit(args, {"file": str(out)}, f"Wrote {out}")


def cmd_hook(args: argparse.Namespace) -> None:
    from decigraph import agent_hooks
    raise SystemExit(agent_hooks.run(args.event, sys.stdin.read() if not sys.stdin.isatty() else ""))


def cmd_mcp(args: argparse.Namespace) -> None:
    try:
        from decigraph import mcp_server
    except ImportError as error:
        raise CliError(f'The MCP server needs an extra package ({error.name}). Install with: pip install "decigraph-core[mcp]"') from None
    if args.root:
        os.environ["DECIGRAPH_ROOT"] = args.root
    agent = getattr(args, "agent_id", None) or args.as_agent
    mcp_server.main(["--agent-id", agent] if agent else [])


def cmd_migrate(args: argparse.Namespace) -> None:
    from decigraph.migrate import migrate

    root = find_root(args.root)
    if not (root / DIRECTORY).is_dir():
        raise CliError(f"No decisions in {root} yet. Run: decigraph init")
    actor = None if args.dry_run else current_actor(root, agent_id=args.as_agent)
    result = migrate(root, dry_run=args.dry_run, actor=actor)
    data = result.to_json()
    changed = result.would_migrate or result.migrated
    if not changed:
        text = f"Nothing to migrate: all {result.up_to_date} decision file(s) are already schema {data['target_schema']}."
    else:
        verb = "Would migrate" if args.dry_run else "Migrated"
        text = "\n".join([f"{verb} {len(changed)} decision file(s) to schema {data['target_schema']}:",
                          *[f"  {identifier[:12]}" for identifier in changed]])
    emit(args, data, text)


# ------------------------------------------------------------------- parser

def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", help="repository folder (default: the Git repository you are in)")
    common.add_argument("--json", action="store_true", help="print machine-readable JSON")
    common.add_argument("--as-agent", metavar="ID", help="act as this AI agent instead of as yourself")

    parser = argparse.ArgumentParser(prog="decigraph", description="Record, trace and review engineering decisions.")
    parser.add_argument("--version", action="version", version=f"decigraph {__version__}")
    commands = parser.add_subparsers(dest="command", metavar="<command>")

    def add(name: str, handler: Callable, help_text: str, aliases: tuple[str, ...] = ()) -> argparse.ArgumentParser:
        sub = commands.add_parser(name, parents=[common], help=help_text, description=help_text, aliases=list(aliases))
        sub.set_defaults(handler=handler)
        return sub

    def expected_revision_flag(sub: argparse.ArgumentParser) -> None:
        sub.add_argument("--expected-revision", type=int, metavar="N",
                         help="refuse if the decision is no longer at revision N (see 'decigraph show')")

    def content_flags(sub: argparse.ArgumentParser, *, optional_lists: bool = False) -> None:
        default = None if optional_lists else []
        sub.add_argument("--title")
        sub.add_argument("--summary")
        sub.add_argument("--context")
        sub.add_argument("--rationale")
        sub.add_argument("--alternative", action="append", default=default, metavar="NAME::WHY-NOT")
        sub.add_argument("--consequence", action="append", default=default)
        sub.add_argument("--path", action="append", default=default, help="file, folder or glob this decision governs")
        sub.add_argument("--component", action="append", default=default)
        sub.add_argument("--tag", action="append", default=default)
        sub.add_argument("--review-by", metavar="YYYY-MM-DD")

    sub = add("init", cmd_init, "Start recording decisions in this repository")
    sub.add_argument("--required-approvals", type=int, default=1)
    sub.add_argument("--allow-agent-accept", action="store_true",
                     help="let agents accept decisions on their own (default for new repositories: agents may only propose)")
    sub.add_argument("--no-agent-accept", action="store_true", help=argparse.SUPPRESS)   # the default now; kept for old scripts

    add("whoami", cmd_whoami, "Show who decigraph thinks you are")

    sub = add("verify-constraints", cmd_verify_constraints, "Verify a supplied snapshot or committed decision records (read-only)")
    source = sub.add_mutually_exclusive_group(required=True)
    source.add_argument("--snapshot", metavar="FILE")
    source.add_argument("--ref", metavar="COMMIT", help="derive a journal-checked snapshot at an immutable Git commit")
    sub.add_argument("--decision", help="Focus report on a decision; still verify the full snapshot")
    sub.add_argument("--timeout-ms", type=int, default=5000)

    sub = add("simulate-constraints", cmd_simulate_constraints, "Compare snapshots or simulate a repository decision (read-only)")
    source = sub.add_mutually_exclusive_group(required=True)
    source.add_argument("--base-snapshot", metavar="FILE")
    source.add_argument("--ref", metavar="COMMIT")
    sub.add_argument("--proposal", metavar="FILE")
    sub.add_argument("--decision", metavar="ID")
    sub.add_argument("--operation", choices=("change", "accept", "remove", "supersede"))
    sub.add_argument("--formalization", metavar="FILE")
    sub.add_argument("--replacement", metavar="ID")
    sub.add_argument("--timeout-ms", type=int, default=5000)
    sub.add_argument("--max-checks", type=int, default=64)

    sub = add("commit", cmd_commit, "Commit uncommitted journal events one commit per person, authored by that person")
    sub.add_argument("--final-message", "-m", metavar="MSG",
                     help="also commit all other changes in one final commit (as you) with this message; without it they are left alone")
    sub.add_argument("--path", action="append", metavar="PATH",
                     help="include this file or folder (also if untracked) in the final commit; repeatable. Without it the "
                          "final commit holds only tracked changes, and untracked files outside .decisions/ are listed and left alone")
    sub.add_argument("--as-me", action="store_true",
                     help="with require_signed_commits + signing_keys: commit events that all belong to you (the current signer)")
    sub.add_argument("--allow-env-actor", action="store_true",
                     help="author events marked [env-actor] (recorded via DECIGRAPH_ACTOR inside an agent shell) as the person they name")
    sub.add_argument("--dry-run", action="store_true", help="show the commits that would be made; write nothing")

    sub = add("propose", cmd_propose, "Propose a new decision")
    content_flags(sub)
    sub.add_argument("--from-json", metavar="FILE", help="read the decision (an object, or a list of them) from a JSON file (- for stdin)")

    sub = add("merge-driver", cmd_merge_driver, "Git merge driver for decision and edge files (installed by init / doctor --fix)")
    for name in ("base", "ours", "theirs", "path"):
        sub.add_argument(name, nargs="?")
    sub.add_argument("--install", action="store_true",
                     help="install the merge driver in this clone (.gitattributes + git config); run it once in every fresh clone")

    sub = add("import", cmd_import, "Bulk-import decisions from a JSON file (a list) or a folder of JSON files, as proposals")
    sub.formatter_class = argparse.RawDescriptionHelpFormatter
    sub.description = ("Bulk-import decisions as PROPOSALS (status and approvals in the input are ignored).\n\n"
                       + importer.schema_help())
    sub.add_argument("source", metavar="FILE_OR_DIR")
    sub.add_argument("--skip-existing", action="store_true", help="leave out decisions whose id already exists instead of refusing")

    for name, aliases in (("list", ("ls",)), ("search", ())):
        sub = add(name, cmd_list, "List decisions" if name == "list" else "Search decisions by text", aliases)
        if name == "search":
            sub.add_argument("text")
        sub.add_argument("--status", action="append", choices=STATUSES)
        sub.add_argument("--path")
        sub.add_argument("--component")
        sub.add_argument("--tag", action="append")
        sub.add_argument("--by", metavar="ACTOR", help="only decisions proposed by this actor (agent:bot1, bot1 or an e-mail)")
        sub.add_argument("--limit", type=int, default=100)
        sub.add_argument("--all", action="store_true", help="show every match, ignoring --limit")

    sub = add("audit", cmd_audit, "Replay review commit by commit over a range of history and print audit evidence (read-only)")
    sub.add_argument("--from", dest="from_ref", metavar="X",
                     help="audit the commits after X (default: the whole first-parent history)")
    sub.add_argument("--to", dest="to_ref", metavar="Y", default="HEAD", help="last commit to audit (default: HEAD)")

    sub = add("anchor", cmd_anchor, "Print (or --verify) a journal head hash to pin outside the repository")
    sub.add_argument("--verify", metavar="ANCHOR", help="check the journal against a pinned anchor; exit 1 if it differs")
    sub.add_argument("--ref", help="compute the anchor from this Git ref instead of the working tree")

    add("show", cmd_show, "Show one decision with its people, links and history").add_argument("id")

    for name, handler, help_text in (
        ("accept", cmd_accept, "Accept a proposed decision (counts as your approval)"),
        ("approve", cmd_approve, "Add your approval to a proposed decision"),
    ):
        sub = add(name, handler, help_text + "; give several ids, or choose them with --all-ready / --query / --from-import / --tag")
        sub.add_argument("ids", nargs="*", metavar="id", help="decision ids (ADR-7 style ids work if the decision was imported with one)")
        sub.add_argument("--all-ready", action="store_true", help="every proposed decision (each is still checked on its own)")
        sub.add_argument("--query", metavar="TEXT", help="every proposed decision matching this search text")
        sub.add_argument("--from-import", metavar="BATCH", help="the decisions of this import file or folder")
        sub.add_argument("--tag", action="append", metavar="TAG", help="every proposed decision with this scope tag")
        sub.add_argument("--include-legacy", action="store_true",
                         help="also take imported decisions whose legacy status was Rejected / Deprecated / Superseded "
                              "(skipped by default when chosen with the options above)")
        sub.add_argument("--include-conflicts", action="store_true",
                         help="also take proposals the candidate check flags as possibly conflicting with an accepted "
                              "decision (skipped and listed by default when chosen with the options above)")
        sub.add_argument("--yes", "-y", action="store_true",
                         help="do not stop to show the covering decisions first (also the behaviour without a terminal: "
                              "the list is printed after the accept is recorded)")
        sub.add_argument("--note", "-m")
        expected_revision_flag(sub)
    for name, handler, help_text in (
        ("reject", cmd_reject, "Reject a proposed decision"),
        ("deprecate", cmd_deprecate, "Retire a decision that no longer applies"),
    ):
        chosen_word = "proposed" if name == "reject" else "accepted"
        sub = add(name, handler, help_text + "; give several ids, or choose them with --query / --from-import / --tag")
        sub.add_argument("ids", nargs="*", metavar="id", help="decision ids (ADR-7 style ids work if the decision was imported with one)")
        sub.add_argument("--query", metavar="TEXT", help=f"every {chosen_word} decision matching this search text")
        sub.add_argument("--from-import", metavar="BATCH", help=f"the {chosen_word} decisions of this import file or folder")
        sub.add_argument("--tag", action="append", metavar="TAG",
                         help=f"every {chosen_word} decision with this scope tag (for example legacy-status:rejected)")
        sub.add_argument("--reason", "--note", "-m", help='why (required; --note is the same flag)')
        if name == "reject":
            sub.add_argument("--duplicate-of", metavar="ID", help="the decision this one repeats: a duplicate rejection is no choice "
                             "against the idea, so it is not a retired decision for revival (the reason becomes optional)")
            sub.add_argument("--withdrawn", action="store_true", help="the proposer gave it up or it never reached quorum: not a choice "
                             "against the idea, so it is not a retired decision for revival (the reason becomes optional)")
        sub.add_argument("--yes", action="store_true", help="go ahead when --query matches more than 3 decisions")
        sub.add_argument("--dry-run", action="store_true", help="list the decisions that would be retired; write nothing")
        expected_revision_flag(sub)
    sub = add("confirm", cmd_confirm, "Confirm decisions that an AI agent accepted")
    sub.add_argument("ids", nargs="*", metavar="id")
    sub.add_argument("--all", action="store_true", help="confirm every agent decision that is waiting")

    sub = add("supersede", cmd_supersede, "Replace an accepted decision with a new one")
    sub.add_argument("id", help="the decision being replaced")
    sub.add_argument("--with", metavar="ID", help="an accepted decision that replaces it")
    content_flags(sub)
    sub.add_argument("--from-json", metavar="FILE")
    sub.add_argument("--note", "-m")

    sub = add("amend", cmd_amend, "Edit a proposal (or the scope and review date of an accepted decision)")
    sub.add_argument("id")
    content_flags(sub, optional_lists=True)
    formal = sub.add_mutually_exclusive_group()
    formal.add_argument("--formalization", metavar="FILE", help="replace proposal formalization from JSON")
    formal.add_argument("--clear-formalization", action="store_true", help="remove proposal formalization")
    sub.add_argument("--add-path", action="append", metavar="PATH",
                     help="add to the scope paths instead of replacing them (--path replaces)")
    sub.add_argument("--note", "-m")
    expected_revision_flag(sub)

    sub = add("correct", cmd_correct, "Fix a typo or wording in an accepted decision (approvers only; journaled; approvals re-collected)")
    sub.add_argument("id")
    sub.add_argument("--field", action="append", choices=("title", "summary", "rationale", "context"),
                     help="the text field to correct (repeat with a matching --value)")
    sub.add_argument("--value", action="append", help="the corrected text for the --field before it")
    for name in ("title", "summary", "rationale", "context"):
        sub.add_argument(f"--{name}", help=f"corrected {name} (shortcut for --field {name} --value ...)")
    sub.add_argument("--reason", "--note", "-m", help="why the text changes (required; recorded in the journal; --note is the same flag)")
    expected_revision_flag(sub)

    sub = add("triage", cmd_triage, "Waive triage for many candidate pairs at once (a person, one journaled event)")
    sub.add_argument("action", nargs="?", choices=("waive",), default="waive")
    sub.add_argument("--independent", action="store_true", help="(default) the pairs are independent of each other")
    sub.add_argument("--from-import", metavar="BATCH", help="the import file or folder whose decisions are waived")
    sub.add_argument("--all-pairs-in", metavar="FILE", help="a file of decision ids (one per line, or a JSON list)")
    sub.add_argument("--query", help="every decision matching this search text")
    sub.add_argument("--ids", nargs="+", metavar="ID", help="these decisions (the cluster a review item names)")
    sub.add_argument("--around", metavar="ID", help="only the pairs that involve this decision (one new decision against its partners)")
    sub.add_argument("--message", "-m", required=True, help='why the pairs are independent ("independent: ...")')

    sub = add("comment", cmd_comment, "Add a remark to a decision's history")
    sub.add_argument("id")
    sub.add_argument("--message", "-m", required=True)

    for name, handler, help_text in (("link", cmd_link, "Relate two decisions"),
                                     ("unlink", cmd_unlink, "Remove a relationship")):
        sub = add(name, handler, help_text)
        sub.add_argument("source")
        sub.add_argument("relation", choices=LINK_RELATIONS if name == "link" else RELATIONS)
        sub.add_argument("target")
        if name == "link":
            sub.add_argument("--note", "-m")
        else:
            sub.add_argument("--reason", "--note", "-m", help="why the link goes (recorded in the journal; for a conflicts_with "
                                                    "link on accepted decisions, review accepts a reasoned unlink)")

    sub = add("implement", cmd_implement, "Record the commits and pull requests that carry out a decision")
    sub.add_argument("id")
    sub.add_argument("--commit", action="append")
    sub.add_argument("--pr", action="append")
    sub.add_argument("--status", choices=("not_started", "in_progress", "implemented", "blocked"))
    sub.add_argument("--notes")

    sub = add("log", cmd_log, "Show the history of one decision or of all of them")
    sub.add_argument("id", nargs="?")
    sub.add_argument("--limit", type=int, default=50)

    add("who", cmd_who, "Show everyone involved in a decision").add_argument("id")

    sub = add("why", cmd_why, "Show the decisions behind a file or one line: decigraph why src/app.py:42", ("blame",))
    sub.add_argument("target", metavar="PATH[:LINE]")

    sub = add("validate", cmd_validate, "Check the decision graph for errors")
    sub.add_argument("--strict", action="store_true", help="fail on warnings too")
    sub.add_argument("--overlaps", action="store_true", help="also list accepted decisions with overlapping scope")

    add("verify", cmd_verify, "Check every decision against the journal's hashes and chains (whole history)")

    sub = add("repair", cmd_repair, "Re-link decisions whose journal chain forked after a merge (records a journaled relink)")
    sub.add_argument("--dry-run", action="store_true", help="show what would be re-linked; write nothing")
    sub.add_argument("--acknowledge", action="store_true",
                     help="also record that a merged fork whose file already matches is settled (stops chain_forked notes)")
    sub.add_argument("--keep-over-rejection", action="append", default=[], metavar="ID",
                     help="decision id (or id prefix) whose file may stay proposed/accepted although a person rejected it "
                          "on the other branch; without it `repair` refuses to reverse a rejection silently (repeatable)")

    sub = add("doctor", cmd_doctor, "Show which protections are on (informational; exits 0 unless --strict)")
    sub.add_argument("--fix", action="store_true",
                     help="install the Git merge driver for decision and edge files (.gitattributes + git config)")
    sub.add_argument("--strict", action="store_true",
                     help="readiness gate: exit 1 and list each missing item when verify_approvals, require_signed_commits, "
                          "CODEOWNERS for .decisions/ or the merge driver are not in place (see docs/rollout-checklist.md)")

    sub = add("status", cmd_status, "Show what needs attention")
    sub.add_argument("--tag", action="append", metavar="TAG", help="only proposals with this scope tag")
    sub.add_argument("--path", metavar="PATH", help="only proposals whose scope covers (or lies under) this path")
    sub.add_argument("--legacy", action="store_true", help="only proposals imported with a legacy status")
    sub.add_argument("--no-legacy", action="store_true", help="hide proposals imported with a legacy status")
    sub.add_argument("--mine", action="store_true", help="only proposals you made")
    sub.add_argument("--limit", type=int, metavar="N", help="show at most N proposals (the counts above stay whole)")

    for name in ("review", "diff"):
        sub = add(name, cmd_review, "Review decision changes against a base branch" if name == "review"
                  else "Show decision changes against a base branch without failing")
        sub.add_argument("--base", required=(name == "review")) if name == "review" else sub.add_argument("base")
        if name == "review":
            sub.add_argument("--head", help="commit to review (default: the working tree)")
            sub.add_argument("--format", choices=("markdown", "github", "json"), default="markdown")
            sub.add_argument("--fail-on", choices=tuple(FAIL_LEVELS), default="conflicts")
            sub.add_argument("--markdown-out", metavar="FILE", help="also write the Markdown report here")
            sub.add_argument("--show-existing", action="store_true",
                             help="list problems that were already on the base in full (default: folded away)")
            sub.add_argument("--local", action="store_true",
                             help="local preflight: approvals that need GitHub are reported as info, not failures "
                                  "(implied when no --github-repo is given and none of CI, GITHUB_ACTIONS, GITLAB_CI, BUILDKITE, "
                                  "CIRCLECI, JENKINS_URL, TF_BUILD is set; in CI it is ignored: CI never downgrades the skip)")
            sub.add_argument("--merge-group", action="store_true",
                             help="this is a GitHub merge-queue run (no pull request): the GitHub approval check is "
                                  "skipped with an info (verification_skipped_merge_group) instead of an error; implied "
                                  "when GITHUB_EVENT_NAME is merge_group in CI")
            sub.add_argument("--show-all", action="store_true",
                             help="list every row in the Markdown report (default: at most 50 per table, then a count)")
            sub.add_argument("--github-repo", metavar="OWNER/NAME",
                             help="verify approvals against this GitHub repository (token from $GITHUB_TOKEN)")
            sub.add_argument("--pr", type=int, metavar="N", help="pull request number for --github-repo")
            sub.add_argument("--github-head-sha", metavar="SHA",
                             help="the pull request's head commit (default: the reviewed commit)")
            sub.add_argument("--github-api-url", metavar="URL", help="GitHub API origin (default: api.github.com)")
        else:
            sub.add_argument("head", nargs="?")
            sub.set_defaults(format="markdown", fail_on="never", markdown_out=None, show_existing=True)

    sub = add("export", cmd_export, "Export decisions as MADR files, JSON or a standalone HTML graph")
    sub.add_argument("format", choices=("madr", "json", "html"))
    sub.add_argument("--out", "-o")
    sub.add_argument("--impact", metavar="ID", help="include an impact overlay for a decision")

    sub = add("impact", cmd_impact, "Simulate decision impact without changing records")
    sub.add_argument("id")
    sub.add_argument("--operation", choices=("change", "remove", "supersede"), default="change")
    sub.add_argument("--replacement", metavar="ID")
    sub.add_argument("--scope-path", action="append")
    sub.add_argument("--scope-component", action="append")
    deps = sub.add_mutually_exclusive_group()
    deps.add_argument("--dependency", action="append")
    deps.add_argument("--clear-dependencies", action="store_true")
    sub.add_argument("--explain", metavar="ID")

    sub = add("graph", cmd_graph, "Open the decision graph in your browser")
    sub.add_argument("--impact", metavar="ID", help="highlight decisions affected by a change")
    sub.add_argument("--out", "-o")
    sub.add_argument("--no-open", action="store_true")

    sub = add("hook", cmd_hook, "Called by coding-agent hooks; not for direct use")
    sub.add_argument("event", choices=("session-start", "pre-edit"))

    sub = add("migrate", cmd_migrate, "Rewrite decision files to the current schema (the journal is never touched)")
    sub.add_argument("--dry-run", action="store_true", help="list what would change; write nothing")

    add("mcp", cmd_mcp, "Run the MCP server for coding agents (stdio)").add_argument(
        "--agent-id", metavar="ID", help="record this agent id on every action (same as --as-agent)")
    return parser


_NO_DRIVER_HINT = frozenset({"cmd_impact", "cmd_init", "cmd_doctor", "cmd_merge_driver", "cmd_whoami", "cmd_list", "cmd_show", "cmd_log",
                             "cmd_who", "cmd_why", "cmd_validate", "cmd_verify", "cmd_status", "cmd_review", "cmd_export",
                             "cmd_graph", "cmd_hook", "cmd_mcp", "cmd_migrate"})


def _hint_due(root: Path) -> bool:
    """The merge-driver hint is printed once per clone per day, not on every command (the stamp lives in the Git directory)."""
    import time
    try:
        git_dir = Path(gitio.run(root, "rev-parse", "--absolute-git-dir").strip())
        stamp = git_dir / "decigraph-driver-hint"
        if stamp.exists() and time.time() - stamp.stat().st_mtime < 86400:
            return False
        stamp.write_text("hint shown\n", encoding="utf-8")
    except (OSError, gitio.GitError):
        pass
    return True


def _hint_missing_driver(args: argparse.Namespace) -> None:
    """After a write command: one line when this clone has no merge driver (git config is per clone, H48)."""
    if getattr(args.handler, "__name__", "") in _NO_DRIVER_HINT:
        return
    try:
        root = find_root(args.root)
        if (root / ".git").exists() and (root / DIRECTORY).is_dir() and not merge_driver.installed(root, DIRECTORY)["git_config"] \
                and _hint_due(root):
            print("hint: the DeciGraph git merge driver is not set up in this clone, so merging branches that changed the "
                  "same decision will conflict; run `decigraph merge-driver --install` (once per clone).", file=sys.stderr)
    except Exception:
        pass


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args, extra = parser.parse_known_args(argv)
    if extra:
        given = list(sys.argv[1:] if argv is None else argv)
        message = "unrecognized arguments: " + " ".join(extra)
        if "--path" in given and not any(item.startswith("-") for item in extra):
            before = given[given.index("--path") + 1:][:1]
            message += (f". `--path` takes one path; repeat the flag for each path "
                        f"(--path {before[0] if before else 'src/a'} --path {extra[0]})")
        parser.error(message)
    if not getattr(args, "handler", None):
        parser.print_help()
        return 2
    try:
        args.handler(args)
        _hint_missing_driver(args)
    except SystemExit as stop:
        return int(stop.code or 0)
    except (CliError, ServiceError, RepositoryError, gitio.GitError, ValueError) as error:
        message = (describe_validation_error(error) if isinstance(error, ValidationError)
                   else str(error).strip() or error.__class__.__name__)
        retryable = bool(getattr(error, "retryable", False))
        if getattr(args, "json", False):
            payload = {"error": message, "type": error.__class__.__name__}
            if retryable:
                payload |= {"code": error.code, "retryable": True}
            print(json.dumps(payload))
        else:
            print(f"error: {message}", file=sys.stderr)
        return 75 if retryable else 1          # 75 = EX_TEMPFAIL: nothing was written, repeat the command
    except BrokenPipeError:
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
