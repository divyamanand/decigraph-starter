"""Review of decision changes between two points in Git history.

Used by the pull-request check: it compares the decision graph on the base with
the graph after the change and reports what is new, what conflicts, and which
decisions govern the code that was touched.
"""
from __future__ import annotations

import dataclasses
import json
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable
from pathlib import Path

from decigraph import authorship, candidates, codeowners, correction, gitio, index_cache, journal_witness, layout, meta_files, verify
from decigraph.integrity import content_hash
from decigraph.diagnose import has_conflict_markers, unreadable_reason
from decigraph import paths as scope_paths
from decigraph.graph.merge import MergeAnalyzer
from decigraph.graph.engine import relationship_projection, connected_groups
from decigraph.graph.review_impact import ReviewImpact, review_impact
from decigraph.graph.models import Edge
from decigraph.graph.validation import GraphValidator
from decigraph.repositories.markdown import parse_markdown
from decigraph.review_policy import FAIL_LEVELS
from decigraph.schema import Decision
from decigraph.service.errors import InvalidConfig, PolicyViolation
from decigraph.service.journal import JournalEvent
from decigraph.service.policy import CONFIG_FILENAME, RETIRE_VOTE, DecisionPolicy, union_scope

# The one place that defines which warnings `--fail-on tamper` treats as tampering. Anything not listed
# here (notably an agent-accepted decision nobody has confirmed yet) stays a plain warning.
TAMPER_CODE_DOCS = {
    "conflict_link_removed": "A conflicts_with link between two accepted decisions was removed, which can make a failure vanish.",
    "policy_changed": "The policy file changed in a way that is not a clear weakening; a person should read the diff.",
    "legacy_event_added": "A journal event without hash-chain fields was added, bypassing the chain.",
    "actor_unchecked": "A recorded actor could not be checked against the policy or the platform.",
    "correction_meaning_may_change": "A `correct` event changed an accepted decision's text in a way that may change its meaning (a number, a negation, a different word, or more words than a typo fix); a person should read the old and new text shown in the review.",
    "event_timestamp_skew": "A journal event is dated after the commit that added it, or before its chain predecessor or the base commit (backdated or post-dated).",
}
TAMPER_WARNING_CODES = frozenset(TAMPER_CODE_DOCS)
MARKER = "<!-- decigraph-review -->"
_TICK = chr(96)


@dataclass
class State:
    decisions: dict[str, Decision] = field(default_factory=dict)
    edges: dict[str, Edge] = field(default_factory=dict)
    events: list[JournalEvent] = field(default_factory=list)
    unreadable: list[str] = field(default_factory=list)
    unreadable_reasons: dict[str, str] = field(default_factory=dict)
    # Record files that still hold git conflict markers (H48): a merge was staged without resolving it.
    conflicted: list[str] = field(default_factory=list)
    # Files under decisions/, journal/ or graph/ that are not records (see decigraph.layout): path -> git blob id.
    stray: dict[str, str] = field(default_factory=dict)
    # Canonical content hashes of the record files as read: decision id and event id -> hash.
    decision_hashes: dict[str, str] = field(default_factory=dict)
    event_hashes: dict[str, str] = field(default_factory=dict)
    edge_hashes: dict[str, str] = field(default_factory=dict)
    # event id -> every journal file that holds it, for an id found in more than one file (a copied event).
    duplicate_events: dict[str, list[str]] = field(default_factory=dict)
    event_paths: dict[str, str] = field(default_factory=dict)
    # Where the parse cache for this repository lives (None: parse every file).
    cache_root: Path | None = None

    def hashed_events(self) -> list[verify.HashedEvent]:
        return [verify.HashedEvent(event, self.event_hashes[event.event_id]) for event in self.events]


@dataclass(frozen=True)
class Finding:
    code: str
    level: str  # "error", "conflict", "warning" or "info"
    message: str
    decision_ids: tuple[str, ...] = ()
    path: str | None = None
    new: bool = True  # False when the same problem already exists on the base
    count: int = 1    # more than 1 for a grouped finding standing for that many identical ones


@dataclass(frozen=True)
class DecisionChange:
    decision: Decision
    change: str  # "added", "changed" or "removed"
    before_status: str | None
    after_status: str | None
    by: str


@dataclass(frozen=True)
class CorrectionView:
    decision_id: str
    title: str
    by: str                                   # actors of the correct events, oldest first
    reasons: tuple[str, ...]
    fields: tuple[tuple[str, str, str], ...]  # (field, old text, new text)
    signals: tuple[str, ...]


@dataclass
class ReviewReport:
    base: str
    head: str
    findings: list[Finding] = field(default_factory=list)
    changes: list[DecisionChange] = field(default_factory=list)
    edges_added: list[Edge] = field(default_factory=list)
    edges_removed: list[Edge] = field(default_factory=list)
    governed: list[tuple[str, list[Decision]]] = field(default_factory=list)
    titles: dict[str, str] = field(default_factory=dict)
    touched: set[str] = field(default_factory=set)
    # Old and new text of every accepted decision whose text was corrected in this change (H24).
    corrections: list[CorrectionView] = field(default_factory=list)
    # True when history was too shallow to find the common ancestor, so the base tip was used instead.
    shallow: bool = False
    # The commit the comparison started from, when it is not the tip of the base ref.
    merge_base: str | None = None
    # For every decision accepted in this change: the other accepted decisions covering its scope or topic (a person reads them).
    covering: list[candidates.Covering] = field(default_factory=list)
    impact: ReviewImpact | None = None
    formal: dict | None = None

    def count(self, level: str, *, new_only: bool = True) -> int:
        return sum(1 for finding in self.findings if finding.level == level and (finding.new or not new_only))

    def failed(self, fail_on: str = "conflicts") -> bool:
        levels = FAIL_LEVELS[fail_on]
        return any(finding.new and (finding.level in levels
                                    or (fail_on == "tamper" and finding.level == "warning"
                                        and finding.code in TAMPER_WARNING_CODES))
                   for finding in self.findings)


def _kind(relative: str, *, symlink: bool = False) -> str | None:
    return layout.classify(relative, symlink=symlink)


def _absorb(state: State, kind: str, shown_path: str, text: str) -> None:
    if has_conflict_markers(text):
        state.conflicted.append(shown_path)
    stem = shown_path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    try:
        if kind == "decision":
            decision = (index_cache.parse_decision(state.cache_root, text) if state.cache_root is not None
                        else parse_markdown(text))
            if decision.id != stem:
                raise ValueError("file name does not match the decision ID")
            state.decisions[decision.id] = decision
            state.decision_hashes[decision.id] = content_hash(text)
        elif kind == "edge":
            edge = Edge.model_validate(json.loads(text))
            if edge.edge_id != stem:
                raise ValueError("file name does not match the edge ID")
            state.edges[edge.edge_id] = edge
            state.edge_hashes[edge.edge_id] = content_hash(text)
        else:
            event = JournalEvent.model_validate(json.loads(text))
            if event.event_id in state.event_paths:
                state.duplicate_events.setdefault(event.event_id, [state.event_paths[event.event_id]]).append(shown_path)
            state.event_paths.setdefault(event.event_id, shown_path)
            state.events.append(event)
            state.event_hashes[event.event_id] = content_hash(text)
    except Exception:
        state.unreadable.append(shown_path)
        state.unreadable_reasons[shown_path] = unreadable_reason(text, kind)


def worktree_state(root: str | Path, directory: str = ".decisions") -> State:
    """Records as they are on disk; unparseable files are listed, not raised."""
    # Integrity findings come from the bytes of the files, never from a parse-cache answer (a poisoned or stale
    # cache entry must not be able to hide a hand edit), so nothing here uses the cache.
    state = State(cache_root=None)
    base = Path(root) / directory
    if not base.is_dir():
        return state
    for path in sorted(base.rglob("*")):
        relative = path.relative_to(base).as_posix()
        kind = _kind(relative, symlink=path.is_symlink())
        if kind is None or path.is_dir() and not path.is_symlink():
            continue
        if kind == "stray":
            state.stray[f"{directory}/{relative}"] = layout.blob_id_of(path)
            continue
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            state.unreadable.append(f"{directory}/{relative}")
            continue
        _absorb(state, kind, f"{directory}/{relative}", text)
    index_cache.flush(root, prune=True)
    state.events = [item.event for item in verify.ordered(state.hashed_events())]
    return state


def _statuses(state: State) -> dict[str, str]:
    return {identifier: getattr(decision.status, "value", decision.status) for identifier, decision in state.decisions.items()}


def verify_worktree(root: str | Path, directory: str = ".decisions") -> verify.VerifyResult:
    """Whole-history integrity check of the records on disk (see decigraph.verify)."""
    state = worktree_state(root, directory)
    titles = {identifier: decision.title for identifier, decision in state.decisions.items()}
    from decigraph import approval_evidence, merge_driver, quorum
    from decigraph.service.policy import DecisionPolicy
    config_problem = None
    try:
        policy = DecisionPolicy.load(Path(root) / directory)
    except Exception as error:
        policy = DecisionPolicy()
        config_problem = f"{directory}/{CONFIG_FILENAME} cannot be used: {error}"
    from decigraph.merge_evidence import MergeEvidence
    lookup = approval_evidence.snapshot_lookup(root, directory, states=(state,))
    evidence = MergeEvidence(lookup, policy.required_approvals,
                             historical_policy=lambda: quorum.policy_history(root, directory))
    result = verify.verify_history(state.hashed_events(), state.decision_hashes, titles, state.unreadable,
                                   sorted(state.stray), policy.clock_skew,
                                   merge_parents=merge_driver.unrepaired_parents(Path(root) / directory, state.decision_hashes),
                                   statuses=_statuses(state), evidence=evidence)
    for path in state.conflicted:
        result.issues.append(verify.Issue("conflict_markers", "error", verify.conflict_message(path), path=path))
    for event_id, paths in sorted(state.duplicate_events.items()):
        result.issues.append(verify.Issue("journal_duplicate_event", "error", verify.duplicate_event_message(event_id, paths),
                                          path=paths[-1]))
    result.issues.extend(verify.approval_issues(state.decisions))
    # H23: the quorum cross-check (approvals vs journal, approvers, no self-approval, agent-accept ban).
    result.issues.extend(quorum.check_accepted(
        state.decisions, state.events, policy, required_at=quorum.required_history(root, directory),
        policy_at=quorum.policy_history(root, directory, defaults_before_first=True),
        approval_lookup=lookup, event_hashes=state.event_hashes).issues)
    result.issues.extend(verify.edge_issues(state.edges, state.edge_hashes, state.hashed_events(), titles))
    result.issues.extend(replay_issues(root, directory, state, policy))
    if config_problem:
        result.issues.append(verify.Issue("policy_invalid", "error", config_problem, path=f"{directory}/{CONFIG_FILENAME}"))
    hidden = meta_files.hidden_record_kinds(root, directory)
    if hidden:
        result.issues.append(verify.Issue("decision_meta_file_changed", "error", meta_files.hidden_message(hidden, directory),
                                          path=f"{directory}/.gitignore"))
    for name in journal_witness.edited(root, Path(root) / directory / "journal"):
        result.issues.append(verify.Issue(
            "journal_event_edited", "error",
            f"Journal event {name} was edited after this clone wrote it (its content hash differs from the one "
            "recorded when it was written). Journal events are append-only; restore the file from Git.",
            path=f"{directory}/journal/{name}"))
    return result


def check_ref(ref: str) -> None:
    """Refuse names Git would read as an option or that cannot be a ref."""
    if not ref or ref.startswith("-") or any(char in ref for char in "\n\0 "):
        raise ValueError(f"{ref!r} is not a usable branch or commit name")


def state_at(root: str | Path, ref: str, directory: str = ".decisions") -> State:
    """Records as committed at a Git ref. "root" may be a subfolder of the repository."""
    check_ref(ref)
    state = State(cache_root=None)       # raw parse, like worktree_state: see there
    directory = directory.strip("/")
    # ls-tree takes paths relative to "root", but "ref:path" needs them from the top of the repository.
    top = gitio.run(root, "rev-parse", "--show-prefix").strip() + directory + "/"
    # Object ids come with the listing: asking cat-file for "ref:path" makes Git walk the folder for every
    # file (quadratic with thousands of records), while an object id is one lookup.
    listing = gitio.run(root, "ls-tree", "-r", "--full-name", "-z", ref, "--", directory)
    wanted: list[tuple[str, str, str, str]] = []
    for entry in listing.split("\0"):
        meta, _, name = entry.partition("\t")
        fields = meta.split(" ")
        if len(fields) != 3 or not name.startswith(top):
            continue
        mode = fields[0]
        kind = _kind(name[len(top):], symlink=mode == "120000")
        if kind is None:
            continue
        shown = f"{directory}/{name[len(top):]}"
        if "\n" in name:
            state.unreadable.append(shown)   # cannot be asked for in a line-based batch, and is never ours
            continue
        if kind == "stray":
            state.stray[shown] = fields[2]
            continue
        wanted.append((name, shown, kind, fields[2]))
    if not wanted:
        return state
    request = "".join(f"{object_id}\n" for _, _, _, object_id in wanted).encode("utf-8")
    output = gitio.run_bytes(root, "cat-file", "--batch", stdin=request)
    position = 0
    for _, shown, kind, _ in wanted:
        end = output.index(b"\n", position)
        header = output[position:end].decode("utf-8", "replace").split(" ")
        position = end + 1
        if header[-1] == "missing":
            state.unreadable.append(shown)
            continue
        size = int(header[2])
        body = output[position:position + size]
        position += size + 1
        try:
            text = body.decode("utf-8")
        except UnicodeDecodeError:
            state.unreadable.append(shown)
            continue
        _absorb(state, kind, shown, text)
    index_cache.flush(root)
    state.events = [item.event for item in verify.ordered(state.hashed_events())]
    return state


def _config_text(root: Path, ref: str | None, directory: str) -> str | None:
    """Text of config.yaml at a Git ref (the working tree when ref is None); None when there is no such file."""
    directory = directory.strip("/")
    try:
        if ref is None:
            return (Path(root) / directory / CONFIG_FILENAME).read_text(encoding="utf-8")
        top = gitio.run(root, "rev-parse", "--show-prefix").strip() + directory + "/"
        return gitio.run(root, "show", f"{ref}:{top}{CONFIG_FILENAME}")
    except (OSError, UnicodeDecodeError, gitio.GitError):
        return None


def _stale_base_findings(root: Path, base: str, merge_base: str | None, directory: str) -> list[Finding]:
    """The policy is read from the merge base. When the base branch moved on and its tip has a different config.yaml
    (a stale fork branch checked locally), the rules in force today are not the ones applied here."""
    if not merge_base:
        return []
    try:
        tip = gitio.run(root, "rev-parse", "--verify", f"{base}^{{commit}}").strip()
    except gitio.GitError:
        return []
    if _config_text(root, tip, directory) == _config_text(root, merge_base, directory):
        return []
    return [Finding(
        "base_policy_moved_on", "warning",
        f"{base} has moved on since this branch forked ({merge_base[:8]}) and its {directory}/{CONFIG_FILENAME} is different "
        f"now, but this review applied the policy from the fork point, so newer rules (approvals, signing, approvers) were NOT "
        f"applied. Merge {base} into the branch first (that is what the pull-request check reviews), then review again.",
        path=f"{directory}/{CONFIG_FILENAME}")]


def _config_exists(root: Path, ref: str, directory: str) -> bool:
    """True when config.yaml exists at the ref (whether or not it can be read or parsed)."""
    try:
        top = gitio.run(root, "rev-parse", "--show-prefix").strip() + directory.strip("/") + "/"
        gitio.run(root, "cat-file", "-e", f"{ref}:{top}{CONFIG_FILENAME}")
        return True
    except gitio.GitError:
        return False


