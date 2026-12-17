"""Do accepted decisions have the approvals the policy requires, and does their own journal say so?

Pure functions, no Git, no disk. ``decigraph validate`` runs this over the working tree, so a decision
that was flipped to ``accepted`` by hand (with or without invented approvals) no longer reads as valid.

For every ACCEPTED decision:

* ``accepted_missing_metadata`` (error): ``decided_by``, ``decided_at`` or ``approval`` is absent.
* ``accepted_without_quorum`` (error) when
    - the journal never records the decision becoming accepted, or its last status change is not
      "accepted" (the status was edited by hand);
    - a human-approved decision has fewer than ``required_approvals`` distinct humans who are BOTH listed
      in the decision's ``approvals`` AND named by a journalled approve/accept/supersede event;
    - an agent-accepted decision has no journalled agent accept, or the policy does not allow it
      (``allow_agent_accept`` false or ``required_approvals`` above 1) and no human has confirmed it, or
      it claims a confirmation that no journalled human ``confirm`` event backs.
  An agent accept that is allowed and unconfirmed is counted as ``unconfirmed``, not an error.
* ``decision_born_accepted`` (error): the decision's FIRST journal event already leaves it accepted. ``propose``
  always writes ``proposed``, so such an event was written or edited by hand (a forged accepted decision).

Approvals only count when the approver is allowed to approve under the policy (``approvers``) and, unless
``allow_self_approval`` is true, is not the person the decision was proposed by or for.

Grandfathering (H32): raising ``required_approvals`` does not invalidate decisions accepted under the older, lower
number. ``required_history`` reads the committed ``config.yaml`` history; a decision whose accepting event is dated
before a raise needs only what was required then (counted as ``grandfathered``). Decisions accepted by the change
under review are never grandfathered. Without Git history the current number applies.

Legacy decisions (no journal event at all, or only schema 1.0 events) carry no evidence either way.
They are exempt and counted as ``unverified``, exactly as ``decigraph verify`` does.

Human quorum requires a vote bound to the exact approved text and signoff timestamp. Old events without
an explicit vote binding require the historical record bytes named by their after_hash. Missing evidence
never counts as a vote. Journal integrity and actor attribution are checked separately.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from decigraph import gitio
from decigraph.approval_evidence import SnapshotLookup, bound_approvals
from decigraph.schema import Decision
from decigraph.service.journal import JournalEvent
from decigraph.service.policy import DecisionPolicy
from decigraph.verify import Issue

_APPROVING = ("approve", "accept", "supersede", "correct")


@dataclass
class QuorumResult:
    issues: list[Issue] = field(default_factory=list)
    checked: int = 0
    unverified: int = 0       # accepted decisions with only legacy evidence
    unconfirmed: int = 0      # agent-accepted, allowed, no human confirmation yet
    grandfathered: int = 0    # accepted under a lower required_approvals than the policy now has

    @property
    def errors(self) -> list[Issue]:
        return [issue for issue in self.issues if issue.level == "error"]

    def summary(self) -> str:
        return (f"quorum: {self.checked} accepted decisions checked, {self.unverified} unverified (legacy), "
                f"{self.unconfirmed} agent-accepted and unconfirmed, {self.grandfathered} grandfathered, "
                f"{len(self.errors)} errors")


def _may_count(label: str, actors: dict, decision: Decision, policy: DecisionPolicy) -> bool:
    """An approval counts when the person may approve (``approvers``) and is not the proposer (unless allowed)."""
    actor = actors.get(label)
    if actor is None:
        return False
    if not policy.is_approver(actor):
        return False
    if not policy.allow_self_approval:
        proposer = (decision.proposed_by or "").lower()
        principal = (decision.proposed_for or "").lower()
        if not principal and proposer.startswith("human:"):
            principal = proposer[len("human:"):]
        if proposer == actor.label() or (principal and principal == actor.principal()):
            return False
    return True


def _status_after(event: JournalEvent, decision_id: str) -> tuple[bool, str | None]:
    for change in event.changes:
        if change.kind == "decision" and change.record_id == decision_id:
            return True, change.after_status
    return False, None


def _known_at(versions: list, moment: datetime) -> list:
    """The committed config versions in force at ``moment`` (oldest first). Commit dates have one-second resolution,
    so a version committed in the SAME second as the event cannot be ordered against it: the event is judged by the
    version committed strictly before that second (an accept recorded in the second of the commit that tightens the
    rules is grandfathered). Without an earlier version the same-second one applies."""
    earlier = [found for when, found in versions if when < moment.replace(microsecond=0)]
    return earlier or [found for when, found in versions if when <= moment]


def accept_anchor(history: list[JournalEvent], decision_id: str) -> datetime | None:
    """When the decision's CURRENT accepted run began: the event that brought it to accepted from another status
    Later events that merely leave it accepted (implement, relink, comment, link, a further approve, and a wording-only
    ``correct``, which leaves the decision accepted) do not move the anchor; leaving accepted (a meaning-changing
    ``correct`` sends it back to proposed) and being accepted again starts a new run. None when the journal never
    accepts it."""
    anchor: datetime | None = None
    previous: str | None = None
    for event in history:
        present, after = _status_after(event, decision_id)
        if not present or after is None:
            continue
        if after == "accepted" and previous != "accepted":
            anchor = event.timestamp
        elif after != "accepted":
            anchor = None
        previous = after
    return anchor


def required_history(root: str | Path, directory: str = ".decisions", ref: str = "HEAD") -> Callable[[datetime], int]:
    """A function: moment -> the ``required_approvals`` the committed config.yaml had then (default 1).

    Reads the commits of ``<directory>/config.yaml`` reachable from ``ref``. Anything unreadable (no Git, no
    history, an unparsable version) yields a function that answers None-like strictness: it is skipped, so the
    caller falls back to the current policy.
    """
    versions: list[tuple[datetime, int]] = []
    try:
        top = gitio.run(root, "rev-parse", "--show-prefix").strip()
        path = f"{top}{directory.strip('/')}/config.yaml"
        listing = gitio.run(root, "log", "--format=%H %aI", ref, "--", f":(top,literal){path}")
        for line in listing.splitlines():
            commit, _, stamp = line.partition(" ")
            try:
                when = datetime.fromisoformat(stamp)
                text = gitio.run(root, "show", f"{commit}:{path}")
                found = DecisionPolicy.parse(text).required_approvals
            except Exception:
                continue
            versions.append((when if when.tzinfo else when.replace(tzinfo=timezone.utc), found))
    except gitio.GitError:
        versions = []
    # `git log` lists newest first and commit dates have one-second precision: put equal dates oldest first so the
    # newest version in a second wins (the stricter number is never skipped when two commits share a second).
    versions.reverse()
    versions.sort(key=lambda item: item[0])

    def required_at(moment: datetime) -> int:
        moment = moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)
        known = _known_at(versions, moment)
        return known[-1] if known else (1 if versions else 0)
    return required_at


def policy_history(root: str | Path, directory: str = ".decisions", ref: str = "HEAD", *,
                   defaults_before_first: bool = False) -> Callable[[datetime], DecisionPolicy | None]:
    """A function: moment -> the committed ``config.yaml`` policy in force then, or None when no committed version is
    that old (or there is no usable history). Used to judge an old approval by the rules of its day (H53).

    ``defaults_before_first`` (H60): when committed versions exist but none is old enough, answer the built-in
    defaults (no committed rules were in force then) instead of None. Still None without any usable history."""
    versions: list[tuple[datetime, DecisionPolicy]] = []
    try:
        top = gitio.run(root, "rev-parse", "--show-prefix").strip()
        path = f"{top}{directory.strip('/')}/config.yaml"
        for line in gitio.run(root, "log", "--format=%H %aI", ref, "--", f":(top,literal){path}").splitlines():
            commit, _, stamp = line.partition(" ")
            try:
                when = datetime.fromisoformat(stamp)
                found = DecisionPolicy.parse(gitio.run(root, "show", f"{commit}:{path}"))
            except Exception:
                continue
            versions.append((when if when.tzinfo else when.replace(tzinfo=timezone.utc), found))
    except gitio.GitError:
        versions = []
    versions.reverse()
    versions.sort(key=lambda item: item[0])

    def policy_at(moment: datetime) -> DecisionPolicy | None:
        moment = moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)
        known = _known_at(versions, moment)
        if known:
            return known[-1]
        return DecisionPolicy() if (versions and defaults_before_first) else None
    policy_at.versions = versions        # (commit date, policy), oldest first: lets a caller skip work when nothing changed
    return policy_at


def check_accepted(decisions: dict[str, Decision], events: list[JournalEvent],
                   policy: DecisionPolicy, *, required_at: Callable[[datetime], int] | None = None,
                   strict: frozenset[str] | set[str] = frozenset(),
                   only: set[str] | None = None,
                   policy_at: Callable[[datetime], DecisionPolicy | None] | None = None,
                   approval_lookup: SnapshotLookup | None = None,
                   event_hashes: dict[str, str] | None = None) -> QuorumResult:
    """``only`` limits the check to those decision ids (review: the decisions this change touches).
    ``strict`` ids are never grandfathered (decisions this change accepts).
    ``policy_at`` (H60) gives the committed policy in force at a moment: an approval that counted under the rules in
    force when the decision was accepted keeps counting after allow_self_approval / approvers are tightened."""
    result = QuorumResult()
    by_decision: dict[str, list[JournalEvent]] = {}
    if event_hashes is not None:
        from decigraph.verify import HashedEvent, ordered
        history_order = [item.event for item in ordered(
            [HashedEvent(event, event_hashes[event.event_id]) for event in events])]
    else:
        # Callers without exact journal bytes cannot reconstruct hash ancestry.
        history_order = sorted(events, key=lambda e: (e.timestamp, e.event_id))
    for event in history_order:
        for decision_id in {c.record_id for c in event.changes if c.kind == "decision"} | set(event.decision_ids):
            by_decision.setdefault(decision_id, []).append(event)

    for decision_id, decision in sorted(decisions.items()):
        if decision.status != "accepted" or (only is not None and decision_id not in only):
            continue
        history = by_decision.get(decision_id, [])
        if event_hashes is not None and any(event.join_parents is not None for event in history):
            from decigraph import verify
            from decigraph.graph.causal_journal import CausalHistoryError
            from decigraph.graph.journal import kept_event_ids
            from decigraph.merge_evidence import MergeEvidence

            group = [verify.HashedEvent(event, event_hashes[event.event_id]) for event in history
                     if decision_id in event.stream_bindings()]
            by_hash = {item.file_hash: item for item in group}
            try:
                graph = verify.causal_group(group, decision_id)
                head = graph.unique_head(decision_id)
                if head is None or verify.check_relinks(group):
                    raise CausalHistoryError("unverified resolution")
                evidence = (MergeEvidence(approval_lookup, policy.required_approvals,
                            historical_policy=(lambda: policy_at) if policy_at is not None else None)
                            if approval_lookup is not None else None)
                merges = [item for item in group if item.event.action == verify.MERGE]
                if merges and evidence is None:
                    raise CausalHistoryError("merge approval evidence unavailable")
                resolved = verify.resolved_merge_parents(group, decision_id, evidence=evidence)
                if any(item.event.event_id not in resolved for item in merges):
                    raise CausalHistoryError("unverified merge approval provenance")
                retained = kept_event_ids(group, [by_hash[head]], by_hash, resolved, stream=decision_id)
                primary_ids = {item.event.event_id for item in group}
                # A relink joins causality but deliberately discards the other
                # content branch. Its votes cannot become the selected branch's
                # votes merely because their timestamps sort before the relink.
                history = [event for event in history
                           if event.event_id not in primary_ids or event.event_id in retained]
            except CausalHistoryError as error:
                result.checked += 1
                result.issues.append(Issue("approval_provenance_missing", "error",
                    f"'{decision.title}': cannot determine retained approval history: {error}", (decision_id,)))
                result.issues.append(Issue("accepted_without_quorum", "error",
                    f"'{decision.title}': the accepted record has no provable retained quorum", (decision_id,)))
                continue
        if all(event.schema_version == "1.0" for event in history):
            result.unverified += 1
            continue
        result.checked += 1
        for first in history:
            if first.schema_version == "1.0" or first.prev_hash or not first.decision_ids \
                    or first.decision_ids[0] != decision_id:
                continue        # only a decision's chain-starting event can claim to create it
            created = next((c for c in first.changes if c.kind == "decision" and c.record_id == decision_id), None)
            replaces = first.action == "supersede" and any(
                c.kind == "decision" and c.record_id != decision_id and c.after_status == "superseded"
                for c in first.changes)         # the one honest way to be created accepted: replacing another
            if (created is not None and created.before_status is None and created.after_status == "accepted"
                    and not replaces):
                result.issues.append(Issue(
                    "decision_born_accepted", "error",
                    f"'{decision.title}': the journal event that creates it ({first.event_id}, {first.action} by "
                    f"{first.actor.display()}) already leaves it accepted. Proposing always records "
                    "'proposed'; the file and the event were written or edited by hand, so the approvals in "
                    "the file are not evidence.", (decision_id,)))
                break

        def fail(code: str, message: str) -> None:
            result.issues.append(Issue(code, "error", f"'{decision.title}' {message}", (decision_id,)))

        missing = [name for name, value in (("decided_by", decision.decided_by), ("decided_at", decision.decided_at),
                                            ("approval", decision.approval)) if not value]
        if missing:
            fail("accepted_missing_metadata", f"is accepted but has no {', '.join(missing)}.")
            continue

        statuses = [after for event in history for present, after in [_status_after(event, decision_id)]
                    if present and after is not None]
        if "accepted" not in statuses or statuses[-1] != "accepted":
            fail("accepted_without_quorum",
                 "is accepted in its file, but the journal never records it being accepted"
                 + ("" if "accepted" not in statuses else f" (its last journalled status is {statuses[-1]})")
                 + ". It was promoted by hand.")
            continue

        journalled_humans: set[str] = set()
        actors = {}
        agent_accepts = 0
        confirmers: set[str] = set()
        for event in history:
            present, after = _status_after(event, decision_id)
            if event.schema_version == "1.0":
                continue
            human = event.actor.kind == "human"
            if event.action in _APPROVING and present and after in ("proposed", "accepted"):
                if human:
                    journalled_humans.add(event.actor.label())
                    actors[event.actor.label()] = event.actor
                elif event.action in ("accept", "supersede") and after == "accepted":
                    agent_accepts += 1
            elif event.action == "confirm" and human and present:
                confirmers.add(event.actor.label())

        approval = decision.approval
        if approval.mode == "human":
            recorded = {signoff.by.lower() for signoff in decision.approvals}
            bound = bound_approvals(decision, history, approval_lookup)
            if recorded - bound:
                fail("approval_provenance_missing", "has approvals without verified content provenance: "
                     + ", ".join(sorted(recorded - bound)) + ". Collect fresh approval for this exact text.")
            counted = {label for label in bound & journalled_humans if _may_count(label, actors, decision, policy)}
            required = policy.required_approvals
            grandfathered = False
            accepted_then = accept_anchor(history, decision_id) if policy_at is not None and decision_id not in strict \
                else None
            if required_at is not None and decision_id not in strict:
                accepted_at = accept_anchor(history, decision_id)
                then = min(required, required_at(accepted_at)) if accepted_at is not None else required
                if 0 < then < required:
                    required = then
                    grandfathered = True
            if len(counted) < required and accepted_then is not None:
                then_policy = policy_at(accepted_then)
                if then_policy is not None:
                    earlier = {label for label in bound & journalled_humans
                               if _may_count(label, actors, decision, then_policy)}
                    if len(counted | earlier) >= required:
                        counted |= earlier
                        grandfathered = True
            if grandfathered:
                result.grandfathered += 1
            if len(counted) < required:
                fail("accepted_without_quorum",
                     f"is accepted with {len(counted)} verified human approval{'s' * (len(counted) != 1)} "
                     f"({len(recorded)} recorded in the file, {len(journalled_humans)} in the journal"
                     + (f", {len(bound & journalled_humans) - len(counted)} not allowed to approve here"
                        if len(bound & journalled_humans) != len(counted) else "")
                     + f"); the project requires {required}.")
        else:
            confirmed = approval.confirmed_by.lower() if approval.confirmed_by else None
            if agent_accepts == 0:
                fail("accepted_without_quorum", "claims an agent accepted it, but the journal has no agent accept.")
            elif confirmed is not None:
                if confirmed not in confirmers:
                    fail("accepted_without_quorum",
                         f"claims confirmation by {confirmed}, but the journal has no confirm event by that person.")
            elif not policy.allow_agent_accept or policy.required_approvals > 1:
                fail("accepted_without_quorum",
                     "was accepted by an agent and no person has confirmed it, but this project does not let "
                     "agents accept decisions on their own.")
            else:
                result.unconfirmed += 1
    return result
