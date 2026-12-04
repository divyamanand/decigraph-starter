"""`decigraph commit`: one git commit per person for the journal events in a shared checkout.

Review judges every new journal event against the author of the commit that added it
(``actor_commit_mismatch``). When several people (or an agent acting for someone) worked in one checkout, their
events sit side by side in the working tree. This helper commits them person by person, setting each commit's
AUTHOR to that person (``GIT_AUTHOR_NAME`` / ``GIT_AUTHOR_EMAIL``) while the committer stays the current user.

It fixes attribution mechanics only. It is not a way to speak for someone: a person is only used when their
e-mail is KNOWN (the current git user, the policy's ``identities`` / ``author_aliases`` / approver lists, or an
author in the repository's history), otherwise the helper refuses and commits nothing. The review still judges each
event against its commit author, and a forged event naming a stranger still fails ``actor_commit_mismatch``.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from decigraph import gitio, layout
from decigraph.authorship import person_of
from decigraph.identity import git_identity
from decigraph.service.journal import JournalEvent
from decigraph.service.policy import DecisionPolicy

DIRECTORY = ".decisions"


class CommitRefused(Exception):
    """The working tree cannot be committed person by person (nothing has been committed)."""


@dataclass
class PersonCommit:
    email: str
    name: str
    files: list[str] = field(default_factory=list)
    events: list[JournalEvent] = field(default_factory=list)
    first: object = None


@dataclass
class Plan:
    people: list[PersonCommit]
    remaining: list[str]


def _status(root: Path) -> list[tuple[str, str]]:
    out = gitio.run(root, "status", "--porcelain", "-z", "--untracked-files=all", "--no-renames")
    found = []
    for entry in out.split("\0"):
        if len(entry) > 3:
            found.append((entry[:2], entry[3:]))
    return found


def _known_people(root: Path, policy: DecisionPolicy) -> tuple[set[str], dict[str, str]]:
    """E-mails that may be used as an author, and the git-history names for them."""
    known: set[str] = set()
    known.update(email.lower() for email in policy.identities)
    known.update(email.lower() for email in policy.author_aliases)
    known.update(person.lower() for person in policy.author_aliases.values())
    known.update(email.lower() for email in [*policy.approvers, *policy.lead_approvers])
    for rule in policy.path_approvers:
        known.update(email.lower() for email in rule.approvers)
    names: dict[str, str] = {}
    try:
        history = gitio.run(root, "log", "--all", "--format=%aE\x1f%an", "-n", "5000")
    except gitio.GitError:
        history = ""
    for line in history.splitlines():
        email, _, name = line.partition("\x1f")
        email = email.strip().lower()
        if email:
            known.add(email)
            names.setdefault(email, name.strip())
    return known, names


def _email_for(person: str, policy: DecisionPolicy) -> str | None:
    person = person.strip().lower()
    if "@" in person and " " not in person and "\n" not in person:
        return person
    for email, login in policy.identities.items():          # a GitHub login: the identity map names its e-mail
        if login.lower() == person:
            return email.lower()
    return None


def plan(root: Path, policy: DecisionPolicy) -> Plan:
    changes = _status(root)
    base = DIRECTORY + "/"
    me_email, me_name = git_identity(root)
    known, names = _known_people(root, policy)
    if me_email:
        known.add(me_email.lower())
        names.setdefault(me_email.lower(), me_name or "")

    event_paths: list[str] = []
    changed_records: dict[str, str] = {}                     # path -> status, for decision and edge files
    others: list[str] = []
    for code, path in changes:
        kind = layout.classify(path[len(base):]) if path.startswith(base) else None
        if kind in ("event", "stray") and path.startswith(base + "journal/"):
            if code.strip() not in ("??", "A") and code not in ("AM", "AA"):
                raise CommitRefused(
                    f"{path} is an existing journal file that was modified or deleted ({code.strip()}). The journal is "
                    "append-only: restore it (git checkout -- <file>) and record a new event instead. Nothing was committed.")
            if kind == "stray":
                others.append(path)
            else:
                event_paths.append(path)
        elif kind in ("decision", "edge"):
            changed_records[path] = code
        else:
            others.append(path)

    groups: dict[str, PersonCommit] = {}
    latest: dict[str, tuple] = {}                            # record path -> (timestamp, person email)
    for path in sorted(event_paths):
        try:
            event = JournalEvent.model_validate_json((root / path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise CommitRefused(f"{path} is not a readable journal event ({error}). Nothing was committed.") from None
        who = person_of(event)
        if who is None:
            raise CommitRefused(
                f"{path}: {event.actor.label()} ({event.action}) acts for no person, so there is no author to commit "
                "it as. Re-run the agent with a git identity set, or commit it yourself. Nothing was committed.")
        email = _email_for(who, policy)
        if email is None:
            raise CommitRefused(
                f"{path}: the e-mail of '{who}' cannot be determined (it is not an e-mail address and no `identities` "
                "entry maps a GitHub login of that name). Nothing was committed.")
        if email not in known:
            raise CommitRefused(
                f"{path}: {email} is not a known person here (not the current git user, not in identities / "
                "author_aliases / approvers, and no commit in this repository's history is theirs), so the helper will "
                "not commit it as them. Review would flag an event by a stranger as actor_commit_mismatch anyway. "
                "Nothing was committed.")
        group = groups.get(email)
        if group is None:
            name = names.get(email) or (event.actor.name if event.actor.kind == "human" and event.actor.name else "") \
                or email.split("@")[0]
            group = groups[email] = PersonCommit(email=email, name=name, first=event.timestamp)
        group.files.append(path)
        group.events.append(event)
        if event.timestamp < group.first:
            group.first = event.timestamp
        for record in [f"{base}decisions/{d}.md" for d in event.decision_ids] + \
                      [f"{base}graph/edges/{e}.json" for e in event.edge_ids]:
            if record in changed_records and (record not in latest or event.timestamp >= latest[record][0]):
                latest[record] = (event.timestamp, email)
    for record, (_, email) in latest.items():
        groups[email].files.append(record)
    remaining = sorted(others + [path for path in changed_records if path not in latest])
    return Plan(people=sorted(groups.values(), key=lambda g: (g.first, g.email)), remaining=remaining)


def _message(person: PersonCommit) -> str:
    lines = [f"Record {len(person.events)} decision event(s) by {person.name}", ""]
    lines += [f"- {event.action} {', '.join(d[:12] for d in event.decision_ids[:2])}" for event in person.events[:20]]
    return "\n".join(lines) + "\n"


def _commit(root: Path, files: list[str], message: str, author: tuple[str, str] | None) -> str:
    env = os.environ.copy()
    if author:
        env["GIT_AUTHOR_NAME"], env["GIT_AUTHOR_EMAIL"] = author
    import subprocess
    gitio.run(root, "add", "--", *files)
    done = subprocess.run(["git", "-C", str(root), "commit", "--only", "-q", "-m", message, "--", *files],
                          capture_output=True, text=True, env=env, timeout=120)
    if done.returncode != 0:
        raise gitio.GitError((done.stderr or done.stdout).strip() or "git commit failed")
    return gitio.run(root, "rev-parse", "--short", "HEAD").strip()


def run(root: Path, policy: DecisionPolicy, *, final_message: str | None = None, dry_run: bool = False) -> dict:
    result = plan(root, policy)
    data = {"commits": [{"author": f"{p.name} <{p.email}>", "events": len(p.events), "files": p.files}
                        for p in result.people],
            "remaining": result.remaining, "dry_run": dry_run, "final_commit": None}
    if dry_run:
        return data
    for person, entry in zip(result.people, data["commits"]):
        entry["commit"] = _commit(root, person.files, _message(person), (person.name, person.email))
    if result.remaining and final_message:
        data["final_commit"] = _commit(root, result.remaining, final_message, None)
        data["remaining"] = []
    return data


def to_text(data: dict) -> str:
    if not data["commits"] and not data["remaining"]:
        return "Nothing to commit: no uncommitted journal events or other changes."
    verb = "Would make" if data["dry_run"] else "Made"
    lines = [f"{verb} {len(data['commits'])} commit(s) for {len(data['commits'])} people, authored by each person "
             "(committer stays you):"] if data["commits"] else ["No uncommitted journal events."]
    for entry in data["commits"]:
        lines.append(f"  {entry.get('commit', '(dry run)')}  {entry['author']}  {entry['events']} event(s), "
                     f"{len(entry['files'])} file(s)")
    if data["final_commit"]:
        lines.append(f"Final commit {data['final_commit']}: the other changes.")
    elif data["remaining"]:
        lines.append(f"{len(data['remaining'])} other changed file(s) left uncommitted (run again with "
                     "--final-message \"...\" to commit them as you): " + ", ".join(data["remaining"][:8]))
    lines.append("This only fixes who is named as author. Review still judges each event against its commit author.")
    return "\n".join(lines)
