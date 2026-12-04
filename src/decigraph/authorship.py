"""Who wrote a journal event, and when: checks of new events against the Git history that added them.

Hashes and chains (see ``verify``) show an event was not edited afterwards, but someone who computes
the hashes correctly can still hand-write an event naming another person. These checks tie each NEW
event file to the commit that added it:

* ``actor_commit_mismatch`` (error): the event's person (a human's id, or the person an agent acts for)
  is not the commit's AUTHOR (nor an identity the policy maps the author to: ``author_aliases``, ``identities``,
  .mailmap, a ``Co-authored-by`` trailer). The committer e-mail is NOT trusted: anyone can set it. Only raised
  when the commit added events by exactly one person; see below.
* ``commit_unsigned`` (error): the base policy sets ``require_signed_commits`` and the commit that added an event
  has no good signature (``git log --format=%G?`` is not ``G``).
* ``event_timestamp_skew`` (warning): an event is dated more than a day AFTER its commit's author/committer dates,
  or more than a day before them AND earlier than the event it follows in its chain or the base commit (backdated).
  One finding per commit. Timestamps are self-reported and untrusted.
* ``event_recorded_earlier`` (info): an event is dated more than a day before its commit but after its chain
  predecessor and the base commit: work that was committed late.
* Policy ``trusted_committers`` lists bots whose commits may carry events of anyone; those are not checked.
* ``actor_unchecked`` (warning): the event cannot be attributed. This happens when the adding commit
  was made by a known bot (an e-mail mapped to a login ending in "bot", or containing "[bot]"),
  when it is not in the history we have (shallow clone, merge commit), when one commit added events by
  more than one person (a squash: the commit has one author, the events have several), and for an agent
  with no person behind it. One finding per commit and reason, never one per event; it is only ``info`` when
  every person involved is mapped (``identities`` / ``author_aliases``).
* ``event_out_of_order`` (error): an event is dated before the event it follows in its decision's chain.
* ``event_in_future`` (warning): an event is dated more than a day ahead.
* ``legacy_event_added`` (warning): a new event uses schema 1.0, which has no hashes; only old tools write it.

Events only in the working tree (no commit yet) are not attributed.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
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
    mailmap_author: str = ""      # the author e-mail after .mailmap is applied
    author_time: int = 0          # epoch seconds
    committer_time: int = 0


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
                        f"--format={_MARK}%H{_SEP}%ae{_SEP}%ce{_SEP}%P{_SEP}%aE{_SEP}%at{_SEP}%ct",
                        f"{base_commit}..{head}", "--", prefix)
    except gitio.GitError:
        return {}, shallow
    found: dict[str, AddingCommit] = {}
    commit: AddingCommit | None = None
    for line in out.splitlines():
        if line.startswith(_MARK):
            fields = line[len(_MARK):].split(_SEP)
            commit = AddingCommit(fields[0], fields[1].lower(), fields[2].lower(), len(fields[3].split()),
                                  fields[4].lower(), int(fields[5] or 0), int(fields[6] or 0))
        elif commit is not None and line.startswith(prefix + "/") and line.endswith(".json"):
            found.setdefault(line.rsplit("/", 1)[-1], commit)
    return found, shallow


def _file_for(event: JournalEvent, files: dict[str, AddingCommit]) -> AddingCommit | None:
    suffix = f"_{event.event_id.removeprefix('evt_')}.json"
    return next((commit for name, commit in files.items() if name.endswith(suffix)), None)


_CO_AUTHOR = re.compile(r"<([^<>\s]+@[^<>\s]+)>")
# "U" (good signature, unknown key) proves nothing about who signed, so only a trusted-key "G" counts.
ACCEPTED_SIGNATURES = ("G",)


def _coauthors(root: str | Path, sha: str) -> set[str]:
    """E-mails named in Co-authored-by trailers of a commit."""
    try:
        out = gitio.run(root, "log", "-1", "--format=%(trailers:key=Co-authored-by,valueonly,separator=%x1f)", sha)
    except gitio.GitError:
        return set()
    return {m.group(1).lower() for m in _CO_AUTHOR.finditer(out)}


def _signature_status(root: str | Path, sha: str) -> str:
    try:
        return gitio.run(root, "log", "-1", "--format=%G?", sha).strip() or "N"
    except gitio.GitError:
        return "N"


def _window_side(event: JournalEvent, commit: AddingCommit) -> str | None:
    """'before' or 'after' when the event is dated more than a day outside the commit's dates, else None."""
    times = [t for t in (commit.author_time, commit.committer_time) if t]
    if not times:
        return None
    low = datetime.fromtimestamp(min(times), timezone.utc) - FUTURE_TOLERANCE
    high = datetime.fromtimestamp(max(times), timezone.utc) + FUTURE_TOLERANCE
    if event.timestamp < low:
        return "before"
    return "after" if event.timestamp > high else None


