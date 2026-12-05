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
  The same code also covers the dates a signer cannot move together with the event: a commit whose committer date
  is earlier than its parent commit's (a chain backdated with matching ``GIT_*_DATE`` values), and, under
  ``require_signed_commits``, a GnuPG signature made later than the commit's own date (the signature packet
  carries the real time; SSH signatures carry none).
* ``event_recorded_earlier`` (info): an event is dated more than a day before its commit but after its chain
  predecessor and the base commit: work that was committed late.
* Policy ``trusted_committers`` lists bots whose commits may carry events of anyone; those are not checked.
* A person's platform-confirmed approval (``verify_approvals``, current at the head commit) excuses an event they
  did not author only when the commit's author is itself listed under ``author_aliases`` or ``trusted_committers``
  (H63); an unlisted author, such as an agent's ``noreply@anthropic.com``, stays ``actor_commit_mismatch``.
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


_AGENT_AUTHOR = re.compile(r"(?:^noreply@(?:anthropic\.com|openai\.com|github\.com|cursor\.(?:com|sh))$|\[bot\]@|"
                           r"^(?:claude|codex|copilot|cursor|devin|aider)[\w.+-]*@|@users\.noreply\.github\.com$)")


def looks_like_agent(email: str) -> bool:
    """A bot or agent commit address (noreply@anthropic.com, x[bot]@users.noreply.github.com, ...), as a hint only."""
    return bool(_AGENT_AUTHOR.search((email or "").strip().lower()))


def agent_onboarding(email: str, persons: list[str]) -> str:
    """What to tell someone whose agent commits as ``email``: the two ways to onboard it."""
    person = persons[0] if persons else "<the person it acts for>"
    return (f" {email} looks like an agent or bot address. Onboard it once, in a policy-only pull request that a "
            f"CODEOWNER of config.yaml approves: map it to the person it acts for (`author_aliases: {{{email}: "
            f"{person}}}`; then that person's events in its commits pass), or list a bot under `trusted_committers` "
            "together with require_signed_commits. Until then run the agent with that person's git identity "
            "(set user.email, in a separate commit per person), or have the person commit.")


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
    for name, merge in _merge_added(root, base_commit, head, prefix).items():
        found.setdefault(name, merge)
    return found, shallow


def _merge_added(root: str | Path, base_commit: str, head: str, prefix: str) -> dict[str, AddingCommit]:
    """Journal files a merge commit itself adds (new against every parent), e.g. the events ``repair`` wrote.

    A plain log shows nothing for a merge commit, so events committed with the merge (pm-guide: commit the
    repair events with the merge) looked as if no commit added them. ``-m`` lists one diff per parent; a file is the
    merge's own only when it is new against all of them.
    """
    try:
        out = gitio.run(root, "log", "-m", "--merges", "--diff-filter=A", "--no-renames", "--name-only",
                        f"--format={_MARK}%H{_SEP}%ae{_SEP}%ce{_SEP}%P{_SEP}%aE{_SEP}%at{_SEP}%ct",
                        f"{base_commit}..{head}", "--", prefix)
    except gitio.GitError:
        return {}
    entries: dict[str, list[set[str]]] = {}
    commits: dict[str, AddingCommit] = {}
    current: set[str] | None = None
    for line in out.splitlines():
        if line.startswith(_MARK):
            fields = line[len(_MARK):].split(_SEP)
            commits.setdefault(fields[0], AddingCommit(
                fields[0], fields[1].lower(), fields[2].lower(), len(fields[3].split()), fields[4].lower(),
                int(fields[5] or 0), int(fields[6] or 0)))
            current = set()
            entries.setdefault(fields[0], []).append(current)
        elif current is not None and line.startswith(prefix + "/") and line.endswith(".json"):
            current.add(line.rsplit("/", 1)[-1])
    found: dict[str, AddingCommit] = {}
    for sha, sets in entries.items():
        commit = commits[sha]
        if len(sets) < commit.parents:
            continue                     # a parent's diff was empty: nothing is new against every parent
        for name in set.intersection(*sets):
            found.setdefault(name, commit)
    return found