def _strict_policy() -> DecisionPolicy:
    """What applies when the base's own rules cannot be read: no agent decides, nobody approves their own work."""
    return DecisionPolicy(allow_agent_accept=False, allow_self_approval=False)


def _parse_policy(text: str | None) -> DecisionPolicy | None:
    """None when there is no file or it cannot be used."""
    if text is None:
        return None
    try:
        return DecisionPolicy.parse(text)
    except InvalidConfig:
        return None


ONBOARDING_HELP = (
    "To add an approver or an identity: open a pull request that changes only the policy, and have a CODEOWNER of "
    f"{CONFIG_FILENAME} approve it on the platform (run the check with --github-repo, --pr and a token). "
    "To make that possible first, turn verify_approvals on in an earlier change (tightening is always allowed)."
)


def _owner_approval(root: Path, base_commit: str, directory: str, platform,
                    policy: DecisionPolicy | None = None, unresolved: list[str] | None = None) -> str | None:
    """The login of a CODEOWNER of the policy file who currently approves the pull request, or None.

    Fails closed: no platform, no CODEOWNERS entry or a platform error give None. A team owner (``@org/team``) is
    expanded through the GitHub API; when the token cannot read teams, through ``codeowner_teams`` of the BASE
    policy (never the head's: a pull request cannot add itself to the team). A team that cannot be expanded either
    way is appended to ``unresolved`` so the finding can say how to fix it.
    """
    if platform is None:
        return None
    from decigraph import approvals_check
    from decigraph.platform_github import PlatformError, fetch_approvers, fetch_team_members
    owners = approvals_check.codeowners_at(root, base_commit)
    if owners.status != "present":
        return None
    listed = {owner.lower() for owner in owners.owners_for(f"{directory}/{CONFIG_FILENAME}")}
    try:
        report = fetch_approvers(platform.repo, platform.pr_number, platform.token, platform.head_sha,
                                 api_url=platform.api_url)
    except PlatformError:
        return None
    approvers = [login.lower() for login in report.approvers]
    direct = next((login for login in approvers if f"@{login}" in listed), None)
    if direct is not None:
        return direct
    for owner, org, team in approvals_check.team_owners(sorted(listed)):
        try:
            members = fetch_team_members(org, team, platform.token, platform.api_url)
        except PlatformError:
            configured = policy.codeowner_teams.get(owner) if policy is not None else None
            if configured is None:
                if unresolved is not None:
                    unresolved.append(owner)
                continue
            members = frozenset(configured)
        match = next((login for login in approvers if login in members), None)
        if match is not None:
            return match
    return None


def _base_has_decisions_dir(root: Path, base_commit: str, directory: str) -> bool:
    try:
        top = gitio.run(root, "rev-parse", "--show-prefix").strip()
        return bool(gitio.run(root, "ls-tree", "-r", "--name-only", base_commit, "--",
                              top + directory.strip("/")).strip())
    except gitio.GitError:
        return False


def _policy_findings(root: Path, base_commit: str, head: str | None, directory: str,
                     platform=None) -> tuple[DecisionPolicy, list[Finding]]:
    """The policy to judge this change by (the base's), plus findings about changes to the policy itself.

    Tightening is info. Hard loosenings are errors. Widenings that are normal onboarding (more approvers, more
    identities, aliases, trusted committers) are errors or warnings until a CODEOWNER of the policy file verifiably
    approves the pull request; then they are info.
    """
    path = f"{directory}/{CONFIG_FILENAME}"
    base_text = _config_text(root, base_commit, directory)
    head_text = _config_text(root, head, directory)
    base_policy = _parse_policy(base_text)
    findings: list[Finding] = []
    if base_policy is None and _config_exists(root, base_commit, directory):
        # The base has a config that cannot be used. The head's config must not stand in for it.
        findings.append(Finding(
            "base_policy_invalid", "error",
            f"{path} on the base branch exists but cannot be read or parsed, so the base rules are unknown. "
            "Strict defaults apply (no agent may decide, nobody may approve their own proposal) and the head's "
            f"{CONFIG_FILENAME} is not trusted. Fix {path} on the base branch in its own reviewed change.",
            path=path))
        base_policy = _strict_policy()
    elif base_text is None and _base_has_decisions_dir(root, base_commit, directory):
        # A repository that already records decisions but has no config.yaml is governed by the defaults.
        # The head's config must not become its own base policy (it could add aliases or loosen rules).
        base_policy = DecisionPolicy()
    if head_text is None:
        head_policy: DecisionPolicy | None = DecisionPolicy()     # no file: built-in defaults apply
    else:
        try:
            head_policy = DecisionPolicy.parse(head_text)
        except InvalidConfig as error:
            head_policy = None
            findings.append(Finding("policy_invalid", "error", f"{path} cannot be used: {error}", path=path))
    if base_policy is None:
        # A repository with no .decisions at all: nothing to protect yet, so the head's own rules apply. Say so.
        findings.append(Finding(
            "policy_bootstrap", "info",
            f"The base branch has no {directory}/, so this change is judged by its own {CONFIG_FILENAME}. "
            "Review that file as the project's initial policy.", path=path))
        return head_policy or DecisionPolicy(), findings
    if head_policy is None:
        return base_policy, findings
    weaker = base_policy.weakened_by(head_policy)
    hard = base_policy.hard_weakenings(head_policy)
    onboarding = base_policy.onboarding_changes(head_policy)
    old, new = base_policy.model_dump(), head_policy.model_dump()
    changed = sorted(key for key in old if old[key] != new[key])
    if hard:
        findings.append(Finding(
            "policy_weakened", "error",
            f"This change weakens the approval rules in {path}: " + "; ".join(weaker)
            + ". It was reviewed against the base branch's rules. Weaken them in a separate, "
              "reviewed change that does not also record decisions. A weakening never passes on approval alone, "
              "not even a CODEOWNER's: after the CODEOWNERs approve this policy-only pull request, an administrator "
              "merges it with the failing check overridden; later pull requests are then judged by the new rules.",
            path=path))
    elif onboarding:
        unresolved_teams: list[str] = []
        approver = _owner_approval(root, base_commit, directory, platform, base_policy, unresolved_teams)
        team_hint = (" The CODEOWNERS entry for the policy file names the team "
                     + ", ".join(unresolved_teams) + ", whose members could not be read from GitHub (the token "
                     "cannot read teams): list them under codeowner_teams in the BASE branch's config.yaml "
                     "(an earlier, reviewed change) or give the Action a token that can read the organisation's teams."
                     if unresolved_teams else "")
        if approver is not None:
            findings.append(Finding(
                "policy_change_approved", "info",
                f"{path} was widened ({'; '.join(onboarding)}) and CODEOWNER @{approver} approved this pull request.",
                path=path))
        elif weaker:
            findings.append(Finding(
                "policy_weakened", "error",
                f"This change widens who may decide in {path}: " + "; ".join(weaker)
                + ". It was reviewed against the base branch's rules and no CODEOWNER approval was verified. "
                + ONBOARDING_HELP + team_hint, path=path))
        else:
            findings.append(Finding(
                "policy_changed", "warning",
                f"{path} changed ({', '.join(changed)}): " + "; ".join(onboarding)
                + ". A CODEOWNER of the policy file should approve it. " + ONBOARDING_HELP + team_hint, path=path))
    elif changed:
        findings.append(Finding(
            "policy_strengthened", "info",
            f"{path} changed ({', '.join(changed)}); the stricter rules apply once this is merged.", path=path))
    return base_policy, findings


_POLICY_CODES = ("policy_weakened", "policy_changed", "policy_strengthened", "policy_change_approved", "policy_bootstrap")


def _policy_history_findings(root: Path, base_commit: str, head: str | None, directory: str, policy: DecisionPolicy,
                             policy_findings: list[Finding]) -> list[Finding]:
    """The policy file's own history in this change: who authored each commit that touched it, and how it was signed.

    The commits are named in the text of the policy findings (so a plain policy change reads "changed in commit
    abc12345 by x, not signed"); ``policy_change_unsigned`` (error) is added for a commit with no good signature when
    the base policy requires signed commits: a commit that carries no journal event is otherwise never asked for a
    signature, and the policy decides who may approve. Returns the extra findings and rewrites ``policy_findings``
    in place."""
    path = f"{directory}/{CONFIG_FILENAME}"
    try:
        out = gitio.run(root, "log", "--format=%H\x1f%aE\x1f%G?\x1f%GS", f"{base_commit}..{head or 'HEAD'}", "--", path)
    except gitio.GitError:
        return []
    found: list[Finding] = []
    seen: list[str] = []
    for line in out.splitlines():
        sha, _, rest = line.partition("\x1f")
        author, _, rest = rest.partition("\x1f")
        status, _, signer = rest.partition("\x1f")
        if not sha:
            continue
        good = status == "G"
        who = author or "an unknown author"
        seen.append(f"{sha[:8]} by {who}, " + (f"signed by {signer or 'a trusted key'}" if good
                                              else f"not signed (git reports {status or 'N'!r})"))
        if policy.require_signed_commits and not good:
            found.append(Finding(
                "policy_change_unsigned", "error",
                f"Commit {sha[:8]} changed {path} (authored by {who}) without a good signature (git reports "
                f"{status or 'N'!r}), and the base policy sets require_signed_commits. The policy decides who may "
                "approve, so its changes need a signature too: re-sign the commit, or land the change through a "
                "signed merge by an owner.", path=path))
    if seen:
        note = " Changed in commit " + "; ".join(seen[:5]) + (f"; and {len(seen) - 5} more" if len(seen) > 5 else "") + "."
        policy_findings[:] = [dataclasses.replace(f, message=f.message + note) if f.code in _POLICY_CODES else f
                              for f in policy_findings]
    return found


_CHECKED_ACTIONS = ("accept", "approve", "reject", "deprecate", "confirm", "supersede", "relink", "correct")
# A relink (decigraph repair) decides between versions the branches wrote, so it is judged as the action that
# produced the kept status.
_RELINK_AS = {"accepted": "accept", "rejected": "reject", "deprecated": "deprecate"}


def _effective_action(event: JournalEvent, decision_id: str) -> str | None:
    if event.action != "relink":
        return event.action
    change = verify.decision_change(event, decision_id)
    return _RELINK_AS.get(change.after_status or "") if change is not None else None


def _is_own_proposal(decision: Decision, actor) -> bool:
    """Is the actor, or the person the actor acts for, the proposer? (the service's rule, by principal)"""
    proposer = (decision.proposed_by or "").lower()
    principal = (decision.proposed_for or "").lower()
    if not principal and proposer.startswith("human:"):
        principal = proposer[len("human:"):]
    return proposer == actor.label() or (bool(principal) and principal == actor.principal())


def _withdraws_own_proposal(event: JournalEvent, decision_id: str, decision: Decision | None) -> bool:
    """A reject or deprecate of a decision that was still a proposal, by the person who proposed it."""
    if event.action not in ("reject", "deprecate") or event.actor.kind != "human" or decision is None:
        return False
    change = verify.decision_change(event, decision_id)
    return change is not None and change.before_status == "proposed" and _is_own_proposal(decision, event.actor)


def _principal(by: str, events: list[JournalEvent]) -> str:
    label = by.lower()
    principal_of = {event.actor.label(): event.actor.principal() for event in events}
    return principal_of.get(label) or (label[len("human:"):] if label.startswith("human:") else label)

_PRINCIPAL_MAPS: dict[int, tuple] = {}


def _distinct_principals(decision: Decision, events: list[JournalEvent]) -> int:
    """Approvals counted by person: labels of agents acting for one person count once."""
    cached = _PRINCIPAL_MAPS.get(id(events))
    if cached is None or cached[0] is not events or cached[1] != len(events):
        # H62: built once per event list, not once per decision (thousands of decisions x thousands of events)
        _PRINCIPAL_MAPS.clear()
        cached = _PRINCIPAL_MAPS[id(events)] = (
            events, len(events), {event.actor.label(): event.actor.principal() for event in events})
    principal_of = cached[2]
    people = set()
    for signoff in decision.approvals:
        label = signoff.by.lower()
        people.add(principal_of.get(label) or (label[len("human:"):] if label.startswith("human:") else label))
    return len(people)


SELF_APPROVAL_REASON = "approved their own proposal"


def _policy_violations(policy: DecisionPolicy, events: list[JournalEvent], after: State, before: State, *,
                       quorum_count: bool = True, source: str | None = None) -> list[Finding]:
    """Deciding actions recorded in this change that the base policy would not have allowed."""
    found: dict[tuple[str, str], Finding] = {}
    source = source or f"the base branch's {CONFIG_FILENAME}"

    def add(decision_id: str, reason: str) -> None:
        title = after.decisions[decision_id].title if decision_id in after.decisions else decision_id
        message = f"'{title}': {reason} (rules from {source})"
        found.setdefault((decision_id, reason), Finding("policy_violation", "error", message, (decision_id,)))

    for event in events:
        if event.action not in _CHECKED_ACTIONS:
            continue
        for decision_id in event.decision_ids:
            action = _effective_action(event, decision_id)
            if action is None:
                continue
            if _withdraws_own_proposal(event, decision_id, after.decisions.get(decision_id)):
                continue                  # AF5: anyone may withdraw their own proposal, approver or not
            try:
                policy.check(action, event.actor)
            except PolicyViolation as error:
                add(decision_id, f"{event.action} by {event.actor.display()} is not allowed: {error}")
            decision = after.decisions.get(decision_id)
            if (event.action in ("accept", "approve") and decision is not None and not policy.allow_self_approval
                    and _is_own_proposal(decision, event.actor)):
                add(decision_id, f"{event.actor.display()} {SELF_APPROVAL_REASON}")
    approved_by_event = {decision_id for event in events if event.action in _CHECKED_ACTIONS
                         for decision_id in event.decision_ids}
    for decision_id, decision in after.decisions.items():
        previous = before.decisions.get(decision_id)
        if (quorum_count and decision.status == "accepted" and (previous is None or previous.status != "accepted")
                and decision_id in approved_by_event and decision.approval is not None
                and decision.approval.mode == "human"
                and _distinct_principals(decision, after.events) < policy.required_approvals):
            add(decision_id, f"accepted with {_distinct_principals(decision, after.events)} of "
                             f"{policy.required_approvals} "
                             "approvals the project requires")
    return list(found.values())


def _tip_policy_findings(root: Path, base: str, base_commit: str, shallow: bool, directory: str,
                         base_policy: DecisionPolicy, new_events: list[JournalEvent], after: State, before: State,
                         existing: list[Finding]) -> list[Finding]:
    """A branch cut before an offboarding or tightening is judged by the merge-base rules; when the base ref is a
    branch tip that has moved on, the new deciding events are judged by the tip's rules as well (the stricter wins:
    an approver removed on the target branch cannot approve on a stale branch)."""
    if shallow or not new_events:
        return []
    try:
        tip = gitio.run(root, "rev-parse", "--verify", f"{base}^{{commit}}").strip()
    except gitio.GitError:
        return []
    if tip == base_commit:
        return []
    tip_policy = _parse_policy(_config_text(root, tip, directory))
    if tip_policy is None or tip_policy.model_dump() == base_policy.model_dump():
        return []
    source = f"the config.yaml on the tip of {base}, which has moved on since this branch was cut"

    def reason(finding: Finding) -> tuple:
        return finding.decision_ids, finding.message.rpartition(" (rules from ")[0]
    known = {reason(f) for f in existing if f.code in ("policy_violation", "path_violation")}
    found = _policy_violations(tip_policy, new_events, after, before, source=source)
    found += _path_violations(tip_policy, new_events, after, before, source=source)
    return [f for f in found if reason(f) not in known]


