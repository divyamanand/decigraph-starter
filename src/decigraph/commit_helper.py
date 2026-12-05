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
from decigraph.identity import ENV_ACTOR_MARK, git_identity
from decigraph.service.journal import JournalEvent
from decigraph.service.policy import DecisionPolicy

DIRECTORY = ".decisions"
CONFIG_NAME = "config.yaml"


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
    left_alone: list[str] = field(default_factory=list)      # untracked files outside .decisions/: never swept in
    held: list[dict] = field(default_factory=list)           # unknown proposers: their events stay uncommitted
    policy_files: list[str] = field(default_factory=list)    # new, untracked config.yaml/.gitattributes/.gitignore


def signing_conflict(policy: DecisionPolicy, committer_email: str | None) -> str | None:
    """Why per-person commits cannot pass review under this policy (None when they can).

    With ``require_signed_commits`` and ``signing_keys`` the signer must be one of the commit AUTHOR's keys. This helper
    sets each commit's author to the person but the committer (and so the signer) stays the current user, so a commit
    authored by someone else is judged ``signer_mismatch``. A ``trusted_committers`` entry skips that key check.
    """
    if not (policy.require_signed_commits and policy.signing_keys):
        return None
    if committer_email and policy.is_trusted_committer(committer_email):
        return None
    return (
        "this project requires signed commits and maps signing keys (require_signed_commits and signing_keys in "
        "config.yaml). `decigraph commit` can only author a commit as a person and sign it with YOUR key, and review "
        "judges such a commit signer_mismatch (or commit_unsigned) because the signer is not the author's key. "
        "Nothing was committed. Supported routes: (1) each person commits and signs their own events with their own "
        "key (git commit -S); (2) a bot or user listed under trusted_committers makes the commits and signs them; "
        "(3) if every event here belongs to you, run `decigraph commit --as-me`.")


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
    local_email, local_name = (value.strip().lower() if value else "" for value in _local_config(root))
    for line in history.splitlines():            # newest first: later lines overwrite, so the OLDEST name wins
        email, _, name = line.partition("\x1f")
        email = email.strip().lower()
        if email:
            known.add(email)
            if name.strip() and not (email != local_email and name.strip().lower() == local_name):
                names[email] = name.strip()      # a name that is only the local user.name is not that person's name
    return known, names


def _local_config(root: Path) -> tuple[str | None, str | None]:
    """The user.email and user.name of this clone's git config (not the environment)."""
    out = []
    for key in ("user.email", "user.name"):
        try:
            out.append(gitio.run(root, "config", key).strip() or None)
        except gitio.GitError:
            out.append(None)
    return out[0], out[1]


def _email_for(person: str, policy: DecisionPolicy) -> str | None:
    person = person.strip().lower()
    if "@" in person and " " not in person and "\n" not in person:
        return person
    for email, login in policy.identities.items():          # a GitHub login: the identity map names its e-mail
        if login.lower() == person:
            return email.lower()
    return None