def _file_for(event: JournalEvent, files: dict[str, AddingCommit]) -> AddingCommit | None:
    suffix = f"_{event.event_id.removeprefix('evt_')}.json"
    return next((commit for name, commit in files.items() if name.endswith(suffix)), None)


_CO_AUTHOR = re.compile(r"<([^<>\s]+@[^<>\s]+)>")
# "U" (good signature, unknown key) proves nothing about who signed, so only a trusted-key "G" counts.
ACCEPTED_SIGNATURES = ("G",)
_SIGNER_EMAIL = re.compile(r"<([^<>\s]+@[^<>\s]+)>")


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


def _signature_identity(root: str | Path, sha: str) -> set[str]:
    """What names the signer of a commit: key fingerprint, key id and signer e-mail/name, lowercased."""
    try:
        out = gitio.run(root, "log", "-1", f"--format=%GF{_SEP}%GK{_SEP}%GS", sha)
    except gitio.GitError:
        return set()
    found: set[str] = set()
    for part in out.rstrip("\n").split(_SEP):
        part = part.strip().lower()
        if not part:
            continue
        found.add(part.replace(" ", ""))
        found.update(m.group(1) for m in _SIGNER_EMAIL.finditer(part))
    return found


def _key_match(identities: set[str], keys) -> bool:
    for key in keys:
        for ident in identities:
            if ident == key or (len(key) >= 16 and ident.endswith(key)) or (len(ident) >= 16 and key.endswith(ident)):
                return True
    return False


def confirmed_persons(policy: DecisionPolicy, platform) -> set[str]:
    """Person e-mails whose current GitHub approval at head the platform confirms (only with verify_approvals)."""
    if not policy.verify_approvals or platform is None or not getattr(platform, "token", ""):
        return set()
    from decigraph import approvals_check
    from decigraph.platform_github import PlatformError
    try:
        report = approvals_check.fetch_approvers(platform.repo, platform.pr_number, platform.token,
                                                 platform.head_sha, api_url=platform.api_url)
    except PlatformError:
        return set()
    logins = {login.lower() for login in report.approvers}
    return {email for email, login in policy.identities.items() if login.lower() in logins}


NEXT_STEPS = (
    " What to do: (1) if the author is the same person under another address (GitHub noreply or web-UI commits), "
    "add `author_aliases: {<author e-mail>: <person>}` to config.yaml in a separate commit on the base branch, "
    "reviewed by an owner; (2) if an agent acted for one person but another person committed, run the agent with "
    "DECIGRAPH_ACTOR=human:<the committer's e-mail> (or set the git user.email to the person it acts for) so the "
    "event and the commit author agree; (3) for pair/mob/squash work, put each person's events in a separate commit "
    "by that person, or list a bot under trusted_committers, or turn on verify_approvals so GitHub confirms the "
    "person's approval, or map signing_keys and sign the commit with that person's key."
)


SIGNER_NEXT_STEPS = (
    " What to do: (1) the author rebased, amended or cherry-picked and a different key signed: have the AUTHOR "
    "re-sign each commit with their own key (`git rebase --exec 'git commit --amend --no-edit -S' <base>` then "
    "force-push); a maintainer's rebase signs with the maintainer's key and cannot fix it; (2) the commit was made "
    "or merged in GitHub's web UI (GitHub's web-flow key signed it): redo the change locally with your own key, or "
    "have an owner add GitHub's key to that author's signing_keys in a policy-only pull request; (3) it is the "
    "author's own second key: add it to signing_keys on the base branch. See docs/ci-signing.md."
)


_VALIDSIG = re.compile(r"^\[GNUPG:\] VALIDSIG \S+ \S+ (\d+)\b", re.M)