def _quorum_findings(root: Path, base_commit: str, directory: str, policy: DecisionPolicy, before: State,
                     after: State, new_events: list[JournalEvent], head: str | None = None) -> list[Finding]:
    """H23: every touched accepted decision is cross-checked against its own journal and the base policy.

    A decision file written already accepted (forged approvals, a hand-edited propose event) has hashes that
    match and no approve event, so the hash checks pass; only this comparison catches it.
    """
    from decigraph import approval_evidence, quorum
    touched = {identifier for identifier, digest in after.decision_hashes.items()
               if before.decision_hashes.get(identifier) != digest}
    touched |= {decision_id for event in new_events for decision_id in event.decision_ids}
    touched &= set(after.decisions)
    if not touched:
        return []
    newly = frozenset(identifier for identifier in touched
                      if before.decisions.get(identifier) is None or before.decisions[identifier].status != "accepted")
    result = quorum.check_accepted(after.decisions, after.events, policy,
                                   required_at=quorum.required_history(root, directory, base_commit),
                                   policy_at=quorum.policy_history(root, directory, base_commit,
                                                                   defaults_before_first=True),
                                   strict=newly, only=touched, event_hashes=after.event_hashes, approval_lookup=approval_evidence.snapshot_lookup(
                                       root, directory, head or "HEAD", states=(before, after)))
    return [Finding(issue.code, issue.level, issue.message, issue.decision_ids) for issue in result.issues]


def _amend_kind(event: JournalEvent, decision_id: str) -> str | None:
    """'proposal' for an amend of a proposed decision (it drops approvals), 'accepted' for a rescope, else None."""
    if event.action != "amend":
        return None
    change = next((c for c in event.changes if c.kind == "decision" and c.record_id == decision_id), None)
    if change is None:
        return None
    return {"proposed": "proposal", "accepted": "accepted"}.get(change.before_status or "")


def _path_violations(policy: DecisionPolicy, events: list[JournalEvent], after: State, before: State, *,
                     only: set[str] | None = None, source: str | None = None) -> list[Finding]:
    """Replay every deciding event of this change against the BASE path_approvers (and component mapping).

    A decision is judged by the union of its scope on the base and at the head, so moving it out of a governed
    path does not hide it. Re-scoping an accepted decision (amend) is a deciding action too.

    An approval is judged by the scope in force when it was given (H46): widening the scope later does not turn an
    earlier valid approval into a violation (the widening is itself judged as a rescope against the wider scope,
    so whoever widens must be listed for the new paths), and an approval that a later amend of the proposal
    dropped no longer counts, so it is not replayed at all.
    """
    if not policy.path_approvers:
        return []
    found: dict[tuple[str, str, str], Finding] = {}
    source = source or f"the base branch's {CONFIG_FILENAME}"

    def scope_of(decision_id: str):
        scopes = [state.decisions[decision_id].scope for state in (before, after) if decision_id in state.decisions]
        if not scopes:
            return None
        merged = scopes[0]
        for other in scopes[1:]:
            merged = union_scope(merged, other)
        return merged

    def scope_at(position: int, event: JournalEvent, decision_id: str):
        """The scope to judge a deciding event by; None means the approval no longer stands (skip it)."""
        later = [_amend_kind(item, decision_id) for item in events[position + 1:] if decision_id in item.decision_ids]
        earlier = [item for item in events[:position] if decision_id in item.decision_ids and item.action == "amend"]
        decision = after.decisions.get(decision_id)
        if "proposal" in later and decision is not None and event.action in ("approve", "accept"):
            standing = any(signoff.by.lower() == event.actor.label().lower() and signoff.at == event.timestamp
                           for signoff in decision.approvals)
            if not standing:
                return None
        base = before.decisions.get(decision_id)
        if "accepted" in later and base is not None and not earlier:
            return base.scope                      # given before the scope was widened: judged by the scope it saw
        return scope_of(decision_id)

    for position, event in enumerate(events):
        action = event.action
        if only is not None and event.event_id not in only:
            continue
        for decision_id in event.decision_ids:
            scope = scope_of(decision_id)
            if scope is None:
                continue
            if action == "amend":
                previous = before.decisions.get(decision_id)
                current = after.decisions.get(decision_id)
                if _amend_kind(event, decision_id) != "accepted" or current is None:
                    continue                       # amending a proposal is open to everyone
                if previous is not None and previous.status == "accepted" and previous.scope == current.scope:
                    continue
                action_name = "rescope"
            elif action in _CHECKED_ACTIONS:
                if _withdraws_own_proposal(event, decision_id, after.decisions.get(decision_id)):
                    continue
                action_name = action
                scope = scope_at(position, event, decision_id)
                if scope is None:
                    continue
            else:
                continue
            try:
                if action_name == "rescope":
                    policy.check("rescope", event.actor)
                policy.check_scope(action_name, event.actor, scope)
            except PolicyViolation as error:
                title = after.decisions[decision_id].title if decision_id in after.decisions else decision_id
                reason = f"{action_name} by {event.actor.display()} is not allowed: {error}"
                found.setdefault((decision_id, action_name, event.actor.label()), Finding(
                    "policy_violation", "error",
                    f"'{title}': {reason} (rules from {source})", (decision_id,)))
    return list(found.values())


def replay_issues(root: str | Path, directory: str, state: State, current: DecisionPolicy, *, ref: str = "HEAD") -> list[verify.Issue]:
    """Whole-tree replay (``verify`` / ``validate``, no base): judge every journaled deciding event by the rules of its day.

    The rules are the committed ``config.yaml`` in force when the event was written (see ``quorum.policy_history``),
    so a config that was loosened only locally, used, and restored cannot hide a violation. An event older than the
    first committed config, or a tree with no Git history, is judged by the CURRENT config instead and reported as a
    warning (the rules may have been different then). Covers ``approvers`` / agent rules, ``path_approvers`` and an
    accept or approve by the proposer's own principal (a second agent id of the same person), which is an error
    whichever config is used. Rescopes (``amend``) are not replayed: without a base there is nothing to compare.
    """
    from decigraph import quorum
    history = quorum.policy_history(root, directory, ref)
    pre_config = quorum.policy_history(root, directory, ref, defaults_before_first=True)
    early: set[str] = set()        # events older than the first committed config (H60)
    groups: dict[int, tuple[DecisionPolicy, bool, list[JournalEvent]]] = {}
    ordered = sorted((e for e in state.events if e.schema_version != "1.0"), key=lambda e: (e.timestamp, e.event_id))
    for event in ordered:
        found = history(event.timestamp)
        policy = found if found is not None else current
        if found is None and pre_config(event.timestamp) is not None:
            early.add(event.event_id)
        groups.setdefault(id(policy), (policy, found is not None, []))[2].append(event)
    # An event is also judged by the rules in force when its journal file first reached Git: a self-reported
    # timestamp in an older, looser window must not hide an accept that landed after a stricter config.
    for event, policy in _landing_policies(root, directory, state, ordered, history, ref=ref):
        groups.setdefault(id(policy), (policy, True, []))[2].append(event)
    empty = State()
    issues: list[verify.Issue] = []
    seen: set[tuple[str, str]] = set()
    landed: list[set[str]] = []

    def backdated() -> set[str]:
        if not landed:
            landed.append(_landed_after_policy(root, directory, state, early, history, ref=ref))
        return landed[0]
    for policy, exact, events in groups.values():
        source = f"{CONFIG_FILENAME} as committed when the event was written" if exact else \
            f"the current {CONFIG_FILENAME} (no committed config is that old, so earlier rules are unknown)"
        ids = {event.event_id for event in events if event.action != "amend"}
        found_here = _policy_violations(policy, events, state, empty, quorum_count=False, source=source)
        found_here += _path_violations(policy, ordered, state, empty, only=ids, source=source)
        for finding in found_here:
            key = (finding.message.rpartition(" (rules from ")[0], ",".join(finding.decision_ids))
            if key in seen:
                continue
            seen.add(key)
            level = "error" if exact or SELF_APPROVAL_REASON in finding.message else "warning"
            if level == "error" and not exact and ids_early(finding, events, early - backdated(), state):
                level = "warning"        # H60: no committed config was in force then, so the defaults (self-approval allowed) were
            issues.append(verify.Issue("policy_violation", level, finding.message, finding.decision_ids))
    return issues


def _landing_times(root: str | Path, directory: str, *, ref: str = "HEAD") -> dict[str, datetime]:
    """Journal file name -> when it first reached Git: the LATER of the author and committer date of the oldest commit
    that added it (either date can be moved by whoever commits; the later of the two is the harder one to set early).
    One ``git log``."""
    try:
        top = gitio.run(root, "rev-parse", "--show-prefix").strip()
        listing = gitio.run(root, "log", "--diff-filter=A", "--format=%x00%aI%x01%cI", "--name-only", ref, "--",
                            f"{top}{directory.strip('/')}/journal")
    except gitio.GitError:
        return {}
    found: dict[str, datetime] = {}
    for block in listing.split("\x00"):
        lines = [line for line in block.splitlines() if line.strip()]
        if not lines:
            continue
        try:
            stamps = [datetime.fromisoformat(part.strip()) for part in lines[0].split("\x01")]
        except ValueError:
            continue
        stamps = [stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc) for stamp in stamps]
        when = max(stamps)
        for name in lines[1:]:
            found[name.rsplit("/", 1)[-1]] = when        # the log lists newest first: the oldest commit wins
    return found


def _landing_policies(root: str | Path, directory: str, state: State, ordered: list[JournalEvent],
                      history, *, ref: str = "HEAD") -> list[tuple[JournalEvent, DecisionPolicy]]:
    """(event, policy in force when its file reached Git) for deciding events whose landing policy differs from the
    one their own timestamp selects. Skipped when the committed config never changed."""
    versions = getattr(history, "versions", [])
    if len({repr(policy.model_dump()) for _, policy in versions}) < 2:
        return []
    deciding = [event for event in ordered if event.action in _CHECKED_ACTIONS and event.event_id in state.event_paths]
    if not deciding:
        return []
    landed = _landing_times(root, directory, ref=ref)
    out: list[tuple[JournalEvent, DecisionPolicy]] = []
    for event in deciding:
        when = landed.get(state.event_paths[event.event_id].rsplit("/", 1)[-1])
        if when is None:
            continue
        theirs = history(event.timestamp)
        mine = history(when)
        if mine is not None and (theirs is None or mine.model_dump() != theirs.model_dump()):
            out.append((event, mine))
    return out


def _landed_after_policy(root: str | Path, directory: str, state: State, early: set[str],
                         history: Callable[[datetime], DecisionPolicy | None], *, ref: str = "HEAD") -> set[str]:
    """Early events (dated before the first committed config) whose journal file reached Git in a commit that is
    dated AFTER a committed config that forbids self-approval: the event claims a time when no rules were committed,
    but the rules were committed when it landed, so it is backdated, not merely old. One ``git log`` call."""
    if not early:
        return set()
    wanted = {state.event_paths[event_id].rsplit("/", 1)[-1]: event_id for event_id in early
              if event_id in state.event_paths}
    if not wanted:
        return set()
    try:
        top = gitio.run(root, "rev-parse", "--show-prefix").strip()
        listing = gitio.run(root, "log", "--diff-filter=A", "--format=%x00%aI", "--name-only", ref, "--",
                            f"{top}{directory.strip('/')}/journal")
    except gitio.GitError:
        return set()
    found: set[str] = set()
    for block in listing.split("\x00"):
        lines = [line for line in block.splitlines() if line.strip()]
        if not lines:
            continue
        try:
            when = datetime.fromisoformat(lines[0].strip())
        except ValueError:
            continue
        in_force = history(when if when.tzinfo else when.replace(tzinfo=timezone.utc))
        if in_force is None or in_force.allow_self_approval:
            continue
        for name in lines[1:]:
            event_id = wanted.get(name.rsplit("/", 1)[-1])
            if event_id is not None:
                found.add(event_id)
    return found


def ids_early(finding: Finding, events: list[JournalEvent], early: set[str], state: State) -> bool:
    """True when a self-approval finding concerns only decisions whose deciding events pre-date every committed config."""
    wanted = set(finding.decision_ids)
    mine = [e for e in events if wanted & (set(e.decision_ids) | {c.record_id for c in e.changes})
            and e.action in ("accept", "approve")]
    return bool(mine) and all(e.event_id in early for e in mine)


_RUNS_REVIEW = re.compile(r"decigraph[\s._-]*review|uses:\s*\S*decigraph", re.IGNORECASE)


def _tree_text(root: Path, ref: str | None, relative: str) -> str | None:
    try:
        if ref is None:
            return (Path(root) / relative).read_text(encoding="utf-8", errors="replace")
        top = gitio.run(root, "rev-parse", "--show-prefix").strip()
        return gitio.run(root, "show", f"{ref}:{top}{relative}")
    except (OSError, gitio.GitError):
        return None


def _workflow_texts(root: Path, ref: str | None) -> dict[str, str]:
    names: list[str] = []
    try:
        if ref is None:
            folder = Path(root) / ".github" / "workflows"
            names = [f".github/workflows/{p.name}" for p in sorted(folder.glob("*.y*ml"))] if folder.is_dir() else []
        else:
            top = gitio.run(root, "rev-parse", "--show-prefix").strip()
            listing = gitio.run(root, "ls-tree", "-r", "--name-only", ref, "--", f"{top}.github/workflows")
            names = [line[len(top):] for line in listing.splitlines() if line.endswith((".yml", ".yaml"))]
    except (OSError, gitio.GitError):
        return {}
    return {name: text for name in names if (text := _tree_text(root, ref, name)) is not None}


def _owners_at(root: Path, ref: str | None, directory: str) -> list[str]:
    for location in codeowners.LOCATIONS:
        text = _tree_text(root, ref, location)
        if text is not None:
            return codeowners.parse(text.lstrip("\ufeff")).owners_for(directory.strip("/") + "/")
    return []


def _governance_findings(root: Path, base_commit: str, head: str | None, directory: str) -> list[Finding]:
    """H53: the files that make the gate bite must not vanish quietly.

    ``governance_file_removed`` (error) when the base had it and the head does not: the CODEOWNERS entry covering
    ``.decisions/`` (removed or emptied), every workflow that runs ``decigraph review``, or the ``identities`` map.
    Nothing is reported when the base had none of them.
    """
    findings: list[Finding] = []
    was = _owners_at(root, base_commit, directory)
    if was and not _owners_at(root, head, directory):
        findings.append(Finding(
            "governance_file_removed", "error",
            f"CODEOWNERS no longer assigns an owner to {directory}/ (the base branch had {', '.join(was)}). Without it "
            "no Code Owner review is required for decision records. Restore the entry in this change, or land its "
            "removal on its own with a reviewer who owns CODEOWNERS.", path=".github/CODEOWNERS"))
    flows = [name for name, text in _workflow_texts(root, base_commit).items() if _RUNS_REVIEW.search(text)]
    if flows and not any(_RUNS_REVIEW.search(text) for text in _workflow_texts(root, head).values()):
        findings.append(Finding(
            "governance_file_removed", "error",
            f"No workflow under .github/workflows runs `decigraph review` any more (the base branch had "
            f"{', '.join(flows)}). The check that judges this change is the thing being removed. Restore it in this "
            "change, or land the removal on its own with a reviewer who owns .github/.", path=flows[0]))
    base_policy = _parse_policy(_config_text(root, base_commit, directory))
    if base_policy is not None and base_policy.identities:
        head_policy = _parse_policy(_config_text(root, head, directory))
        if head_policy is None and _config_text(root, head, directory) is None or \
                head_policy is not None and not head_policy.identities:
            findings.append(Finding(
                "governance_file_removed", "error",
                f"The `identities` map in {directory}/{CONFIG_FILENAME} was removed or emptied ({len(base_policy.identities)} "
                "entries on the base branch). It maps Git e-mails to GitHub logins for verify_approvals and for "
                "treating several e-mails as one person. Restore it in this change.",
                path=f"{directory}/{CONFIG_FILENAME}"))
    return findings