def plan(root: Path, policy: DecisionPolicy, *, as_me: bool = False, paths: list[str] | None = None,
         allow_env_actor: bool = False) -> Plan:
    changes = _status(root)
    base = DIRECTORY + "/"
    me_email, me_name = git_identity(root)
    known, names = _known_people(root, policy)
    local = _local_config(root)
    if me_email:
        known.add(me_email.lower())              # the name is NOT taken from the local git config (see below)
    conflict = signing_conflict(policy, me_email)

    event_paths: list[str] = []
    changed_records: dict[str, str] = {}                     # path -> status, for decision and edge files
    others: list[str] = []
    untracked: list[str] = []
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
        elif code == "??" and not path.startswith(base):
            untracked.append(path)
        else:
            others.append(path)

    # H74: the rules (config.yaml) and the merge/ignore settings go into the FIRST commit, ahead of the events they
    # govern; otherwise history holds decisions with no committed policy and later tightening cannot grandfather them.
    policy_files = sorted(path for code, path in changes if code == "??" and path in
                          {base + name for name in (CONFIG_NAME, ".gitattributes", ".gitignore")})
    if paths:
        policy_files = []
    others = [path for path in others if path not in policy_files]

    groups: dict[str, PersonCommit] = {}
    held: list[dict] = []
    held_records: set[str] = set()
    latest: dict[str, tuple] = {}                            # record path -> (timestamp, person email)
    for path in sorted(event_paths):
        try:
            event = JournalEvent.model_validate_json((root / path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise CommitRefused(f"{path} is not a readable journal event ({error}). Nothing was committed.") from None
        who = person_of(event)
        if ENV_ACTOR_MARK in event.note and not allow_env_actor:
            raise CommitRefused(
                f"{path}: this event was recorded with DECIGRAPH_ACTOR={event.actor.label()} inside an agent's shell "
                f"(it carries the {ENV_ACTOR_MARK} marker), so it may not be {who or 'that person'}'s own act. "
                f"`decigraph commit` will not author it as {who or 'them'}. If it really is theirs, they should "
                "commit it themselves from a normal terminal, or you can confirm it with "
                "`decigraph commit --allow-env-actor`. Nothing was committed. (This is a tripwire, not a lock: "
                "anyone with a shell can strip the agent variables, and `decigraph commit` is only as strong as "
                "the configured e-mail in your Git settings.)")
        if who is None:
            raise CommitRefused(
                f"{path}: {event.actor.label()} ({event.action}) acts for no person, so there is no author to commit "
                "it as. Re-run the agent with a git identity set, or commit it yourself. Nothing was committed.")
        email = _email_for(who, policy)
        if email is None:
            raise CommitRefused(
                f"{path}: the e-mail of '{who}' cannot be determined (it is not an e-mail address and no `identities` "
                "entry maps a GitHub login of that name). Nothing was committed.")
        if conflict and (not as_me or not me_email or email != me_email.lower()):
            if not as_me:
                raise CommitRefused(f"{path}: {conflict}")
            raise CommitRefused(f"{path}: --as-me is only for events that all belong to you ({me_email or 'unknown'}), "
                                f"but this one is by {email}. Nothing was committed. "
                                + conflict.split("Nothing was committed. ", 1)[1])
        if email not in known:
            # Do not refuse the whole commit for one stranger: commit the others, hold this person's files, name the fix.
            entry = next((item for item in held if item["person"] == email), None)
            if entry is None:
                entry = {"person": email, "files": [], "events": 0}
                held.append(entry)
            entry["files"].append(path)
            entry["events"] += 1
            held_records.update([f"{base}decisions/{d}.md" for d in event.decision_ids]
                                + [f"{base}graph/edges/{e}.json" for e in event.edge_ids])
            continue
        group = groups.get(email)
        if group is None:
            # The name git history knows for that e-mail; never the committer's local git name.
            recorded = event.actor.name if event.actor.kind == "human" and event.actor.name else ""
            if recorded and email != (local[0] or "").lower() and recorded.lower() == (local[1] or "").lower():
                recorded = ""                    # the local user.name leaked into another person's event
            name = names.get(email) or recorded or email.split("@")[0]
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
    for entry in held:
        files = " ".join(entry["files"])
        entry["fix"] = (f"{entry['person']} is not a known person here. If they are a real teammate, list them "
                        "(identities / author_aliases / approvers in .decisions/config.yaml, in a reviewed change) and run "
                        "`decigraph commit` again; or have them commit their own events with: "
                        f"git commit --author \"<their name> <{entry['person']}>\" -m \"Record events by "
                        f"{entry['person']}\" -- {files}. "
                        "Review would flag an event by a stranger as actor_commit_mismatch anyway.")
    remaining = sorted(others + [path for path in changed_records if path not in latest and path not in held_records])
    left_alone = sorted(untracked)
    if paths:
        wanted = [item.strip().rstrip("/") for item in paths]
        pool = remaining + left_alone
        picked = [path for path in pool if any(path == w or path.startswith(w + "/") for w in wanted)]
        missing = [w for w in wanted if not any(path == w or path.startswith(w + "/") for path in pool)]
        if missing:
            raise CommitRefused("--path names no changed file: " + ", ".join(missing) + ". Nothing was committed.")
        left_alone = [path for path in pool if path not in picked]
        remaining = picked
    if held and not groups:
        raise CommitRefused("; ".join(entry["fix"] for entry in held) + " Nothing was committed.")
    if not groups and policy_files:         # no event commit to put them ahead of: they stay with the other changes
        remaining = sorted(remaining + policy_files)
        policy_files = []
    return Plan(people=sorted(groups.values(), key=lambda g: (g.first, g.email)), remaining=remaining,
                left_alone=left_alone, held=held, policy_files=policy_files)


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


def run(root: Path, policy: DecisionPolicy, *, final_message: str | None = None, dry_run: bool = False,
        as_me: bool = False, paths: list[str] | None = None, allow_env_actor: bool = False) -> dict:
    result = plan(root, policy, as_me=as_me, paths=paths, allow_env_actor=allow_env_actor)
    data = {"commits": [{"author": f"{p.name} <{p.email}>", "events": len(p.events), "files": p.files}
                        for p in result.people],
            "remaining": result.remaining, "left_alone": result.left_alone, "held": result.held, "dry_run": dry_run,
            "final_commit": None, "policy_files": result.policy_files, "policy_commit": None}
    if dry_run:
        return data
    if result.policy_files and result.people:
        data["policy_commit"] = _commit(root, result.policy_files,
                                        "Record the decision policy (config.yaml and Git settings)", None)
    for person, entry in zip(result.people, data["commits"]):
        entry["commit"] = _commit(root, person.files, _message(person), (person.name, person.email))
    if result.remaining and final_message:
        data["final_commit"] = _commit(root, result.remaining, final_message, None)
        data["remaining"] = []
    return data


def to_text(data: dict) -> str:
    if not data["commits"] and not data["remaining"] and not data.get("left_alone"):
        return "Nothing to commit: no uncommitted journal events or other changes (everything is already committed)."
    verb = "Would make" if data["dry_run"] else "Made"
    lines = [f"{verb} {len(data['commits'])} commit(s) for {len(data['commits'])} people, authored by each person "
             "(committer stays you):"] if data["commits"] else ["No uncommitted journal events."]
    for entry in data["commits"]:
        lines.append(f"  {entry.get('commit', '(dry run)')}  {entry['author']}  {entry['events']} event(s), "
                     f"{len(entry['files'])} file(s)")
    if data.get("policy_files"):
        lines.append(("Would commit" if data["dry_run"] else f"First commit {data.get('policy_commit')}:")
                     + " the policy files " + ", ".join(data["policy_files"])
                     + " (new in this repository), so the rules are on record before the events they govern.")
    if data["final_commit"]:
        lines.append(f"Final commit {data['final_commit']}: the other changes.")
    elif data["remaining"] and not data["commits"] and any(path.startswith(DIRECTORY + "/") for path in data["remaining"]):
        lines.append("No decision events yet, so this is the first commit of the policy files: run `decigraph commit "
                     "--final-message \"Start recording decisions\"` to commit " + ", ".join(data["remaining"][:8]) + ".")
    elif data["remaining"]:
        lines.append(f"{len(data['remaining'])} other changed file(s) left uncommitted (run again with "
                     "--final-message \"...\" to commit them as you): " + ", ".join(data["remaining"][:8]))
    for entry in data.get("held") or []:
        lines.append(f"Held back, not committed: {entry['events']} event(s) by {entry['person']} "
                     f"({len(entry['files'])} file(s)). {entry['fix']}")
    if data.get("left_alone"):
        lines.append(f"Left alone ({len(data['left_alone'])} untracked file(s) outside .decisions/; never swept into the "
                     "final commit; name them with --path to include them): " + ", ".join(data["left_alone"][:8]))
    lines.append("This only fixes who is named as author. Review still judges each event against its commit author.")
    return "\n".join(lines)