@dataclass
class SkewContext:
    """What makes an early-dated event suspicious: the chain it extends and the date of the merge-base commit."""
    base_time: datetime | None = None
    predecessor_time: dict[str, datetime] = field(default_factory=dict)    # event id -> date of the event it follows

    def backdated(self, event: JournalEvent) -> bool:
        """Dated before the event it follows in its own chain, or before the base commit existed."""
        previous = self.predecessor_time.get(event.event_id)
        return (previous is not None and event.timestamp < previous) or \
               (self.base_time is not None and event.timestamp < self.base_time)


def skew_context(root: str | Path, base_commit: str, base_events: list, new_events: list) -> SkewContext:
    """Build the SkewContext from the verified (hashed) base and new events."""
    context = SkewContext()
    try:
        context.base_time = datetime.fromtimestamp(
            int(gitio.run(root, "log", "-1", "--format=%ct", base_commit).strip()), timezone.utc)
    except (gitio.GitError, ValueError):
        pass
    by_hash = {item.file_hash: item for item in [*base_events, *new_events]}
    newest_base: dict[str, object] = {}
    for item in sorted(base_events, key=lambda i: (i.event.timestamp, i.event.event_id)):
        if item.primary:
            newest_base[item.primary] = item
    for item in new_events:
        predecessor = by_hash.get(item.event.prev_hash) if item.event.prev_hash else None
        if predecessor is None and item.primary:
            predecessor = newest_base.get(item.primary)
        if predecessor is not None and predecessor is not item:
            context.predecessor_time[item.event.event_id] = predecessor.event.timestamp
    return context


def _primaries(events) -> tuple[str, ...]:
    return tuple(dict.fromkeys(i for event in events for i in event.decision_ids[:1]))