def parse_signature_time(raw: str) -> datetime | None:
    """The time a GnuPG signature was made, from ``verify-commit --raw`` output (the VALIDSIG status line)."""
    match = _VALIDSIG.search(raw or "")
    if match is None:
        return None
    try:
        return datetime.fromtimestamp(int(match.group(1)), timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


def _signature_time(root: str | Path, sha: str) -> datetime | None:
    """When the commit's GnuPG signature was made (None for SSH signatures, which carry no time, or on any failure)."""
    import subprocess
    try:
        done = subprocess.run(["git", "-C", str(root), "verify-commit", "--raw", sha], capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return parse_signature_time(done.stderr + done.stdout)


def _parent_time(root: str | Path, sha: str) -> datetime | None:
    """The newest committer date among the commit's parents (None for a root commit)."""
    try:
        out = gitio.run(root, "log", "--no-walk", "--format=%ct", f"{sha}^@")
    except gitio.GitError:
        return None
    times = [int(line) for line in out.split() if line.isdigit()]
    return datetime.fromtimestamp(max(times), timezone.utc) if times else None


def _parent_author_time(root: str | Path, sha: str) -> datetime | None:
    """The newest AUTHOR date among the commit's parents (None for a root commit)."""
    try:
        out = gitio.run(root, "log", "--no-walk", "--format=%at", f"{sha}^@")
    except gitio.GitError:
        return None
    times = [int(line) for line in out.split() if line.isdigit()]
    return datetime.fromtimestamp(max(times), timezone.utc) if times else None


def _author_date_findings(root, policy, commit: AddingCommit, label: str, events: list, *, parent_check: bool) -> list:
    """event_timestamp_skew for the AUTHOR date, which a committer-date check cannot see: the author date earlier than
    the parent commit's author date, and an author date and committer date that disagree about when the commit was
    made (one of them was set by hand, or the commit was rebased or cherry-picked: the message says so)."""
    from decigraph.review import Finding
    if not (commit.author_time and commit.committer_time):
        return []
    tolerance = max(policy.clock_skew, FUTURE_TOLERANCE)
    authored = datetime.fromtimestamp(commit.author_time, timezone.utc)
    committed = datetime.fromtimestamp(commit.committer_time, timezone.utc)
    ids = _primaries(events)
    if parent_check:
        parent = _parent_author_time(root, commit.sha)
        if parent is not None and authored < parent - tolerance:
            return [Finding(
                "event_timestamp_skew", "warning",
                f"Commit {label} added {len(events)} journal event(s) but its author date ({authored.isoformat()}) is "
                f"earlier than its parent commit's author date ({parent.isoformat()}): a commit authored in the past "
                "on top of newer history. Author dates are self-reported (GIT_AUTHOR_DATE); compare with when the "
                "push or the pull request really happened.", ids)]
    near_author = [e for e in events if abs(e.timestamp - authored) <= tolerance]
    if committed - authored > tolerance and near_author and len(near_author) == len(events):
        return [Finding(
            "event_timestamp_skew", "warning",
            f"Commit {label} was authored {authored.isoformat()} but committed {committed.isoformat()}, and its "
            f"{len(events)} journal event(s) are dated with the author date, not the day they were committed. A "
            "rebase or cherry-pick explains this; so does a hand-set GIT_AUTHOR_DATE that backdates the events. "
            "Compare with when the push or the pull request really happened.", ids)]
    return []


def _commit_date_findings(root, policy, commit: AddingCommit, label: str, events: list, signed_by, *,
                          parent_check: bool = True) -> list:
    """event_timestamp_skew for dates the author cannot move together with the event: the committer date against the
    parent commit's, and the real GnuPG signature time against the committer date."""
    from decigraph.review import Finding
    found = []
    tolerance = policy.clock_skew
    ids = _primaries(events)
    if commit.committer_time:
        stamp = datetime.fromtimestamp(commit.committer_time, timezone.utc)
        parent = _parent_time(root, commit.sha) if parent_check else None
        if parent is not None and stamp < parent - tolerance:
            found.append(Finding(
                "event_timestamp_skew", "warning",
                f"Commit {label} added {len(events)} journal event(s) but is dated {stamp.isoformat()}, earlier than "
                f"its parent commit ({parent.isoformat()}): a chain written now and dated into the past, with Git "
                "dates set to match. Commit dates are self-reported; compare with when the push or the pull "
                "request really happened.", ids))
        if policy.require_signed_commits:
            status, _ = signed_by()
            if status in ACCEPTED_SIGNATURES:
                made = _signature_time(root, commit.sha)
                if made is not None and made - stamp > tolerance:
                    found.append(Finding(
                        "event_timestamp_skew", "warning",
                        f"Commit {label} is dated {stamp.isoformat()} but its GnuPG signature was made "
                        f"{made.isoformat()}, after the date it claims: the commit date was set by hand "
                        "(backdated). The signature time is the one date the committer's clock cannot "
                        "rewrite.", ids))
    return found


def _window_side(event: JournalEvent, commit: AddingCommit) -> str | None:
    """'before' or 'after' when the event is dated more than a day outside the commit's dates, else None."""
    times = [t for t in (commit.author_time, commit.committer_time) if t]
    if not times:
        return None
    low = datetime.fromtimestamp(min(times), timezone.utc) - FUTURE_TOLERANCE
    high = datetime.fromtimestamp(max(times), timezone.utc) + FUTURE_TOLERANCE
    if commit.author_time and event.timestamp < datetime.fromtimestamp(commit.author_time, timezone.utc) - FUTURE_TOLERANCE:
        return "before"        # the AUTHOR date is the later one: a committer date set back to the event cannot hide it
    if event.timestamp < low:
        return "before"
    return "after" if event.timestamp > high else None


def _committer_date_masks(event: JournalEvent, commit: AddingCommit) -> bool:
    """The committer date sits next to the event but the AUTHOR date is more than a day later: the committer date was
    set back to match the event (GIT_COMMITTER_DATE) and the author date, which was left alone, shows it."""
    if not (commit.author_time and commit.committer_time):
        return False
    authored = datetime.fromtimestamp(commit.author_time, timezone.utc)
    committed = datetime.fromtimestamp(commit.committer_time, timezone.utc)
    return event.timestamp < authored - FUTURE_TOLERANCE and abs(event.timestamp - committed) <= FUTURE_TOLERANCE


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


def unchecked_hint(why: str) -> str:
    """What to do about an event that could not be attributed, by the reason it could not."""
    if "no person it acts for" in why:
        return ("The actor (a bot or an agent without a git identity) names no person, so there is nobody to check "
                "the commit author against. Run it as a person (`DECIGRAPH_ACTOR=human:<e-mail>`, or set "
                "`git config user.email` for the agent so it acts on behalf of that user), or commit its events "
                "from a `trusted_committers` bot with `require_signed_commits`. Fetching more history does not help.")
    return "Fetch full history (fetch-depth: 0) so every event can be attributed."


def check_authorship(root: str | Path, base_commit: str, head: str | None, directory: str,
                     new_events: list[JournalEvent], policy: DecisionPolicy,
                     skew: SkewContext | None = None, *, confirmed: set[str] | frozenset[str] = frozenset(),
                     working_tree: bool = False):
    """Findings about who added each new event and when. Each event is judged on its own.

    An event by a person other than the commit's author is an error unless the commit is by a trusted
    committer, the platform confirmed that person's approval, the commit is signed by that person's key
    (``signing_keys``), or an alias-mapped ``Co-authored-by`` trailer names them.
    ``working_tree``: events that are in no commit yet are skipped (they are only attributed once committed).
    """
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

    def note(event: JournalEvent, key: str, why: str) -> None:
        unchecked.setdefault((key, why), []).append(event)

    for event in unlocated:
        if working_tree:
            if shallow:
                note(event, "", "the history is shallow, so there is no git history to attribute it to a commit author")
        elif policy.require_signed_commits:
            findings.append(Finding(
                "commit_unsigned", "error",
                f"Journal event {event.event_id} ({event.action}) cannot be tied to a commit, so its signature "
                "cannot be checked (require_signed_commits is on). Fetch full history.", tuple(event.decision_ids[:1])))
        else:
            note(event, "", "no commit in the compared range adds it (shallow history or a merge commit)")
    for sha, group in by_commit.items():
        commit = group[0][1]
        label = sha[:8]
        trusted = policy.is_trusted_committer(commit.author_email) or policy.is_trusted_committer(commit.committer_email)
        author_ids = policy.persons_for(commit.author_email) | policy.persons_for(commit.mailmap_author)
        signature: list = []          # lazily [status, signer identities]

        def signed_by(sha=sha, signature=signature) -> tuple[str, set[str]]:
            if not signature:
                status = _signature_status(root, sha)
                signature.extend([status, _signature_identity(root, sha) if status in ACCEPTED_SIGNATURES else set()])
            return signature[0], signature[1]

        if policy.require_signed_commits:
            status, signer = signed_by()
            if status not in ACCEPTED_SIGNATURES:
                findings.append(Finding(
                    "commit_unsigned", "error",
                    f"Commit {label} added {len(group)} journal event(s) but has no good signature "
                    f"(git reports {status!r}) and require_signed_commits is on in the base policy.",
                    _primaries(event for event, _ in group)))
            elif policy.signing_keys and not trusted:
                author_keys = policy.keys_for(author_ids)
                if not _key_match(signer, author_keys):
                    why = ("the base policy's signing_keys lists no key for the author" if not author_keys
                           else "it is not one of the keys signing_keys lists for the author")
                    findings.append(Finding(
                        "signer_mismatch", "error",
                        f"Commit {label} by {commit.author_email} is signed by "
                        f"{', '.join(sorted(signer)) or 'an unknown key'}, but {why}. A good signature by someone "
                        "else's key does not make the commit the author's." + SIGNER_NEXT_STEPS,
                        _primaries(event for event, _ in group)))
        sides = {event.event_id: _window_side(event, commit) for event, _ in group}
        # An event dated early but after the chain it extends and after the base commit is just work committed
        # late (info); one dated before either is backdated, and so is any event dated ahead of its commit.
        skewed = [event for event, _ in group if sides[event.event_id] == "after"
                  or (sides[event.event_id] == "before" and (skew is None or skew.backdated(event)
                                                          or _committer_date_masks(event, commit)))]
        recorded_earlier = [event for event, _ in group if sides[event.event_id] == "before" and event not in skewed]
        # One date finding per commit: the parent-date check only speaks when the event window did not already.
        dated = _commit_date_findings(root, policy, commit, label, [event for event, _ in group], signed_by,
                                      parent_check=not skewed)
        findings.extend(dated)
        if not skewed and not dated:
            findings.extend(_author_date_findings(root, policy, commit, label, [event for event, _ in group],
                                                  parent_check=True))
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
        if trusted:
            continue
        # H63: a platform-confirmed approval of the named person (at the head commit) excuses an event the author
        # did not write only when the author is itself a listed identity (author_aliases or trusted_committers):
        # otherwise a bot could forge events in the names of two people who merely approved the pull request.
        author_known = any(policy.is_alias_mapped(address)
                           for address in (commit.author_email, commit.mailmap_author) if address)
        coauthors: set[str] | None = None
        foreign: dict[str, list[JournalEvent]] = {}
        approved_not_excused: set[str] = set()
        for event, _ in group:
            person = person_of(event)
            if person is None:
                note(event, sha, "the agent has no person it acts for")
            elif shallow and commit.parents == 0:
                note(event, sha, "the history is shallow, so the commit that added it is not known")
            elif person in author_ids or (person in confirmed and author_known):
                continue
            else:
                if person in confirmed:
                    approved_not_excused.add(person)
                if policy.is_alias_mapped(person):
                    if coauthors is None:
                        coauthors = _coauthors(root, sha)
                    if person in coauthors:
                        continue
                keys = policy.keys_for({person})
                if keys:
                    status, signer = signed_by()
                    if status in ACCEPTED_SIGNATURES and _key_match(signer, keys):
                        continue
                foreign.setdefault(person, []).append(event)
        if foreign:
            every = [event for events in foreign.values() for event in events]
            who = "; ".join(f"{person} ({', '.join(sorted({e.actor.display() for e in events}))})"
                            for person, events in sorted(foreign.items()))
            ids = ", ".join(f"{event.event_id} {event.action}" for event in every[:3]) + (" ..." if len(every) > 3 else "")
            findings.append(Finding(
                "actor_commit_mismatch", "error",
                f"{len(every)} journal event(s) ({ids}) name {who}, but commit "
                f"{label} that added them was authored by {commit.author_email}, who is not that person. They may "
                "have been written by hand for someone else. The committer e-mail and Co-authored-by trailers "
                "are not trusted." + NEXT_STEPS
                + (agent_onboarding(commit.author_email, sorted(foreign)) if looks_like_agent(commit.author_email) else "")
                + (
                    " " + ", ".join(sorted(approved_not_excused)) + " approved the pull request on GitHub, but that "
                    "approval only excuses events in a commit whose author is listed under author_aliases or "
                    "trusted_committers in the base config.yaml (otherwise a bot could write events in the names of "
                    "people who merely approved the change): the author here is " + commit.author_email + "."
                    if approved_not_excused else ""),
                _primaries(every)))
    for (key, why), events in unchecked.items():
        names = ", ".join(sorted({event.actor.display() for event in events}))
        findings.append(Finding(
            "actor_unchecked", "warning",
            f"{len(events)} journal event(s) ({names}) could not be tied to a commit author: {why}. "
            + unchecked_hint(why), _primaries(events)))
    return findings


def check_timestamps(base_events: list, new_events: list, *, now: datetime | None = None,
                     skew: timedelta = timedelta(minutes=5)):
    """event_out_of_order / event_in_future / legacy_event_added for the new events (HashedEvent lists)."""
    from decigraph.review import Finding
    now = now or datetime.now(timezone.utc)
    findings: list[Finding] = []
    by_hash = {item.file_hash: item for item in [*base_events, *new_events]}
    newest_base: dict[str, object] = {}
    for item in sorted(base_events, key=lambda i: (i.event.timestamp, i.event.event_id)):
        if item.primary:
            newest_base[item.primary] = item
    newest_all: dict[str, object] = {}
    for item in sorted([*base_events, *new_events], key=lambda i: (i.event.timestamp, i.event.event_id)):
        if item.primary:
            newest_all[item.primary] = item
    for item in new_events:
        event = item.event
        ids = tuple(event.decision_ids[:1])
        if item.legacy:
            newest_here = bool(item.primary) and newest_all.get(item.primary) is item
            findings.append(Finding(
                "legacy_event_added", "error" if newest_here else "warning",
                f"Journal event {event.event_id} ({event.action}) uses the legacy schema 1.0, which has no "
                "hashes. Only old tools write it; a current decigraph writes schema 1.1."
                + (" It is the newest event of its decision, so it decides the decision's current state and cannot "
                   "be verified: a hashless event could hide a fabricated accepted decision. Re-record it with a "
                   "current decigraph." if newest_here else ""), ids))
        if event.timestamp - now > FUTURE_TOLERANCE:
            findings.append(Finding(
                "event_in_future", "warning",
                f"Journal event {event.event_id} ({event.action}) is dated {event.timestamp.isoformat()}, "
                "more than a day in the future.", ids))
        predecessor = by_hash.get(event.prev_hash) if event.prev_hash else None
        if predecessor is None and item.primary:
            predecessor = newest_base.get(item.primary)
        if predecessor is not None and predecessor is not item and event.timestamp < predecessor.event.timestamp:
            if predecessor.event.timestamp - event.timestamp <= skew:
                findings.append(Finding(
                    "event_clock_skew", "info",
                    f"Journal event {event.event_id} ({event.action}) is dated {event.timestamp.isoformat()}, "
                    f"slightly before the event it follows ({predecessor.event.event_id}), within the clock-skew "
                    "tolerance (policy clock_skew_tolerance_minutes). Colleagues' clocks differ; not an error.", ids))
                continue
            findings.append(Finding(
                "event_out_of_order", "error",
                f"Journal event {event.event_id} ({event.action}) is dated {event.timestamp.isoformat()}, before "
                f"the event it follows ({predecessor.event.event_id}, {predecessor.event.timestamp.isoformat()}). "
                "It was backdated or written by hand.", ids))
    return findings


def findings_for(root: str | Path, base_commit: str, head: str | None, directory: str, policy: DecisionPolicy,
                 base_events: list, new_events: list, *, platform=None) -> list:
    """The single entry point review calls. Both event lists are ``verify.HashedEvent``s.

    With no ``head`` (a review of the working tree) the commits base..HEAD are still attributed, so the bare
    form agrees with the Action; events that are in no commit yet are skipped.
    """
    confirmed = confirmed_persons(policy, platform) if new_events else set()
    return [*check_authorship(root, base_commit, head or "HEAD", directory, [item.event for item in new_events],
                              policy, skew_context(root, base_commit, base_events, new_events), confirmed=confirmed,
                              working_tree=head is None),
            *check_timestamps(base_events, new_events, skew=policy.clock_skew)]
