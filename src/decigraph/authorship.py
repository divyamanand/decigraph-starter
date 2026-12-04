"""Who wrote a journal event, and when: checks of new events against the Git history that added them.

Hashes and chains (see ``verify``) show an event was not edited afterwards, but someone who computes
the hashes correctly can still hand-write an event naming another person. These checks tie each NEW
event file to the commit that added it:

* ``actor_commit_mismatch`` (error): the event's person (a human's id, or the person an agent acts for)
  is neither the commit's author nor its committer. Only raised when the commit added events by exactly
  one person; see below.
* ``actor_unchecked`` (warning): the event cannot be attributed. This happens when the adding commit
  was made by a known bot (an e-mail mapped to a login ending in "bot", or containing "[bot]"),
  when it is not in the history we have (shallow clone, merge commit), when one commit added events by
  more than one person (a squash: the commit has one author, the events have several), and for an agent
  with no person behind it.
* ``event_out_of_order`` (error): an event is dated before the event it follows in its decision's chain.
* ``event_in_future`` (warning): an event is dated more than a day ahead.
* ``legacy_event_added`` (warning): a new event uses schema 1.0, which has no hashes; only old tools write it.

Events only in the working tree (no commit yet) are not attributed.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from decigraph import gitio
from decigraph.service.journal import JournalEvent
from decigraph.service.policy import DecisionPolicy

FUTURE_TOLERANCE = timedelta(days=1)
_MARK = "@@commit@@"
_SEP = "\x1f"


@dataclass(frozen=True)
class AddingCommit:
    sha: str
    author_email: str
    committer_email: str
    parents: int


def person_of(event: JournalEvent) -> str | None:
    """The git e-mail the event claims to speak for: a human's id, an agent's on_behalf_of (None when unknown)."""
    actor = event.actor
    if actor.kind == "human":
        return actor.id.lower()
    return actor.on_behalf_of.lower() if actor.on_behalf_of else None


def is_bot(email: str, policy: DecisionPolicy) -> bool:
    email = email.lower()
    login = (policy.github_login(email) or "").lower()
    return "[bot]" in email or login.endswith("bot")


def adding_commits(root: str | Path, base_commit: str, head: str, directory: str) -> tuple[dict[str, AddingCommit], bool]:
    """Map journal file name -> the commit in base_commit..head that added it. Also: is the repository shallow."""
    prefix = directory.strip("/") + "/journal"
    shallow = gitio.run(root, "rev-parse", "--is-shallow-repository").strip() == "true"
    try:
        out = gitio.run(root, "log", "--diff-filter=A", "--no-renames", "--name-only",
                        f"--format={_MARK}%H{_SEP}%ae{_SEP}%ce{_SEP}%P",
                        f"{base_commit}..{head}", "--", prefix)
    except gitio.GitError:
        return {}, shallow
    found: dict[str, AddingCommit] = {}
    commit: AddingCommit | None = None
    for line in out.splitlines():
        if line.startswith(_MARK):
            fields = line[len(_MARK):].split(_SEP)
            commit = AddingCommit(fields[0], fields[1].lower(), fields[2].lower(), len(fields[3].split()))
        elif commit is not None and line.startswith(prefix + "/") and line.endswith(".json"):
            found.setdefault(line.rsplit("/", 1)[-1], commit)
    return found, shallow


def _file_for(event: JournalEvent, files: dict[str, AddingCommit]) -> AddingCommit | None:
    suffix = f"_{event.event_id.removeprefix('evt_')}.json"
    return next((commit for name, commit in files.items() if name.endswith(suffix)), None)


def check_authorship(root: str | Path, base_commit: str, head: str | None, directory: str,
                     new_events: list[JournalEvent], policy: DecisionPolicy):
    """Findings (as (code, level, message, decision_ids)) about who added each new event."""
    from decigraph.review import Finding
    if head is None or not new_events:
        return []
    files, shallow = adding_commits(root, base_commit, head, directory)
    by_commit: dict[str, list[tuple[JournalEvent, AddingCommit]]] = {}
    unlocated: list[JournalEvent] = []
    for event in new_events:
        commit = _file_for(event, files)
        if commit is None:
            unlocated.append(event)
        else:
            by_commit.setdefault(commit.sha, []).append((event, commit))
    findings: list[Finding] = []

    def unchecked(event: JournalEvent, why: str) -> None:
        findings.append(Finding(
            "actor_unchecked", "warning",
            f"Journal event {event.event_id} ({event.action}) by {event.actor.display()} could not be tied to a "
            f"commit author: {why}.", tuple(event.decision_ids[:1])))

    for event in unlocated:
        unchecked(event, "no commit in the compared range adds it (shallow history or a merge commit)")
    for group in by_commit.values():
        commit = group[0][1]
        people = {person_of(event) for event, _ in group}
        for event, _ in group:
            person = person_of(event)
            if person is None:
                unchecked(event, "the agent has no person it acts for")
            elif shallow and commit.parents == 0:
                unchecked(event, "the history is shallow, so the commit that added it is not known")
            elif is_bot(commit.author_email, policy) or is_bot(commit.committer_email, policy):
                unchecked(event, f"commit {commit.sha[:8]} was made by a bot")
            elif person in (commit.author_email, commit.committer_email):
                continue
            elif len(people - {None}) > 1:
                unchecked(event, f"commit {commit.sha[:8]} (by {commit.author_email}) added events by "
                                 f"{len(people - {None})} different people, as a squash does")
            else:
                findings.append(Finding(
                    "actor_commit_mismatch", "error",
                    f"Journal event {event.event_id} ({event.action}) names {person} "
                    f"({event.actor.display()}), but commit {commit.sha[:8]} that added it was authored by "
                    f"{commit.author_email}. The event may have been written by hand for someone else.",
                    tuple(event.decision_ids[:1])))
    return findings


def check_timestamps(base_events: list, new_events: list, *, now: datetime | None = None):
    """event_out_of_order / event_in_future / legacy_event_added for the new events (HashedEvent lists)."""
    from decigraph.review import Finding
    now = now or datetime.now(timezone.utc)
    findings: list[Finding] = []
    by_hash = {item.file_hash: item for item in [*base_events, *new_events]}
    newest_base: dict[str, object] = {}
    for item in sorted(base_events, key=lambda i: (i.event.timestamp, i.event.event_id)):
        if item.primary:
            newest_base[item.primary] = item
    for item in new_events:
        event = item.event
        ids = tuple(event.decision_ids[:1])
        if item.legacy:
            findings.append(Finding(
                "legacy_event_added", "warning",
                f"Journal event {event.event_id} ({event.action}) uses the legacy schema 1.0, which has no "
                "hashes. Only old tools write it; a current decigraph writes schema 1.1.", ids))
        if event.timestamp - now > FUTURE_TOLERANCE:
            findings.append(Finding(
                "event_in_future", "warning",
                f"Journal event {event.event_id} ({event.action}) is dated {event.timestamp.isoformat()}, "
                "more than a day in the future.", ids))
        predecessor = by_hash.get(event.prev_hash) if event.prev_hash else None
        if predecessor is None and item.primary:
            predecessor = newest_base.get(item.primary)
        if predecessor is not None and predecessor is not item and event.timestamp < predecessor.event.timestamp:
            findings.append(Finding(
                "event_out_of_order", "error",
                f"Journal event {event.event_id} ({event.action}) is dated {event.timestamp.isoformat()}, before "
                f"the event it follows ({predecessor.event.event_id}, {predecessor.event.timestamp.isoformat()}). "
                "It was backdated or written by hand.", ids))
    return findings


def findings_for(root: str | Path, base_commit: str, head: str | None, directory: str, policy: DecisionPolicy,
                 base_events: list, new_events: list) -> list:
    """The single entry point review calls. Both event lists are ``verify.HashedEvent``s."""
    return [*check_authorship(root, base_commit, head, directory, [item.event for item in new_events], policy),
            *check_timestamps(base_events, new_events)]