def _meta_text(root: Path, ref: str | None, directory: str, name: str) -> str | None:
    directory = directory.strip("/")
    try:
        if ref is None:
            return (Path(root) / directory / name).read_text(encoding="utf-8")
        top = gitio.run(root, "rev-parse", "--show-prefix").strip() + directory + "/"
        return gitio.run(root, "show", f"{ref}:{top}{name}")
    except (OSError, UnicodeDecodeError, gitio.GitError):
        return None


def _meta_file_findings(root: Path, base_commit: str, head: str | None, directory: str) -> list[Finding]:
    """H44: .decisions/.gitignore and .gitattributes decide what Git stores and merges; they must stay as init writes them."""
    findings = []
    for name in (".gitignore", ".gitattributes"):
        before, after = _meta_text(root, base_commit, directory, name), _meta_text(root, head, directory, name)
        if before == after or meta_files.is_canonical(name, after):
            continue
        what = "was deleted" if after is None else "no longer holds the rules `decigraph init` writes"
        effect = ("an ignore rule can hide journal, decision or edge files so new records never reach the pull request"
                  if name == ".gitignore" else
                  "it controls line endings and the DeciGraph merge driver for decision and edge files")
        findings.append(Finding(
            "decision_meta_file_changed", "error",
            f"{directory}/{name} {what}: {effect}. Restore it (run `decigraph doctor --fix`, or copy what `decigraph "
            "init` writes) in this change, or have a CODEOWNER of .decisions/ review the change and land it on its own.",
            path=f"{directory}/{name}"))
    return findings


def _journal_findings(root: Path, base_commit: str, head: str | None, directory: str) -> list[Finding]:
    """The journal only grows: an event file that exists on the base must be unchanged and present."""
    prefix = directory.strip("/") + "/journal/"
    try:
        args = ["diff", "--name-status", "--no-renames", "--relative", "-z", base_commit]
        if head is not None:
            args.append(head)
        listing = gitio.run(root, *args, "--", prefix.rstrip("/")).split("\0")
    except gitio.GitError:
        return []
    findings = []
    for status, name in zip(listing[0::2], listing[1::2]):
        if not name.startswith(prefix) or not name.endswith(".json"):
            continue
        if status.startswith("D"):
            findings.append(Finding(
                "journal_deleted", "error",
                f"Journal event {name.rsplit('/', 1)[-1]} was deleted. The journal is append-only: "
                "add new events, never remove existing ones.", path=name))
        elif status[:1] in ("M", "T"):
            findings.append(Finding(
                "journal_modified", "error",
                f"Journal event {name.rsplit('/', 1)[-1]} was modified. The journal is append-only: "
                "existing events must stay exactly as recorded.", path=name))
    return findings


def _changed_files(root: str | Path, base_commit: str, head: str | None, directory: str) -> list[str]:
    try:
        if head is None:
            tracked = gitio.run(root, "diff", "--name-only", "--relative", "-z", base_commit).split("\0")
            untracked = gitio.run(root, "ls-files", "--others", "--exclude-standard", "-z").split("\0")
            names = [*tracked, *untracked]
        else:
            names = gitio.run(root, "diff", "--name-only", "--relative", "-z", base_commit, head).split("\0")
    except gitio.GitError:
        return []
    prefix = directory.rstrip("/") + "/"
    return sorted({name for name in names if name and not name.startswith(prefix)})


def _renames(root: str | Path, base_commit: str, head: str | None) -> list[tuple[str, str]]:
    """(old, new) file paths that Git detects as renamed (or copied over) between the base and the change."""
    try:
        args = ["diff", "--name-status", "-M", "--relative", "-z", base_commit] + ([head] if head else [])
        parts = gitio.run(root, *args).split("\0")
    except gitio.GitError:
        return []
    found, index = [], 0
    while index < len(parts):
        status = parts[index]
        if status.startswith("R") and index + 2 < len(parts) and parts[index + 1] and parts[index + 2]:
            found.append((parts[index + 1], parts[index + 2]))
            index += 3
        else:
            index += 2 if status else 1
    return found


def _rename_findings(root, base_commit: str, head: str | None, after: State) -> list[Finding]:
    """An accepted decision scoped to a file that this change renamed away no longer governs it."""
    accepted = [d for d in after.decisions.values() if d.status == "accepted"]
    findings = []
    for old, new in _renames(root, base_commit, head):
        for decision in accepted:
            patterns = decision.scope.paths
            if (scope_paths.best_match(patterns, old) is not None
                    and scope_paths.best_match(patterns, new) is None):
                findings.append(Finding(
                    "scope_path_renamed", "warning",
                    f"'{decision.title}' is scoped to {old}, which this change renamed to {new}; the decision no "
                    f"longer governs the file. Update the scope: decigraph amend {decision.short_id} --path {new}",
                    (decision.id,)))
    return findings


def _supersede_scope_findings(report: ReviewReport, after: State) -> list[Finding]:
    from decigraph import overlap
    findings = []
    for edge in report.edges_added:
        if edge.relation.value != "supersedes":
            continue
        new, old = after.decisions.get(edge.source_id), after.decisions.get(edge.target_id)
        if new is not None and old is not None and overlap.supersede_scope_mismatch(old, new):
            findings.append(Finding(
                "supersede_scope_mismatch", "warning",
                f"'{new.title}' supersedes '{old.title}' but their scopes do not overlap; check that this is a "
                "replacement and not a way to retire an unrelated decision.", (new.id, old.id)))
    return findings


def _flag_removed_conflicts(report: ReviewReport, before: State, after: State, policy: DecisionPolicy,
                            new_events: list[JournalEvent]) -> None:
    """A conflicts_with link must not vanish silently.

    Removing one is an error when either end is accepted (at head or at base), unless a journaled `unlink`
    event for that very edge was written by an actor the BASE policy lets remove conflict links; then it stays
    a warning (a person should confirm the decisions no longer conflict), or info `conflict_link_unlinked` when the
    unlink states a reason and neither decision's text changed.
    """
    for edge in report.edges_removed:
        if edge.relation.value != "conflicts_with":
            continue
        ends = (edge.source_id, edge.target_id)
        accepted_head = any(after.decisions.get(i) is not None and after.decisions[i].status == "accepted"
                            for i in ends)
        accepted_base = [before.decisions.get(i) is not None and before.decisions[i].status == "accepted"
                         for i in ends]
        if not (accepted_head or any(accepted_base)):
            continue
        names = " and ".join(f"'{report.titles.get(i, i)}'" for i in ends)
        permitted = reasoned = False
        for event in new_events:
            if event.action != "unlink" or edge.edge_id not in event.edge_ids:
                continue
            try:
                policy.check("unlink_conflict", event.actor)
                for i in ends:
                    decision = after.decisions.get(i) or before.decisions.get(i)
                    if decision is not None:
                        policy.check_scope("unlink_conflict", event.actor, decision.scope)
                permitted = True
                reasoned = reasoned or bool(event.note.strip())
            except PolicyViolation:
                pass
        if permitted:
            unchanged = all(before.decisions.get(i) is not None and after.decisions.get(i) is not None
                            and before.decisions[i].text_digest() == after.decisions[i].text_digest() for i in ends)
            if reasoned and unchanged:
                report.findings.append(Finding(
                    "conflict_link_unlinked", "info",
                    f"The conflict link between {names} was removed by a journaled unlink with a stated reason by a "
                    "person the base policy allows, and neither decision's text changed.", _pair_key(ends)))
            elif accepted_head or all(accepted_base):
                report.findings.append(Finding(
                    "conflict_link_removed", "warning",
                    f"The conflict link between {names} was removed. Confirm they no longer conflict "
                    "(unlink with --reason and leave both decisions' text unchanged to make this informational), "
                    "or supersede or deprecate one of them.", _pair_key(ends)))
            continue
        report.findings.append(Finding(
            "conflict_link_removed", "error",
            f"The conflict link between {names} was removed, and no journaled unlink by an actor the base "
            "policy allows records it. Remove conflict links with `decigraph unlink`, or supersede or "
            "deprecate one of the decisions.", _pair_key(ends)))


