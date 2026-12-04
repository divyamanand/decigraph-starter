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

Legacy decisions (no journal event at all, or only schema 1.0 events) carry no evidence either way.
They are exempt and counted as ``unverified``, exactly as ``decigraph verify`` does.

Limit: an approve event can only be tied to the decision's current file through the newest event's
``after_hash`` (see verify.py, which validate also runs); older events are trusted as far as the
per-decision hash chain holds.
"""
from __future__ import annotations

from dataclasses import dataclass, field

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

    @property
    def errors(self) -> list[Issue]:
        return [issue for issue in self.issues if issue.level == "error"]

    def summary(self) -> str:
        return (f"quorum: {self.checked} accepted decisions checked, {self.unverified} unverified (legacy), "
                f"{self.unconfirmed} agent-accepted and unconfirmed, {len(self.errors)} errors")


def _status_after(event: JournalEvent, decision_id: str) -> tuple[bool, str | None]:
    for change in event.changes:
        if change.kind == "decision" and change.record_id == decision_id:
            return True, change.after_status
    return False, None


def check_accepted(decisions: dict[str, Decision], events: list[JournalEvent],
                   policy: DecisionPolicy) -> QuorumResult:
    result = QuorumResult()
    by_decision: dict[str, list[JournalEvent]] = {}
    for event in sorted(events, key=lambda e: (e.timestamp, e.event_id)):
        for decision_id in {c.record_id for c in event.changes if c.kind == "decision"} | set(event.decision_ids):
            by_decision.setdefault(decision_id, []).append(event)

    for decision_id, decision in sorted(decisions.items()):
        if decision.status != "accepted":
            continue
        history = by_decision.get(decision_id, [])
        if all(event.schema_version == "1.0" for event in history):
            result.unverified += 1
            continue
        result.checked += 1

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
                elif event.action in ("accept", "supersede") and after == "accepted":
                    agent_accepts += 1
            elif event.action == "confirm" and human and present:
                confirmers.add(event.actor.label())

        approval = decision.approval
        if approval.mode == "human":
            recorded = {signoff.by.lower() for signoff in decision.approvals}
            counted = recorded & journalled_humans
            if len(counted) < policy.required_approvals:
                fail("accepted_without_quorum",
                     f"is accepted with {len(counted)} verified human approval{'s' * (len(counted) != 1)} "
                     f"({len(recorded)} recorded in the file, {len(journalled_humans)} in the journal); "
                     f"the project requires {policy.required_approvals}.")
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