def check_authorship(root: str | Path, base_commit: str, head: str | None, directory: str,
                     new_events: list[JournalEvent], policy: DecisionPolicy, skew: SkewContext | None = None):
    """Findings about who added each new event and when. At most one finding per commit and reason."""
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
    unchecked: dict[tuple[str, str], list[JournalEvent]] = {}
    squash_people: dict[tuple[str, str], set[str]] = {}

    def note(event: JournalEvent, key: str, why: str, people: set[str] | None = None) -> None:
        unchecked.setdefault((key, why), []).append(event)
        if people is not None:
            squash_people.setdefault((key, why), set()).update(people)

    for event in unlocated:
        if policy.require_signed_commits:
            findings.append(Finding(
                "commit_unsigned", "error",
                f"Journal event {event.event_id} ({event.action}) cannot be tied to a commit, so its signature "
                "cannot be checked (require_signed_commits is on). Fetch full history.", tuple(event.decision_ids[:1])))
        else:
            note(event, "", "no commit in the compared range adds it (shallow history or a merge commit)")
    for sha, group in by_commit.items():
        commit = group[0][1]
        label = sha[:8]
        if policy.require_signed_commits:
            status = _signature_status(root, sha)
            if status not in ACCEPTED_SIGNATURES:
                findings.append(Finding(
                    "commit_unsigned", "error",
                    f"Commit {label} added {len(group)} journal event(s) but has no good signature "
                    f"(git reports {status!r}) and require_signed_commits is on in the base policy.",
                    _primaries(event for event, _ in group)))
        sides = {event.event_id: _window_side(event, commit) for event, _ in group}
        # An event dated early but after the chain it extends and after the base commit is just work committed
        # late (info); one dated before either is backdated, and so is any event dated ahead of its commit.
        skewed = [event for event, _ in group if sides[event.event_id] == "after"
                  or (sides[event.event_id] == "before" and (skew is None or skew.backdated(event)))]
        recorded_earlier = [event for event, _ in group if sides[event.event_id] == "before" and event not in skewed]
        if skewed:
            findings.append(Finding(
                "event_timestamp_skew", "warning",
                f"{len(skewed)} journal event(s) added by commit {label} are dated "
                f"{min(e.timestamp for e in skewed).isoformat()} to {max(e.timestamp for e in skewed).isoformat()}, "
                "outside the commit's author and committer dates (plus a day), and not explained by late "
                "committing: backdated or post-dated. Event timestamps are self-reported.", _primaries(skewed)))
        if recorded_earlier:
            findings.append(Finding(
                "event_recorded_earlier", "info",
                f"{len(recorded_earlier)} journal event(s) in commit {label} were recorded more than a day before "
                "the commit was made (work committed late). They are dated after the event they follow and after "
                "the base commit, so nothing is wrong.", _primaries(recorded_earlier)))
        if policy.is_trusted_committer(commit.author_email) or policy.is_trusted_committer(commit.committer_email):
            continue
        author_ids = policy.persons_for(commit.author_email) | policy.persons_for(commit.mailmap_author)
        people = {person_of(event) for event, _ in group} - {None}
        coauthors: set[str] | None = None
        for event, _ in group:
            person = person_of(event)
            if person is None:
                note(event, sha, "the agent has no person it acts for")
            elif shallow and commit.parents == 0:
                note(event, sha, "the history is shallow, so the commit that added it is not known")
            elif is_bot(commit.author_email, policy):
                note(event, sha, f"commit {label} was made by a bot")
            elif person in author_ids:
                continue
            else:
                if coauthors is None:
                    coauthors = _coauthors(root, sha)
                if person in coauthors:
                    continue
                if len(people) > 1:
                    others = {p for p in people if p not in author_ids and p not in coauthors}
                    note(event, sha, f"commit {label} (by {commit.author_email}) added events by "
                                     f"{len(people)} different people, as a squash does", others)
                else:
                    findings.append(Finding(
                        "actor_commit_mismatch", "error",
                        f"Journal event {event.event_id} ({event.action}) names {person} "
                        f"({event.actor.display()}), but commit {label} that added it was authored by "
                        f"{commit.author_email}. The event may have been written by hand for someone else. "
                        "The committer e-mail is not trusted; if the author is the same person, map it under "
                        "author_aliases in config.yaml (on the base branch).",
                        tuple(event.decision_ids[:1])))
    for (key, why), events in unchecked.items():
        people = squash_people.get((key, why))
        mapped = people is not None and all(policy.is_mapped(person) for person in people)
        names = ", ".join(sorted({event.actor.display() for event in events}))
        findings.append(Finding(
            "actor_unchecked", "info" if mapped else "warning",
            f"{len(events)} journal event(s) ({names}) could not be tied to a commit author: {why}."
            + (" Every person involved is mapped in config.yaml, so this is informational." if mapped else
               " Map the people under identities or author_aliases in config.yaml to make this informational."),
            _primaries(events)))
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
    return [*check_authorship(root, base_commit, head, directory, [item.event for item in new_events], policy,
                              skew_context(root, base_commit, base_events, new_events)),
            *check_timestamps(base_events, new_events)]