def _pair_key(finding_ids: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(sorted(finding_ids))


def _record_findings(identifier: str, decision: Decision, previous: Decision | None,
                     new_events: list[verify.HashedEvent], current_hash: str | None, directory: str,
                     all_events: list[verify.HashedEvent] | None = None, changed: bool = True,
                     groups: dict[str, list[verify.HashedEvent]] | None = None,
                     indexes: tuple[dict, dict] | None = None, *, evidence=None) -> list[Finding]:
    """A decision file changed (or got new events) in this review: the newest event that wrote it must vouch for it.

    "Newest" is judged over ALL events of the merged tree, exactly as ``verify`` does, so the two always agree:
    after a merge an older side's file is a hash_mismatch in both, until ``decigraph repair`` re-links it.
    """
    path = f"{directory}/decisions/{identifier}.md"
    new_index, all_index = indexes if indexes is not None else (None, None)   # decision -> events: no scan per decision
    status = verify.check_record(new_events, identifier, current_hash, new_index)
    if all_events is not None and status != "unjournaled":
        status = verify.check_record(all_events, identifier, current_hash, all_index)
    if status == "unjournaled" and not changed:
        return []
    if status == "unjournaled":
        return [Finding(
            "unjournaled_change", "error",
            f"'{decision.title}' was changed without a journal entry, so there is no record of who did it. "
            "Change decisions through decigraph, not by editing the files." + verify.HAND_EDIT_HELP, (identifier,), path)]
    found: list[Finding] = []
    pool = all_events if all_events is not None else new_events
    if status == "mismatch":
        found.append(Finding("hash_mismatch", "error",
                             verify.mismatch_message(decision.title, verify.is_forked(pool, identifier))
                             + ("" if verify.is_forked(pool, identifier)
                                else " Change decisions through decigraph, not by editing the files."
                                     + verify.HAND_EDIT_HELP),
                             (identifier,), path))
    if status in ("ok", "mismatch"):
        group = (groups if groups is not None else verify.group_by_primary(pool)).get(identifier, [])
        new_ids = {item.event.event_id for item in new_events}
        for item in (verify.dropped_changes(group, identifier, current_hash, evidence=evidence) if verify.has_fork(group) else []):
            found.append(Finding("merge_dropped_change", "warning", verify.dropped_message(decision.title, item),
                                 (identifier,), path, new=item.event.event_id in new_ids or changed))
        for item in (verify.dropped_changes(group, identifier, current_hash, recorded=True, evidence=evidence) if verify.has_fork(group) else []):
            found.append(Finding("merge_dropped_change_recorded", "info",
                                 verify.recorded_dropped_message(decision.title, item), (identifier,), path))
    return found


_EFFECT_ACTIONS = {"deprecate": ("deprecate",), "supersede": ("supersede",), "rescope": ("amend",),
                   "confirm": ("confirm",), "implement": ("implement", "merge"), "reject": ("reject", "relink")}
# Fields that may differ between base and head of an accepted decision without being an effect or a rewrite.
_IGNORED_FIELDS = frozenset({"revision", "updated_at", "schema_version"})


# What a valid `correct` event explains besides the corrected text: approvals are re-collected (and the decision
# may be proposed again until they are).
_CORRECTION_SIDE_EFFECTS = frozenset({"approvals", "approval", "decided_by", "decided_at", "status"})


def _effects(previous: Decision, current: Decision, corrected: bool = False) -> tuple[set[str], list[str]]:
    """What a change to an accepted decision amounts to: (effects the service has an action for, forbidden changes).

    "corrected" says a journaled `correct` event by a permitted person explains the change of the title, summary,
    rationale and context (and the approvals that go with it).
    """
    effects: set[str] = set()
    forbidden: list[str] = []
    old, new = previous.model_dump(mode="json"), current.model_dump(mode="json")
    text_old = previous.text_fields()
    for key in sorted(old):
        if key in _IGNORED_FIELDS or old[key] == new[key]:
            continue
        if corrected and (key in correction.CORRECTABLE_FIELDS
                          or (key in _CORRECTION_SIDE_EFFECTS and (key != "status" or new[key] in ("proposed", "accepted")))):
            continue
        if key in text_old or key == "formalization":
            forbidden.append(f"its {key} (text of an accepted decision cannot change; supersede it)")
        elif key == "status":
            if new[key] == "deprecated":
                effects.add("deprecate")
            elif new[key] == "superseded":
                effects.add("supersede")
            elif new[key] == "rejected":
                effects.add("reject")      # a human settling an accept-vs-reject fork (see `decigraph repair`)
            else:
                forbidden.append(f"its status ({old[key]} -> {new[key]})")
        elif key in ("scope", "review_by"):
            effects.add("rescope")
        elif key == "implementation":
            effects.add("implement")
        elif key == "approval":
            was, now = old[key] or {}, new[key] or {}
            if (was.get("mode") == "agent" and now.get("mode") == "agent" and not was.get("confirmed_by")
                    and now.get("confirmed_by")):
                effects.add("confirm")
            else:
                forbidden.append("how it was approved")
        else:
            forbidden.append(f"its {key}")
    if "reject" in effects:
        # Rejecting rewrites who decided and how; only a change to the text itself stays forbidden.
        forbidden = [item for item in forbidden if "text of an accepted" in item]
    return effects, forbidden


def _valid_correction(policy: DecisionPolicy, previous: Decision, current: Decision,
                      mine: list[JournalEvent]) -> bool:
    """Do journaled `correct` events by permitted people lead from the base's text to the head's text, exactly?

    Each event's note binds (old digest, new digest) of the whole decision text; the events, oldest first, must chain
    from the base's digest to the head's, and only the correctable fields may differ.
    """
    if previous.formalization != current.formalization:
        return False
    if any(previous.text_fields()[key] != current.text_fields()[key] for key in ("alternatives", "consequences")):
        return False
    digest, target, applied = previous.text_digest(), current.text_digest(), False
    for event in sorted((e for e in mine if e.action == "correct"), key=lambda e: (e.timestamp, e.event_id)):
        bound = correction.parse_binding(event.note)
        if bound is None or bound[1] != digest:
            continue
        try:
            policy.check("correct", event.actor)
            policy.check_paths("correct", event.actor, [*previous.scope.paths, *current.scope.paths])
        except PolicyViolation:
            continue
        digest, applied = bound[2], True
    return applied and digest == target


def _accepted_content_findings(policy: DecisionPolicy, before: State, after: State,
                               new_events: list[JournalEvent], directory: str) -> list[Finding]:
    """X1: every decision accepted at the merge-base is compared by CONTENT with head.

    Text changes are always errors, even when the decision is superseded in this change (a supersede changes status only). Every other change
    is classified by what it actually does (deprecate, supersede, rescope, confirm, implement) and needs a
    journaled event with the matching action by an actor the BASE policy permits for that effect, whatever
    label the hand-written event claims.
    """
    found: list[Finding] = []
    for identifier, previous in before.decisions.items():
        current = after.decisions.get(identifier)
        if previous.status != "accepted" or current is None or previous == current:
            continue
        path = f"{directory}/decisions/{identifier}.md"
        mine = [event for event in new_events if identifier in event.decision_ids]
        effects, forbidden = _effects(previous, current, _valid_correction(policy, previous, current, mine))
        if forbidden:
            found.append(Finding(
                "accepted_content_changed", "error",
                f"'{previous.title}' was accepted at the base, but this change alters " + "; ".join(forbidden)
                + ". Accepted decisions are fixed: supersede them instead of editing them, whatever the "
                  "journal says. For a typo or wording fix a person who may decide on it can run "
                  "`decigraph correct`.", (identifier,), path))
        for effect in sorted(effects):
            labels = _EFFECT_ACTIONS[effect]
            ok = False
            for event in mine:
                if event.action not in labels:
                    continue
                try:
                    if effect != "implement":
                        policy.check(effect, event.actor)
                        policy.check_paths(effect, event.actor, [*previous.scope.paths, *current.scope.paths])
                    ok = True
                    break
                except PolicyViolation:
                    continue
            if not ok:
                found.append(Finding(
                    "accepted_change_not_permitted", "error",
                    f"'{previous.title}' (accepted at the base) was changed in a way that amounts to "
                    f"'{effect}', but no journaled '{labels[0]}' event by an actor the base branch's "
                    f"{CONFIG_FILENAME} permits records it. The effect of the file change is judged, not the "
                    "label on the event.", (identifier,), path))
    return found


def _correction_findings(policy: DecisionPolicy, before: State, after: State, new_events: list[JournalEvent],
                         directory: str) -> tuple[list[Finding], list[CorrectionView]]:
    """H24: show old and new text of every correction, warn when the meaning may have changed, and enforce the
    size rules the service applies (a second approver above a typo, a refusal above a rewrite)."""
    found: list[Finding] = []
    views: list[CorrectionView] = []
    for identifier, previous in before.decisions.items():
        current = after.decisions.get(identifier)
        if previous.status != "accepted" or current is None or previous == current:
            continue
        mine = [event for event in new_events if identifier in event.decision_ids]
        corrections = [event for event in mine if event.action == "correct"]
        if not corrections or not _valid_correction(policy, previous, current, mine):
            continue
        assessment = correction.assess(previous, current)
        path = f"{directory}/decisions/{identifier}.md"
        shown = "; ".join(f"{change.name} was {_quote(change.old)} and is now {_quote(change.new)}"
                          for change in assessment.changes)
        views.append(CorrectionView(
            identifier, previous.title, ", ".join(dict.fromkeys(e.actor.display() for e in corrections)),
            tuple(e.note.rsplit(" [correct ", 1)[0] for e in corrections),
            tuple((change.name, change.old, change.new) for change in assessment.changes), assessment.signals))
        found.append(Finding(
            "decision_corrected", "info",
            f"'{previous.title}' was corrected ({assessment.describe()}"
            + ("; wording-only: no word, number or negation changed" if not assessment.guarded else "")
            + f"): {shown}", (identifier,), path))
        people = _distinct_principals(current, after.events)
        correctors = {event.actor.principal() for event in corrections}
        approved_by_others = (current.status == "accepted" and people >= max(2, policy.required_approvals)
                              and any(_principal(signoff.by, after.events) not in correctors
                                      for signoff in current.approvals)
                              and all(signoff.content_hash == current.text_digest() for signoff in current.approvals))
        if assessment.signals and approved_by_others:
            found.append(Finding(
                "correction_meaning_reviewed", "info",
                f"'{previous.title}': a correction may have changed what the decision says ("
                + "; ".join(assessment.signals[:4]) + f"), and {people} people approved the corrected text "
                "after it (the quorum is met), so the warning is cleared. Old and new text: " + shown,
                (identifier,), path))
        elif assessment.signals:
            found.append(Finding(
                "correction_meaning_may_change", "warning",
                f"'{previous.title}': a correction may have changed what the decision says ("
                + "; ".join(assessment.signals[:4]) + f"). Old and new text: {shown}. "
                "A person must read it; if the meaning changed, supersede the decision instead.",
                (identifier,), path))
        if assessment.refused:
            found.append(Finding(
                "correction_too_large", "error",
                f"'{previous.title}': " + correction.advice_to_supersede(assessment), (identifier,), path))
        elif assessment.guarded and current.status == "accepted" and people < 2:
            found.append(Finding(
                "correction_needs_second_approver", "error",
                f"'{previous.title}': this correction is larger than a typo fix or may change the meaning "
                f"({'; '.join(assessment.triggers()[:3]) or assessment.describe()}), so a second person must "
                "approve the corrected text, but only "
                f"{people} person approved it. Run `decigraph approve` as another approver, or supersede the "
                "decision.", (identifier,), path))
    return found, views


CLUSTER_MIN_DECISIONS = 5     # this many decisions joined by at least as many candidate pairs, all new in this change, are one item
CLUSTER_WAIVE_IDS_MAX = 8     # up to this many ids the waive command lists them; beyond it, it names the import batch


def _cluster_candidate_findings(items, before: State) -> list[Finding]:
    """A templated import of near-duplicate decisions makes hundreds of pair findings that one person settles with one
    waiver. Pairs whose decisions are all new in this change and that join at least CLUSTER_MIN_DECISIONS decisions
    become ONE finding per cluster (same code and level as the pairs) with the single command that settles it;
    a lone pair, or a pair against an older accepted decision, stays a pair."""
    def fresh(identifier: str) -> bool:
        old = before.decisions.get(identifier)
        return old is None or old.status != "accepted"

    pair_codes = (candidates.CONFLICT_CODE, candidates.TRIAGE_CODE)
    pairs = [item for item in items if item.code in pair_codes and len(item.decision_ids) == 2
             and all(fresh(identifier) for identifier in item.decision_ids)]
    groups = (connected_groups(relationship_projection((), (tuple(item.decision_ids) for item in pairs), directed=False))
              if pairs else [])
    root_for = {identifier: group[0] for group in groups for identifier in group}
    pair_count: dict[str, int] = {}
    for item in pairs:
        root = root_for[item.decision_ids[0]]
        pair_count[root] = pair_count.get(root, 0) + 1
    # a tree of pairs (one new decision against several) is not a template flood: needs at least as many pairs as decisions
    clusters = {group[0] for group in groups
                if len(group) >= CLUSTER_MIN_DECISIONS and pair_count.get(group[0], 0) >= len(group)}
    clustered: dict[tuple[str, str], list] = {}
    for item in pairs:
        root = root_for[item.decision_ids[0]]
        if root in clusters:
            clustered.setdefault((root, item.code), []).append(item)
    absorbed = {id(item) for group in clustered.values() for item in group}
    stars = _star_groups([item for item in items if id(item) not in absorbed and item.code in pair_codes
                          and len(item.decision_ids) == 2], fresh)
    absorbed |= {id(item) for group in stars.values() for item in group}
    out = [Finding(item.code, item.level, item.message, item.decision_ids) for item in items if id(item) not in absorbed]
    out.extend(_star_findings(stars, before))
    for (root, code), group in clustered.items():
        ids = sorted({identifier for item in group for identifier in item.decision_ids})
        level = "error" if any(item.level == "error" for item in group) else group[0].level
        command = (f"decigraph triage waive --ids {' '.join(ids)} -m \"independent: why\"" if len(ids) <= CLUSTER_WAIVE_IDS_MAX
                   else "decigraph triage waive --from-import <the file or folder you imported> -m \"independent: why\"")
        blocks = " It blocks the merge until it is triaged." if level == "error" else ""
        out.append(Finding(
            code, level,
            f"{len(ids)} decisions added together look alike ({len(group)} pairs flagged, for example: "
            f"{group[0].message.split(' (')[0][:160]}).{blocks} If they are independent (a templated import, say), a person "
            f"who proposed none of them settles the whole cluster with one command: `{command}`. If they really "
            "conflict, link the pairs `conflicts_with` or supersede one of each pair.", tuple(ids), count=len(group)))
    return out


STAR_MIN_PARTNERS = 3         # one new decision flagged against this many older ones on the same ground is ONE item
STAR_LISTED_MAX = 8           # partners named in the message; the waive command always carries every id


def _star_groups(pairs, fresh) -> dict:
    """AF5: pair findings of ONE decision new in this change against several older decisions, grouped by that decision."""
    groups: dict[tuple[str, str], list] = {}
    for item in pairs:
        newer = [identifier for identifier in item.decision_ids if fresh(identifier)]
        if len(newer) == 1:
            groups.setdefault((newer[0], item.code), []).append(item)
    return {key: group for key, group in groups.items() if len(group) >= STAR_MIN_PARTNERS}


def _star_findings(stars: dict, before: State) -> list[Finding]:
    """One triage_required (or candidate_conflict) item per new decision with its partners listed and ONE waive command."""
    out: list[Finding] = []
    for (root, code), group in stars.items():
        partners = sorted({identifier for item in group for identifier in item.decision_ids if identifier != root})
        level = "error" if any(item.level == "error" for item in group) else group[0].level
        listed = ", ".join(f"{identifier[:12]}" for identifier in partners[:STAR_LISTED_MAX]) + (
            f" and {len(partners) - STAR_LISTED_MAX} more" if len(partners) > STAR_LISTED_MAX else "")
        command = f"decigraph triage waive --around {root} --ids {root} {' '.join(partners)} -m \"independent: why\""
        blocks = " It blocks the merge until it is triaged." if level == "error" else ""
        out.append(Finding(
            code, level,
            f"One decision ({root[:12]}) is flagged against {len(partners)} accepted decisions that cover the same "
            f"scope ({listed}); the first pair reads: {group[0].message.split(' (')[0][:160]}.{blocks} If they are "
            f"independent, a person who proposed none of them settles every pair with one command: `{command}`. If "
            "it really conflicts with some, link those pairs `conflicts_with` or supersede one of each pair.",
            (root, *partners), count=len(group)))
    return out


CROSS_PATH_LISTED_MAX = 50     # a templated import can raise hundreds of these (warning only); past this, one summary


def _cap_cross_path(findings: list[Finding]) -> list[Finding]:
    """AF5: the first CROSS_PATH_LISTED_MAX cross_path_candidate warnings stay as they are, the rest become ONE summary."""
    kept: list[Finding] = []
    extra: list[Finding] = []
    seen = 0
    for item in findings:
        if item.code != candidates.CROSS_PATH_CODE:
            kept.append(item)
        elif seen < CROSS_PATH_LISTED_MAX:
            seen += 1
            kept.append(item)
        else:
            extra.append(item)
    if extra:
        ids = tuple(dict.fromkeys(identifier for item in extra for identifier in item.decision_ids))
        kept.append(Finding(
            candidates.CROSS_PATH_CODE, "warning",
            f"{len(extra)} more cross_path_candidate pair(s) are not listed (the first {CROSS_PATH_LISTED_MAX} are above): "
            "decisions in other folders whose titles share topic words and look contradictory. A templated import "
            "does this. Run `decigraph review --json` for every pair, or `decigraph link A conflicts_with B` for a real one; "
            "this warning never blocks a merge.", ids, count=len(extra)))
    return kept


def _bulk_waiver_findings(new_events: list[JournalEvent]) -> list[Finding]:
    """H41: a bulk triage waiver (`decigraph triage waive`) is ONE info finding with the number of pairs it covers.

    Each pair still has to count on its own (a person who proposed neither decision, a note); an agent's bulk
    waiver is a warning because none of its pairs settle triage."""
    found: list[Finding] = []
    for event in new_events:
        if event.action != "link" or not event.note.startswith("[bulk-waiver n="):
            continue
        reason = event.note.partition("] ")[2]
        count = len(event.edge_ids)
        who = event.actor.display()
        if event.actor.kind != "human":
            found.append(Finding(
                "bulk_triage_waiver_not_counted", "warning",
                f"{who} (an agent) recorded a bulk triage waiver for {count} pair(s); only a person can waive triage, "
                "so none of them count.", count=count))
            continue
        found.append(Finding(
            "bulk_triage_waiver", "info",
            f"{who} waived triage for {count} candidate pair(s) in one bulk waiver ({reason.strip() or 'no reason'}). "
            "It covers those pairs only; a pair involving a decision they proposed does not count, and pairs that "
            "appear later need their own triage.", count=count))
    return found


def _merge_choice_findings(after: State, new_events: list[JournalEvent], titles: dict[str, str], *, evidence=None) -> list[Finding]:
    """What a ``decigraph repair`` in this change recorded, visible in the PR comment (warnings, not just info).

    ``rejection_overridden``: a person kept a file over another person's reject (``--keep-over-rejection``); the
    message names both. ``merge_choice_recorded``: the relink dropped another branch's accept, deprecate or implement;
    one finding per decision, listing what was dropped, so the comment says once what the merge choice discarded.
    """
    relinks = [event for event in new_events if event.action == verify.RELINK and event.actor.kind == "human"
               and event.decision_ids]
    if not relinks:
        return []
    events = after.hashed_events()
    groups = verify.group_by_primary(events)
    found: list[Finding] = []
    for event in relinks:
        identifier = event.decision_ids[0]
        title = titles.get(identifier, identifier)
        group = groups.get(identifier, [])
        overridden = bool(verify._KEPT_OVER_REJECTION.search(event.note or ""))
        if overridden:
            rejecters = sorted({item.event.actor.display() for item in group
                                if item.event.action == "reject" and item.event.actor.kind == "human"})
            who = ", ".join(rejecters) or "a person"
            found.append(Finding(
                "rejection_overridden", "warning",
                f"'{title}': {event.actor.display()} recorded keeping this decision over {who}'s rejection "
                f"(`decigraph repair --keep-over-rejection`, event {event.event_id}). One person overruled another "
                "person's reject; a second approver should confirm that this is intended.", (identifier,)))
        current = after.decision_hashes.get(identifier)
        if "dropped" not in (event.note or "") or not verify.has_fork(group):
            continue
        dropped = [item for item in verify.dropped_changes(group, identifier, current, recorded=True, evidence=evidence)
                   if item.event.action in ("accept", "deprecate", "implement", "supersede")
                   or (item.event.action == "reject" and not overridden)]
        if dropped:
            found.append(Finding(
                "merge_choice_recorded", "warning",
                f"'{title}': recorded merge choice: {event.actor.display()} kept one branch's file and the merge "
                "dropped " + "; ".join(f"{item.event.action} by {item.event.actor.display()} (event {item.event.event_id})"
                                       for item in dropped)
                + ". Re-apply it with decigraph if it is still wanted.", (identifier,)))
    return found


def _retired_quorum_findings(policy: DecisionPolicy, before: State, after: State,
                             new_events: list[JournalEvent]) -> list[Finding]:
    """``retired_below_quorum``: an ACCEPTED decision was deprecated by fewer people than ``required_approvals``.

    People counted: whoever recorded the deprecate plus everyone who recorded a ``[retire-vote]`` comment for it.
    A warning (it fails ``--fail-on warnings``); an error when the base policy sets ``retire_requires_quorum``.
    """
    needed = policy.required_approvals
    retired = [event for event in new_events if event.action == "deprecate" and event.decision_ids
               and (previous := before.decisions.get(event.decision_ids[0])) is not None
               and previous.status == "accepted"]
    if needed <= 1 or not retired:
        return []
    votes: dict[str, set[str]] = {}
    for event in after.events:
        if event.action == "comment" and event.note.startswith(RETIRE_VOTE) and event.actor.kind == "human":
            for decision_id in event.decision_ids[:1]:
                votes.setdefault(decision_id, set()).add(event.actor.label())
    found: list[Finding] = []
    for event in retired:
        identifier = event.decision_ids[0]
        people = votes.get(identifier, set()) | ({event.actor.label()} if event.actor.kind == "human" else set())
        if len(people) >= needed:
            continue
        title = before.decisions[identifier].title
        found.append(Finding(
            "retired_below_quorum", "error" if policy.retire_requires_quorum else "warning",
            f"'{title}' was accepted with {needed} approvals but {event.actor.display()} retired it (deprecate) with "
            f"{len(people)} of {needed} people. Have {needed - len(people)} more approver(s) run `decigraph deprecate` "
            "on it too"
            + ("" if policy.retire_requires_quorum else
               ", or set `retire_requires_quorum: true` in config.yaml so the service collects them first")
            + ".", (identifier,)))
    return found


def _bulk_action_findings(new_events: list[JournalEvent]) -> list[Finding]:
    """A bulk accept or approve in this change: one warning per person and action with the number of decisions.

    Not a tamper warning: it fails ``--fail-on warnings`` only. It says a batch was decided as one act."""
    # AF5: a normal quorum (each decision approved or accepted by several different people in this change) is not
    # one person deciding a batch alone, so those events do not count towards a bulk act.
    deciders: dict[str, set[str]] = {}
    for event in new_events:
        if event.action in ("accept", "approve"):
            for decision_id in event.decision_ids:
                deciders.setdefault(decision_id, set()).add(event.actor.principal())
    alone = [event for event in new_events
             if event.action not in ("accept", "approve")
             or any(len(deciders.get(decision_id, ())) < 2 for decision_id in event.decision_ids)]
    return [Finding("bulk_action", "warning", verify.bulk_message(item), count=item.count)
            for item in verify.bulk_actions(alone)]


def _env_actor_findings(new_events: list[JournalEvent]) -> list[Finding]:
    """Events recorded with DECIGRAPH_ACTOR=human:X while an agent's marker variables were set (a tripwire only)."""
    from decigraph.identity import ENV_ACTOR_MARK
    by_person: dict[str, list[JournalEvent]] = {}
    for event in new_events:
        if ENV_ACTOR_MARK in event.note:
            by_person.setdefault(event.actor.id, []).append(event)
    return [Finding(
        "actor_env_override", "warning",
        f"{len(events)} event(s) as {who} ({', '.join(sorted({e.action for e in events}))}) were recorded with "
        "DECIGRAPH_ACTOR set to that person inside a shell that carried an agent marker (CLAUDECODE or similar): an "
        "agent may have spoken as them. Ask that person whether they did this. It is a tripwire, not a lock: "
        "removing the markers hides it.",
        tuple(dict.fromkeys(d for e in events[:5] for d in e.decision_ids[:1])), count=len(events))
        for who, events in sorted(by_person.items())]


def _quote(text: str, limit: int = 300) -> str:
    text = " ".join(text.split())
    return '"' + (text if len(text) <= limit else text[:limit - 1] + "…") + '"'


def _migrate_findings(policy: DecisionPolicy, new_events: list[JournalEvent], before: State, after: State,
                      directory: str) -> list[Finding]:
    """A journaled ``migrate`` event (decigraph migrate) is fine when it only upgrades the schema.

    Pure migration (the record read at the head equals the base's, so text and every other field are unchanged,
    only the stored schema_version differs): info. A migrate event on a record whose content did change is an error
    (it cannot launder an edit), and the actor must be one the BASE policy lets change accepted decisions.
    """
    migrated: list[str] = []
    found: list[Finding] = []
    for event in new_events:
        if event.action != "migrate":
            continue
        for decision_id in event.decision_ids:
            previous, current = before.decisions.get(decision_id), after.decisions.get(decision_id)
            title = (current or previous).title if (current or previous) else decision_id
            path = f"{directory}/decisions/{decision_id}.md"
            try:
                policy.check("rescope", event.actor)
            except PolicyViolation as error:
                found.append(Finding(
                    "policy_violation", "error",
                    f"'{title}': migrate by {event.actor.display()} is not allowed: {error} "
                    f"(rules from the base branch's {CONFIG_FILENAME})", (decision_id,), path))
                continue
            if previous is None or current is None or previous != current:
                found.append(Finding(
                    "migrate_not_pure", "error",
                    f"'{title}': a migrate event is recorded, but the record's content changed. Migration may only "
                    "change the schema version, never the text or any other field.", (decision_id,), path))
            else:
                migrated.append(decision_id)
    if migrated:
        found.append(Finding(
            "schema_migrated", "info",
            f"{len(migrated)} decision file(s) were migrated to a newer schema version; content is unchanged.",
            tuple(sorted(set(migrated)))))
    return found


def _approval_binding_findings(before: State, after: State, directory: str) -> list[Finding]:
    """X7: an approval is only valid for the text it approved."""
    found: list[Finding] = []
    for identifier, decision in after.decisions.items():
        if not decision.approvals:
            continue
        digest = decision.text_digest()
        previous = before.decisions.get(identifier)
        old_digest = previous.text_digest() if previous is not None else None
        old_keys = {(s.by, s.at) for s in previous.approvals} if previous is not None else set()
        for signoff in decision.approvals:
            if signoff.content_hash is not None:
                bad = signoff.content_hash != digest
            else:
                bad = old_digest is not None and old_digest != digest and (signoff.by, signoff.at) in old_keys
            if bad:
                found.append(Finding(
                    "approval_content_changed", "error",
                    f"'{decision.title}': the approval by {signoff.by} was given for different text than the "
                    "decision now has. Changing the text after approval invalidates it; propose again or "
                    "amend through decigraph so approvals are collected anew.", (identifier,),
                    f"{directory}/decisions/{identifier}.md"))
    return found


def _quorum_reach_findings(root: Path, base_commit: str, head: str | None, directory: str,
                           base_policy: DecisionPolicy, after: State, added: set[str] = frozenset()) -> list[Finding]:
    """quorum_unreachable (warning): the rules that will govern after this change cannot gather their approvals.

    Reported as new only when the head's rules introduce the problem; a problem the base already had is folded away.
    """
    from decigraph import reachability
    path = f"{directory}/{CONFIG_FILENAME}"
    head_policy = _parse_policy(_config_text(root, head, directory)) or base_policy
    already = set(reachability.policy_problems(base_policy))
    found = [Finding("quorum_unreachable", "warning", text.partition(": ")[2], path=path, new=text not in already)
             for text in reachability.policy_problems(head_policy)]
    base_problems = reachability.decision_problems(base_policy, list(after.decisions.values()))
    base_scopes = {text for _, text in base_problems}
    base_stuck = {decision.id for decision, _ in base_problems}
    made_stuck = []
    for decision, text in reachability.decision_problems(head_policy, list(after.decisions.values())):
        retire = f"decigraph reject {decision.id} --reason \"cannot reach quorum\""
        if decision.id not in added and decision.id not in base_stuck:
            made_stuck.append(decision)          # AF5: one finding for what THIS policy change strands
            continue
        if text in base_scopes and decision.id not in added:
            # H68: a proposal the base already could not satisfy is one info line, not a new warning on every pull request
            found.append(Finding("stuck_proposal", "info", f"Stuck proposal: {text} To retire it: `{retire}`.",
                                 (decision.id,), new=False))
        else:
            found.append(Finding("quorum_unreachable", "warning", f"{text} If it should not wait for that, retire it: "
                                 f"`{retire}`.", (decision.id,), new=True))
    stuck_ids = {d.id for d in made_stuck}
    for decision in after.decisions.values():       # AF5: the approvers list alone (no path rule) can strand a proposal too
        if (decision.status == "proposed" and decision.id not in added and decision.id not in stuck_ids
                and reachability.eligible(base_policy, decision) >= base_policy.required_approvals
                and reachability.eligible(head_policy, decision) < head_policy.required_approvals):
            made_stuck.append(decision)
    if made_stuck:
        names = "; ".join(f"'{d.title}' (proposed by {reachability.proposer_of(d) or 'unknown'})" for d in made_stuck[:5]) + (
            f" and {len(made_stuck) - 5} more" if len(made_stuck) > 5 else "")
        found.append(Finding(
            "policy_makes_unratifiable", "warning",
            f"This change makes {len(made_stuck)} existing decision(s) impossible to ratify under the new rules "
            f"({head_policy.required_approvals} approval(s) needed, self-approval "
            f"{'allowed' if head_policy.allow_self_approval else 'not allowed'}): {names}. Their proposer cannot count "
            "toward the quorum and nobody else is left to supply it. Fix: add another approver in the same pull "
            "request (a CODEOWNER approves it), or loosen required_approvals, or retire them first "
            "(`decigraph reject <id> --reason \"cannot reach quorum\"`); a correction of an accepted decision "
            "needs a fresh quorum too, so the same people are stuck there.",
            tuple(d.id for d in made_stuck), path=path))
    found += _narrowing_findings(base_policy, head_policy, after, path, added)
    return found


def _narrowing_findings(base_policy: DecisionPolicy, head_policy: DecisionPolicy, after: State, path: str,
                        added: set[str]) -> list[Finding]:
    """policy_narrows_in_flight (warning): proposals the base rules could decide that the head's rules cannot."""
    if base_policy.path_approvers == head_policy.path_approvers and base_policy.approvers == head_policy.approvers:
        return []
    from decigraph import reachability
    stranded = [decision for decision in after.decisions.values() if decision.status == "proposed"
                and decision.id not in added and reachability.eligible(base_policy, decision) >= base_policy.required_approvals
                and reachability.eligible(head_policy, decision) < head_policy.required_approvals]
    if not stranded:
        return []
    names = "; ".join(f"'{decision.title}'" for decision in stranded[:5]) + (
        f" and {len(stranded) - 5} more" if len(stranded) > 5 else "")
    return [Finding("policy_narrows_in_flight", "warning",
                    f"This change narrows who may decide, and {len(stranded)} proposal(s) already waiting can no longer "
                    f"gather {head_policy.required_approvals} approval(s) from the people the new rules allow: {names}. "
                    "Widen the rule again, or retire them (decigraph reject <id>) before merging.",
                    tuple(decision.id for decision in stranded), path=path)]


LARGE_CHANGE = 300      # H62: above this many touched decisions, overlap is summarised per component (not pair by pair)


def _overlap_summaries(decisions: dict, touched: set[str]) -> list[Finding]:
    """One info finding per component shared by a changed accepted decision and others (pair counts, no pair list)."""
    groups: dict[str, list[str]] = {}
    for decision in sorted(decisions.values(), key=lambda item: item.id):
        if decision.status != "accepted":
            continue
        for component in {c.lower() for c in decision.scope.components}:
            groups.setdefault(component, []).append(decision.id)
    found: list[Finding] = []
    for component, members in sorted(groups.items()):
        changed = [i for i in members if i in touched]
        if not changed:
            continue
        total, mine = len(members), len(changed)
        pairs = mine * (total - mine) + mine * (mine - 1) // 2
        if pairs:
            found.append(Finding(
                "accepted_scope_overlap", "info",
                f"{mine} changed and {total - mine} other accepted decisions share component {component} "
                f"({pairs} overlapping pairs; `decigraph validate --overlaps` lists every pair).",
                tuple(changed[:2]), count=pairs))
    return found


OVERLAP_INFO_PER_FOLDER = 10     # H54: more overlap info lines than this per folder collapse into "and N more"


def _overlap_folder(decisions: dict, ids: tuple[str, ...]) -> str:
    """The first path (or component) two decisions share: the folder their overlap is reported under."""
    from decigraph.graph.merge import MergeAnalyzer
    pair = [decisions[i] for i in ids if i in decisions]
    if len(pair) < 2:
        return "the same code"
    paths = sorted(MergeAnalyzer._overlapping_paths(pair[0].scope.paths, pair[1].scope.paths))
    if paths:
        return paths[0].rstrip("/") or paths[0]
    components = sorted(set(pair[0].scope.components) & set(pair[1].scope.components))
    return f"component {components[0]}" if components else "the same code"


GROUP_INFO_AT = 50      # more informational findings of one code than this become one grouped finding
_GROUPED_INFO = {
    "awaiting_decision": "{n} proposed decisions are waiting for a person to accept or reject them",
    "actor_unchecked": "{n} actor checks could not be completed (informational); the first: {first}",
}


def _group_info(findings: list[Finding]) -> list[Finding]:
    """A change adding thousands of decisions must not produce thousands of identical info findings.

    For each code in ``_GROUPED_INFO`` with more than ``GROUP_INFO_AT`` findings, keep one finding that carries the
    count and every decision id (``--json`` stays complete); errors, conflicts and warnings are never grouped.
    """
    by_code: dict[str, list[Finding]] = {}
    for finding in findings:
        if finding.code in _GROUPED_INFO and finding.level == "info":
            by_code.setdefault(finding.code, []).append(finding)
    drop: set[int] = set()
    grouped: list[Finding] = []
    for code, items in by_code.items():
        if len(items) <= GROUP_INFO_AT:
            continue
        drop.update(id(item) for item in items)
        ids = tuple(dict.fromkeys(identifier for item in items for identifier in item.decision_ids))
        grouped.append(Finding(code, "info", _GROUPED_INFO[code].format(n=len(items), first=items[0].message),
                               ids, new=any(item.new for item in items), count=len(items)))
    return [finding for finding in findings if id(finding) not in drop] + grouped


def _regression_findings(before: State, after: State, titles: dict[str, str]) -> list[Finding]:
    """status_regression: a retired decision (superseded, rejected, deprecated) that is proposed or accepted again."""
    before_status, after_status = _statuses(before), _statuses(after)     # once: a per-decision call is quadratic
    known = {issue.decision_ids for issue in verify.status_regression_issues(
        before.hashed_events(), before_status, titles, hashes=before.decision_hashes)}
    found = [Finding(issue.code, issue.level, issue.message, issue.decision_ids, new=issue.decision_ids not in known)
             for issue in verify.status_regression_issues(after.hashed_events(), after_status, titles,
                                                        hashes=after.decision_hashes)]
    covered = {finding.decision_ids for finding in found}
    after_events = after.hashed_events()
    for identifier, decision in sorted(after.decisions.items()):
        previous = before.decisions.get(identifier)
        if previous is None or (identifier,) in covered:
            continue
        was, now = before_status[identifier], after_status[identifier]
        if was in verify.TERMINAL_STATUSES and now in verify.LIVE_STATUSES:
            if was == "rejected" and verify.kept_over_rejection(after_events, identifier):
                continue            # an approver recorded keeping the file over the rejection (repair --keep-over-rejection)
            found.append(Finding("status_regression", "error",
                                 verify.regression_message(titles.get(identifier, identifier), now, was, None),
                                 (identifier,)))
    return found


def review(root: str | Path, base: str, head: str | None = None, *, directory: str = ".decisions",
           platform=None, local: bool = False, merge_group: bool = False) -> ReviewReport:
    """Compare the decision graph at "base" with "head" (the working tree when head is None).

    "local" marks a preflight on a developer machine: approval checks that need GitHub cannot run and are
    reported as info (``verification_skipped_local``) instead of failing. CI never sets it.

    "merge_group" marks a GitHub merge-queue run (H63): it has no pull request, so the GitHub approval check cannot
    run. That is reported as info (``verification_skipped_merge_group``) because every queued pull request had its own
    ``pull_request`` run, where approvals were verified; hashes, chains, signing, policy and quorum are still checked.
    """
    root = Path(root)
    check_ref(base)
    if head is not None:
        check_ref(head)
    shallow = False
    try:
        base_commit = gitio.run(root, "merge-base", base, head or "HEAD").strip()
    except gitio.GitError:
        # A shallow clone has no common ancestor to find. Comparing with the base tip is exact
        # when head is the merge of the two, and can misreport changes made on the base otherwise.
        base_commit = gitio.run(root, "rev-parse", "--verify", f"{base}^{{commit}}").strip()
        shallow = True
    before = state_at(root, base_commit, directory)
    after = state_at(root, head, directory) if head else worktree_state(root, directory)
    report = ReviewReport(base=base, head=head or "working tree", shallow=shallow)
    if not shallow and base_commit != gitio.run(root, "rev-parse", "--verify", f"{base}^{{commit}}").strip():
        report.merge_base = base_commit
    report.titles = {identifier: decision.title for identifier, decision in {**before.decisions, **after.decisions}.items()}

    known_unreadable = set(before.unreadable)
    for path in after.unreadable:
        report.findings.append(Finding(
            "unreadable_record", "error",
            f"{path} cannot be read as a decision record: {after.unreadable_reasons.get(path, 'it is not a valid record')}.",
            path=path, new=path not in known_unreadable))

    known_conflicted = set(before.conflicted)
    for path in after.conflicted:
        report.findings.append(Finding("conflict_markers", "error", verify.conflict_message(path), path=path,
                                       new=path not in known_conflicted))

    for event_id, paths in sorted(after.duplicate_events.items()):
        report.findings.append(Finding(
            "journal_duplicate_event", "error", verify.duplicate_event_message(event_id, paths), path=paths[-1],
            new=event_id not in before.duplicate_events))

    for path, blob in sorted(after.stray.items()):
        report.findings.append(Finding(
            "stray_decision_file", "error", verify.stray_message(path), path=path,
            new=before.stray.get(path) != blob))

    # Who made each change: the newest journal event added by this change.
    old_event_ids = {event.event_id for event in before.events}
    new_events = [event for event in after.events if event.event_id not in old_event_ids]
    new_hashed = [item for item in after.hashed_events() if item.event.event_id not in old_event_ids]

    writers: dict[str, list[str]] = {}
    for event in sorted(new_events, key=lambda e: (e.timestamp, e.event_id)):
        for decision_id in event.decision_ids:
            names = writers.setdefault(decision_id, [])
            if event.actor.display() not in names:
                names.append(event.actor.display())

    def last_actor(decision_id: str) -> str:
        """Everyone who wrote a new journal event about the decision, first to last (the proposer first)."""
        names = writers.get(decision_id)
        if not names:
            return "no journal event"
        return ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")

    policy, policy_findings = _policy_findings(root, base_commit, head, directory, platform)
    from decigraph.approval_evidence import snapshot_lookup
    from decigraph.merge_evidence import MergeEvidence
    from decigraph import quorum
    evidence = MergeEvidence(snapshot_lookup(root, directory, head or "HEAD", states=(before, after)),
                             policy.required_approvals, historical_policy=lambda: quorum.policy_history(root, directory, base_commit),
                             new_events={event.event_id for event in new_events})
    touched_merges = {identifier for identifier, digest in after.decision_hashes.items()
                      if before.decision_hashes.get(identifier) != digest}
    touched_merges.update(identifier for event in new_events for identifier in event.decision_ids)
    merge_ids = {event.event_id for event in after.events if event.action == verify.MERGE
                 and event.decision_ids and event.decision_ids[0] in touched_merges}
    policy_unsigned = _policy_history_findings(root, base_commit, head, directory, policy, policy_findings)
    report.findings.extend(policy_findings)
    report.findings.extend(policy_unsigned)
    report.findings.extend(_governance_findings(root, base_commit, head, directory))
    report.findings.extend(_journal_findings(root, base_commit, head, directory))
    report.findings.extend(_meta_file_findings(root, base_commit, head, directory))
    report.findings.extend(_quorum_reach_findings(root, base_commit, head, directory, policy, after,
                                                  added=set(after.decisions) - set(before.decisions)))
    for issue in verify.check_chain(before.hashed_events(), new_hashed, policy.clock_skew, enforce_clock=True):
        title = report.titles.get(issue.decision_ids[0], issue.decision_ids[0])
        report.findings.append(Finding(issue.code, issue.level, f"'{title}': {issue.message}", issue.decision_ids))
    report.findings.extend(Finding(issue.code, issue.level,
                                   f"'{report.titles.get(issue.decision_ids[0], issue.decision_ids[0])}': {issue.message}",
                                   issue.decision_ids)
                           for issue in [*verify.check_relinks(after.hashed_events(), {e.event_id for e in new_events}),
                                         *verify.check_merges(after.hashed_events(), merge_ids, evidence=evidence)])
    report.findings.extend(_regression_findings(before, after, report.titles))
    report.findings.extend(_merge_choice_findings(after, new_events, report.titles, evidence=evidence))
    report.findings.extend(_retired_quorum_findings(policy, before, after, new_events))
    report.findings.extend(_policy_violations(policy, new_events, after, before))
    report.findings.extend(_quorum_findings(root, base_commit, directory, policy, before, after, new_events, head))
    report.findings.extend(_path_violations(policy, new_events, after, before))
    report.findings.extend(_tip_policy_findings(root, base, base_commit, shallow, directory, policy, new_events,
                                                after, before, report.findings))
    # H54: a weak setting the base already has is not "introduced here"; one that only the head's config has is.
    head_policy = _parse_policy(_config_text(root, head, directory)) or policy
    already_weak = set(policy.diagnostics())
    for code, warning in dict.fromkeys([*policy.diagnostics(), *head_policy.diagnostics()]):
        if code == "approver_without_identity":
            continue            # doctor, validate and `doctor --strict` say it; turning verify_approvals on stays a clean tightening
        # a path rule naming someone outside approvers fails at the first approve: an error in the config PR itself
        level = "error" if code == "path_approver_not_listed" else "warning"
        report.findings.append(Finding(code, level, warning, path=f"{directory}/{CONFIG_FILENAME}",
                                       new=(code, warning) not in already_weak))
    report.findings.extend(_stale_base_findings(root, base, report.merge_base, directory))
    if (before.decisions or before.events) and not after.decisions and not after.events:
        report.findings.append(Finding(
            "decisions_removed", "error",
            f"Every decision record and journal event under {directory}/ was removed. The base has "
            f"{len(before.decisions)} decisions; deleting the folder is not a way to retire them. Deprecate or "
            "supersede decisions instead.", path=directory))
    if policy.verify_approvals and platform is None and local:
        report.findings.append(Finding(
            "verification_skipped_local", "info",
            "Local preflight: the base policy sets verify_approvals, so approvals are checked against GitHub "
            "reviews on the pull request. They were not checked here (no --github-repo, --pr and GITHUB_TOKEN). "
            "Everything else was checked; CI still verifies approvals and fails when they are missing."))
    elif policy.verify_approvals and platform is None and merge_group:
        report.findings.append(Finding(
            "verification_skipped_merge_group", "info",
            "This is a merge-queue (merge_group) run: it has no pull request, so approvals were not checked against "
            "GitHub reviews here. Each queued pull request had its own pull_request run, where verify_approvals "
            "checked them, so keep that run a required check. Hashes, chains, signing, policy and quorum were "
            "checked on the queue commit."))
    elif policy.verify_approvals and platform is None:
        report.findings.append(Finding(
            "verification_skipped", "error",
            "The base policy sets verify_approvals, but this review was given no GitHub repository, pull request "
            "or token, so approvals were not checked against GitHub. Run it on a pull_request event (the Action "
            "does) or pass --github-repo, --pr and GITHUB_TOKEN; for a local preflight use --local. "
            "Approvals are not trusted until they are verified."))
    report.findings.extend(authorship.findings_for(
        root, base_commit, head, directory, policy, before.hashed_events(), new_hashed, platform=platform))
    if policy.verify_approvals and platform is not None:
        from decigraph import approvals_check
        report.findings.extend(approvals_check.verify_change(
            root, base_commit, policy, new_events, before, after, platform, directory))
        report.findings = approvals_check.dedupe_self_approval(report.findings)

    touched: set[str] = set()
    for identifier, decision in sorted(after.decisions.items(), key=lambda item: item[1].created_at):
        previous = before.decisions.get(identifier)
        if previous is None:
            report.changes.append(DecisionChange(decision, "added", None, decision.status, last_actor(identifier)))
        elif previous != decision:
            report.changes.append(DecisionChange(decision, "changed", previous.status, decision.status,
                                                 last_actor(identifier)))
        else:
            continue
        touched.add(identifier)
    all_after = after.hashed_events()
    groups = verify.group_by_primary(all_after)
    new_index, all_index = verify.changes_index(new_hashed), verify.changes_index(all_after)
    for identifier in sorted(after.decisions):
        changed = before.decision_hashes.get(identifier) != after.decision_hashes.get(identifier)
        if not changed and identifier not in new_index:
            continue
        report.findings.extend(_record_findings(
            identifier, after.decisions[identifier], before.decisions.get(identifier), new_hashed,
            after.decision_hashes.get(identifier), directory, all_after, changed, groups, (new_index, all_index), evidence=evidence))
    for identifier, decision in before.decisions.items():
        if identifier not in after.decisions:
            report.changes.append(DecisionChange(decision, "removed", decision.status, None, "not recorded"))
            accepted_at_base = decision.status == "accepted"
            shown = f"{directory}/decisions/{identifier}.md"
            if shown in after.unreadable:
                # H54: the file is still there; it just cannot be parsed, so it is not "deleted".
                report.findings.append(Finding(
                    "decision_removed", "error",
                    f"'{decision.title}' cannot be read as a decision record any more" + (" although it was accepted" if accepted_at_base else "")
                    + f": {after.unreadable_reasons.get(shown, 'it is not a valid record')}. The file {shown} is still "
                    "there but does not parse as a decision, so the decision is effectively gone. Restore the file "
                    "from the base branch (or fix it); never hide a decision by corrupting it.",
                    (identifier,), shown))
                continue
            report.findings.append(Finding(
                "decision_removed", "error",
                f"'{decision.title}' was deleted" + (" although it was accepted" if accepted_at_base else "")
                + ". Deprecate or supersede decisions instead so their history is kept.",
                (identifier,), shown))
    report.touched = set(touched)
    report.impact = review_impact(before.decisions, before.edges, after.decisions, after.edges)
    report.edges_added = [edge for identifier, edge in after.edges.items() if identifier not in before.edges]
    report.edges_removed = [edge for identifier, edge in before.edges.items() if identifier not in after.edges]
    changed_edges = {identifier for identifier in after.edges
                     if before.edge_hashes.get(identifier) != after.edge_hashes.get(identifier)}
    report.findings.extend(Finding(issue.code, issue.level, issue.message, issue.decision_ids, issue.path)
                           for issue in verify.edge_issues(after.edges, after.edge_hashes, after.hashed_events(),
                                                           report.titles, only=changed_edges))

    _flag_removed_conflicts(report, before, after, policy, new_events)
    report.findings.extend(_accepted_content_findings(policy, before, after, new_events, directory))
    correction_findings, report.corrections = _correction_findings(policy, before, after, new_events, directory)
    report.findings.extend(correction_findings)
    report.findings.extend(_approval_binding_findings(before, after, directory))
    report.findings.extend(_migrate_findings(policy, new_events, before, after, directory))
    report.findings.extend(_rename_findings(root, base_commit, head, after))
    report.findings.extend(_supersede_scope_findings(report, after))
    coverage: dict[str, candidates.Covering] = {}
    report.findings.extend(_cap_cross_path(_cluster_candidate_findings(
        candidates.review_findings(policy, before, after, coverage), before)))
    report.covering = sorted((entry for entry in coverage.values() if entry.covered_by), key=lambda entry: entry.decision.id)
    report.findings.extend(_bulk_waiver_findings(new_events))
    report.findings.extend(_bulk_action_findings(new_events))
    report.findings.extend(_env_actor_findings(new_events))

    validator = GraphValidator()
    before_report = validator.validate(list(before.decisions.values()), list(before.edges.values()))
    many = len(touched) > LARGE_CHANGE
    after_analysis = MergeAnalyzer(validator).analyze(list(after.decisions.values()), list(after.edges.values()),
                                                      overlaps=False if many else touched)
    if many:       # H62: thousands of changed decisions: summarise overlap per component instead of listing every pair
        report.findings.extend(_overlap_summaries(after.decisions, touched))
    new_errors = set(after_analysis.validation.new_errors_since(before_report))
    old_cycle_edges = {edge_id for issue in before_report.errors for edge_id in issue.cycle_edge_ids}
    for issue in after_analysis.validation.errors:
        message = issue.message
        if issue.cycle_path:
            message += ": " + " -> ".join(
                f"'{report.titles.get(identifier, identifier)}'" for identifier in issue.cycle_path)
        if issue.cycle_edge_ids:
            introduced = sorted(set(issue.cycle_edge_ids) - old_cycle_edges)
            if introduced:
                descriptions = []
                for edge_id in introduced[:10]:
                    edge = after.edges[edge_id]
                    descriptions.append(f"'{report.titles.get(edge.source_id, edge.source_id)}' -> "
                                        f"'{report.titles.get(edge.target_id, edge.target_id)}'")
                message += "; newly cyclic edges: " + ", ".join(descriptions)
                if len(introduced) > 10:
                    message += f" (+{len(introduced) - 10} more)"
        report.findings.append(Finding(issue.code, "error", message, issue.decision_ids,
                                       new=issue in new_errors))
    for issue in after_analysis.validation.warnings:
        if issue.code == "unconfirmed_agent_decision" and set(issue.decision_ids) & touched:
            title = report.titles.get(issue.decision_ids[0], issue.decision_ids[0])
            report.findings.append(Finding(
                issue.code, "warning",
                f"'{title}' was accepted by an AI agent and no person has confirmed it yet", issue.decision_ids))

    before_analysis = MergeAnalyzer(validator).analyze(list(before.decisions.values()), list(before.edges.values()),
                                                       overlaps=False)
    known_conflicts = {_pair_key(item.decision_ids) for item in before_analysis.findings
                       if item.code == "accepted_decisions_conflict"}
    conflicting = {_pair_key(item.decision_ids) for item in after_analysis.findings
                   if item.code == "accepted_decisions_conflict"}
    overlap_seen: dict[str, int] = {}
    overlap_extra: dict[str, tuple[str, ...]] = {}
    for item in after_analysis.findings:
        if item.code == "accepted_decisions_conflict":
            report.findings.append(Finding(item.code, "conflict", item.message, item.decision_ids,
                                           new=_pair_key(item.decision_ids) not in known_conflicts))
        elif (item.code == "accepted_scope_overlap" and set(item.decision_ids) & touched
              and _pair_key(item.decision_ids) not in conflicting):
            # Several decisions governing one file is normal: worth a look, not a warning.
            folder = _overlap_folder(after.decisions, item.decision_ids)
            overlap_seen[folder] = overlap_seen.get(folder, 0) + 1
            if overlap_seen[folder] <= OVERLAP_INFO_PER_FOLDER:
                report.findings.append(Finding(item.code, "info", item.message, item.decision_ids))
            else:
                overlap_extra.setdefault(folder, item.decision_ids[:1])
    for folder, count_seen in overlap_seen.items():
        if count_seen > OVERLAP_INFO_PER_FOLDER:
            more = count_seen - OVERLAP_INFO_PER_FOLDER
            report.findings.append(Finding(
                "accepted_scope_overlap", "info",
                f"and {more} more accepted decisions overlap with the changed ones in {folder} "
                f"({count_seen} in total; `decigraph validate --overlaps` lists every pair).",
                overlap_extra[folder], count=more))

    for change in report.changes:
        if change.change != "removed" and change.after_status == "proposed":
            report.findings.append(Finding(
                "awaiting_decision", "info",
                f"'{change.decision.title}' is proposed and still needs a person to accept or reject it",
                (change.decision.id,)))

    accepted = [decision for decision in after.decisions.values() if decision.status == "accepted"]
    for name in _changed_files(root, base_commit, head, directory):
        governing = [decision for decision in accepted
                     if scope_paths.best_match(decision.scope.paths, name) is not None]
        if governing:
            governing.sort(key=lambda decision: decision.title.lower())
            report.governed.append((name, governing))

    from decigraph.formal_reporting import review_formal
    # A merge base can exist in a shallow clone even though older policy and
    # approval history is missing. Keep the formal comparison fail-closed.
    formal_shallow = gitio.run(root, "rev-parse", "--is-shallow-repository").strip() != "false"
    report.formal = review_formal(before, after, report.findings, shallow=report.shallow or formal_shallow)
    report.findings = _group_info(report.findings)
    order = {"error": 0, "conflict": 1, "warning": 2, "info": 3}
    report.findings.sort(key=lambda finding: (order[finding.level], not finding.new, finding.code, finding.decision_ids))
    return report


# ------------------------------------------------------------------ renderers

def _name(report: ReviewReport, identifier: str) -> str:
    title = report.titles.get(identifier)
    return f"{title} ({_TICK}{identifier[:12]}{_TICK})" if title else f"{_TICK}{identifier[:12]}{_TICK}"


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _conflict_text(report: ReviewReport, finding: Finding) -> str:
    left, right = (finding.decision_ids + ("", ""))[:2]
    return f"{_name(report, left)} conflicts with {_name(report, right)}"


MAX_ROWS = 50           # rows per table in the pull-request comment; ``--json`` is never cut
MAX_OVERLAP_ROWS = 5    # info-only "same code" pairs: a few examples, then a count
MAX_COVERING_DECISIONS = 10   # decisions accepted here whose covering decisions are listed in the comment (JSON has all)


def _more(items: list, shown: int, label: str) -> str:
    """The line that replaces the rows left out of a table: how many, and per finding code when they have one."""
    rest = items[shown:]
    codes: dict[str, int] = {}
    for item in rest:
        code = getattr(item, "code", None)
        if code:
            codes[code] = codes.get(code, 0) + 1
    by_code = " (" + ", ".join(f"{code}: {count}" for code, count in sorted(codes.items())) + ")" if codes else ""
    return f"… {len(rest)} more {label}{by_code}. Use `decigraph review --show-all` or `--format json` for all of them."


def to_markdown(report: ReviewReport, *, fail_on: str = "conflicts", max_files: int = 30,
                show_existing: bool = False, show_all: bool = False, max_rows: int = MAX_ROWS) -> str:
    errors, conflicts, warnings = (report.count(level) for level in ("error", "conflict", "warning"))
    failed = report.failed(fail_on)
    parts = [f"{errors} error{'s' * (errors != 1)}", f"{conflicts} conflict{'s' * (conflicts != 1)}",
             f"{warnings} warning{'s' * (warnings != 1)}"]
    lines = [MARKER, "## Decision review", ""]
    if any(finding.code == "verification_skipped_local" for finding in report.findings):
        # H64: the first thing a reader sees, above the verdict (a green banner would otherwise read as "all checked")
        lines += ["**Not checked here:** approvals against GitHub reviews (`verify_approvals` is on, and a local run has "
                  "no pull request or token). CI checks them and fails the pull request when they are missing.", ""]
    if any(finding.code == "verification_skipped_merge_group" for finding in report.findings):
        lines += ["**Not checked here:** approvals against GitHub reviews (`verify_approvals` is on, and a merge-queue run "
                  "has no pull request). Each queued pull request's own `pull_request` run checked them.", ""]
    lines += [f"**{'Failed' if failed else 'Passed'}** — " + ", ".join(parts)
             + f". Compared {_TICK}{report.base}{_TICK}"
             + (f" (merge base {_TICK}{report.merge_base[:8]}{_TICK})" if report.merge_base else "")
             + (" with the working tree" if report.head == "working tree" else f" with {_TICK}{report.head}{_TICK}")
             + ".", ""]
    if report.shallow:
        lines += ["History here is shallow, so the comparison is against the tip of the base branch. "
                  "Fetch full history (fetch-depth: 0) for exact results.", ""]
    for finding in report.findings:
        if finding.code == "policy_strengthened":      # tightening passes; say so in one visible line
            lines += [f"**Policy tightened:** {_cell(finding.message)} This is not a failure.", ""]
            break
    body_start = len(lines)
    if report.formal is not None:
        from decigraph.formal_reporting import markdown_lines
        lines.extend(markdown_lines(report.formal, row_cap=sys.maxsize if show_all else max_rows))

    existing = [finding for finding in report.findings
                if not finding.new and finding.level in ("conflict", "error", "warning")]
    shown = report.findings if show_existing else [finding for finding in report.findings if finding.new or finding not in existing]
    row_cap = sys.maxsize if show_all else max_rows
    conflict_rows = [finding for finding in shown if finding.level == "conflict"]
    if conflict_rows:
        lines += ["### Conflicting decisions", "", "| Decision | Conflicts with | Introduced here |", "|---|---|---|"]
        for finding in conflict_rows[:row_cap]:
            left, right = (finding.decision_ids + ("", ""))[:2]
            lines.append(f"| {_cell(_name(report, left))} | {_cell(_name(report, right))} | {'yes' if finding.new else 'no'} |")
        if len(conflict_rows) > row_cap:
            lines += ["", _more(conflict_rows, row_cap, "conflicts")]
        lines += ["", "Both decisions are accepted and marked as conflicting. Supersede or deprecate one of them, "
                      "or remove the conflict link if it no longer applies.", ""]

    problem_rows = [finding for finding in shown if finding.level in ("error", "warning")]
    if problem_rows:
        lines += ["### Problems", "", "| Level | Problem | Introduced here |", "|---|---|---|"]
        for finding in problem_rows[:row_cap]:
            lines.append(f"| {finding.level} | {_cell(finding.message)} | {'yes' if finding.new else 'no'} |")
        if len(problem_rows) > row_cap:
            totals: dict[str, int] = {}
            for finding in problem_rows:
                totals[finding.code] = totals.get(finding.code, 0) + 1
            lines += ["", _more(problem_rows, row_cap, "problems"),
                      f"More than {row_cap} problems: " + ", ".join(
                          f"{code}: {count}" for code, count in sorted(totals.items(), key=lambda pair: (-pair[1], pair[0])))]
        lines.append("")

    impact = report.impact
    if impact and (impact.dependent_revalidation or impact.conflict_revalidation or impact.unavailable_dependencies):
        lines += ["### Decision impact (review candidates, not proven contradictions)", "",
                  f"{len(impact.dependent_revalidation)} dependent decision(s) and "
                  f"{len(impact.conflict_revalidation)} conflict endpoint(s) require revalidation.", ""]
        for identifier in impact.dependent_revalidation[:row_cap]:
            path = impact.path(identifier, after=True) or impact.path(identifier, after=False)
            witness = " -> ".join(_name(report, item) for item in path[:8]) if path else "changed dependency"
            if path and len(path) > 8:
                witness += f" ... ({len(path)} decisions)"
            lines.append(f"- {_cell(_name(report, identifier))}: {_cell(witness)}")
        if len(impact.dependent_revalidation) > row_cap:
            lines.append(f"... {len(impact.dependent_revalidation) - row_cap} more; use --format json.")
        for identifier in impact.conflict_revalidation[:row_cap]:
            lines.append(f"- Revalidate conflict endpoint: {_cell(_name(report, identifier))}")
        for item in impact.unavailable_dependencies[:row_cap]:
            lines.append(f"- Revalidate explicit dependency: {_cell(_name(report, item['decision_id']))} -> "
                         f"{_cell(_name(report, item['target_id']))} ({_cell(item['target_status'])})")
        if impact.potentially_affected_paths:
            lines.append("- Potential code scopes: " + _cell(", ".join(impact.potentially_affected_paths[:row_cap])))
        lines.append("")

    if report.corrections:
        lines += ["### Corrected text (old and new)", ""]
        for view in report.corrections[:row_cap]:
            lines.append(f"**{_cell(view.title)}**, corrected by {_cell(view.by)}"
                         + (f" ({_cell('; '.join(view.reasons))})" if any(view.reasons) else "") + ":")
            for name, old, new in view.fields:
                lines += ["", f"- {name}, was: {_cell(_quote(old, 600))}", f"- {name}, now: {_cell(_quote(new, 600))}"]
            if view.signals:
                lines += ["", "May change the meaning: " + _cell("; ".join(view.signals[:4]))]
            lines.append("")

    if report.changes or report.edges_added or report.edges_removed:
        lines += ["### Decision changes", "", "| Change | Decision | Status | By |", "|---|---|---|---|"]
        for change in report.changes[:row_cap]:
            if change.change == "added":
                status = change.after_status
            elif change.change == "removed":
                status = f"{change.before_status} → deleted"
            elif change.before_status != change.after_status:
                status = f"{change.before_status} → {change.after_status}"
            else:
                status = change.after_status
            lines.append(f"| {change.change} | {_cell(_name(report, change.decision.id))} | {status} | {_cell(change.by)} |")
        for edge in report.edges_added[:row_cap]:
            lines.append(f"| linked | {_cell(_name(report, edge.source_id))} {edge.relation.value.replace('_', ' ')} "
                         f"{_cell(_name(report, edge.target_id))} | | {_cell((edge.created_by or '').partition(':')[2])} |")
        for edge in report.edges_removed[:row_cap]:
            lines.append(f"| unlinked | {_cell(_name(report, edge.source_id))} {edge.relation.value.replace('_', ' ')} "
                         f"{_cell(_name(report, edge.target_id))} | | |")
        hidden = [*report.changes[row_cap:], *report.edges_added[row_cap:], *report.edges_removed[row_cap:]]
        if hidden:
            counts = {kind: sum(1 for change in report.changes[row_cap:] if change.change == kind)
                      for kind in ("added", "changed", "removed")}
            summary = ", ".join(f"{count} {kind}" for kind, count in counts.items() if count)
            lines += ["", f"… {len(hidden)} more changes ({summary or 'links'}). "
                          "Use `decigraph review --show-all` or `--format json` for all of them."]
        lines.append("")

    if existing and not show_existing:
        lines += [f"<details><summary>{len(existing)} pre-existing problem{'s' * (len(existing) != 1)} "
                  "(already on the base branch, not caused by this change)</summary>", ""]
        lines += [f"- {finding.level}: {_cell(finding.message if finding.level != 'conflict' else _conflict_text(report, finding))}"
                  for finding in existing[:row_cap]]
        if len(existing) > row_cap:
            lines += ["", _more(existing, row_cap, "pre-existing problems")]
        lines += ["", "</details>", ""]

    unchecked = [finding for finding in report.findings if finding.code == "actor_unchecked" and finding.level == "info"]
    if unchecked:
        lines += [f"<details><summary>{len(unchecked)} actor check{'s' * (len(unchecked) != 1)} "
                  "could not be completed (informational)</summary>", ""]
        lines += [f"- {_cell(finding.message)}" for finding in unchecked]
        lines += ["", "</details>", ""]

    if report.covering:
        shown = report.covering if show_all else report.covering[:MAX_COVERING_DECISIONS]
        lines += ["### Read these before approving", "",
                  "Accepted decisions that already cover the same scope or topic as a decision accepted here. A word-level check cannot "
                  "tell whether they agree, so a person has to read them.", ""]
        for entry in shown:
            lines.append(f"- {_cell(_name(report, entry.decision.id))} is covered by:")
            lines += [f"  - {_cell(_name(report, other.id))} ({_cell(why)})" for other, why in entry.covered_by]
            if entry.total > len(entry.covered_by):
                lines.append(f"  - and {entry.total - len(entry.covered_by)}{'' if entry.complete else '+'} more "
                             f"(`decigraph why <path>` lists them all)")
        if len(report.covering) > len(shown):
            lines += ["", f"… {len(report.covering) - len(shown)} more accepted decisions have covering decisions "
                          f"({len(report.covering)} in total). Use `decigraph review --show-all` or `--format json` for all of them."]
        lines.append("")

    overlaps = [finding for finding in report.findings
                if finding.code == "accepted_scope_overlap" and len(finding.decision_ids) >= 2]
    if overlaps:
        lines += ["### Accepted decisions that cover the same code", "", "| Changed here | Already covering it |", "|---|---|"]
        for finding in overlaps if show_all else overlaps[:MAX_OVERLAP_ROWS]:
            ordered = sorted(finding.decision_ids, key=lambda identifier: identifier not in report.touched)
            left, right = (tuple(ordered) + ("", ""))[:2]
            lines.append(f"| {_cell(_name(report, left))} | {_cell(_name(report, right))} |")
        if not show_all and len(overlaps) > MAX_OVERLAP_ROWS:
            lines += ["", f"… {len(overlaps) - MAX_OVERLAP_ROWS} more pairs of decisions share code "
                          f"({len(overlaps)} in total). Use `decigraph review --show-all` or `--format json` for all of them."]
        lines += ["", "Sharing code is normal. Check that these decisions still agree.", ""]

    if report.governed:
        lines += ["### Decisions governing the changed files", "", "| File | Decisions |", "|---|---|"]
        for name, decisions in report.governed[:max_files if not show_all else len(report.governed)]:
            lines.append(f"| {_TICK}{name}{_TICK} | " + "<br>".join(_cell(_name(report, d.id)) for d in decisions) + " |")
        if len(report.governed) > max_files and not show_all:
            lines.append(f"| … | {len(report.governed) - max_files} more files |")
        lines += ["", "Check that the change still follows these decisions.", ""]

    waiting = [finding for finding in report.findings if finding.code == "awaiting_decision"]
    if waiting:
        lines += ["### Waiting for a person", ""] + [f"- {finding.message}" for finding in waiting] + [""]

    if len(lines) == body_start and not existing:
        lines += ["No decision changes, and no accepted decision covers the files changed here.", ""]
    return "\n".join(lines).rstrip() + "\n"


def _escape(value: str, *, in_property: bool = False) -> str:
    value = value.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    if in_property:
        value = value.replace(":", "%3A").replace(",", "%2C")
    return value


def to_annotations(report: ReviewReport, *, directory: str = ".decisions") -> str:
    """GitHub Actions workflow commands, one per new problem."""
    lines = []
    for finding in report.findings:
        if not finding.new or finding.level == "info":
            continue
        command = "warning" if finding.level == "warning" else "error"
        path = finding.path or (f"{directory}/decisions/{finding.decision_ids[0]}.md" if finding.decision_ids else None)
        properties = [f"title={_escape('Decision ' + finding.level + ': ' + finding.code, in_property=True)}"]
        if path:
            properties.insert(0, f"file={_escape(path, in_property=True)}")
        lines.append(f"::{command} {','.join(properties)}::{_escape(finding.message)}")
    return "\n".join(lines) + ("\n" if lines else "")


def to_json(report: ReviewReport, *, fail_on: str = "conflicts") -> dict:
    return {
        "base": report.base,
        "head": report.head,
        "shallow_history": report.shallow,
        "impact": report.impact.to_json() if report.impact else None,
        **({"formal": report.formal} if report.formal is not None else {}),
        "failed": report.failed(fail_on),
        "counts": {level: report.count(level) for level in ("error", "conflict", "warning", "info")},
        "findings": [{"code": f.code, "level": f.level, "message": f.message, "decision_ids": list(f.decision_ids),
                      "path": f.path, "new": f.new, **({"count": f.count} if f.count > 1 else {})}
                     for f in report.findings],
        "changes": [{"id": c.decision.id, "title": c.decision.title, "change": c.change,
                     "before_status": c.before_status, "after_status": c.after_status, "by": c.by}
                    for c in report.changes],
        "corrections": [{"id": c.decision_id, "title": c.title, "by": c.by, "reasons": list(c.reasons),
                         "fields": [{"field": n, "old": o, "new": w} for n, o, w in c.fields],
                         "signals": list(c.signals)} for c in report.corrections],
        "edges_added": [{"source_id": e.source_id, "relation": e.relation.value, "target_id": e.target_id}
                        for e in report.edges_added],
        "edges_removed": [{"source_id": e.source_id, "relation": e.relation.value, "target_id": e.target_id}
                          for e in report.edges_removed],
        "governed": [{"path": name, "decisions": [{"id": d.id, "title": d.title} for d in decisions]}
                     for name, decisions in report.governed],
        "covering": [{"id": entry.decision.id, "title": entry.decision.title, "total": entry.total, "complete": entry.complete,
                      "covered_by": candidates.cover_json(entry)} for entry in report.covering],
    }
