"""Can the policy's approval quorum ever be reached? (finding code ``quorum_unreachable``)

Pure functions over a ``DecisionPolicy`` (and optionally decisions). A rule set can be legal yet impossible to
satisfy, for example the only listed approver with ``allow_self_approval: false``, or a path rule with fewer
people than ``required_approvals``. Nothing fails until somebody tries to approve; these checks say so early.

A person must be listed in ``approvers`` (when it is not empty) AND in every ``path_approvers`` rule the
decision's scope touches. Without self-approval, a member who proposed a decision cannot count toward it, so a
pool of exactly ``required_approvals`` people is too small for decisions that one of them proposes.
"""
from __future__ import annotations

from decigraph.schema import Decision
from decigraph.service.policy import DecisionPolicy

FIX = ("Add another approver in a small onboarding pull request that changes only {where} and is approved by a "
       "CODEOWNER (see docs/pm-guide.md, 'When approvals are stuck').")


def _pool(policy: DecisionPolicy, listed: list[str]) -> set[str]:
    members = {entry.strip().lower() for entry in listed}
    if policy.approvers:
        members &= {entry.strip().lower() for entry in policy.approvers}
    return members


def _shortfall(policy: DecisionPolicy, members: set[str], *, exact_is_ok: bool = False) -> str | None:
    """Why "members" cannot reach the quorum, or None when they can.

    ``exact_is_ok``: a pool of exactly ``required_approvals`` people is enough for a decision proposed by someone
    outside it (H54); it only fails for decisions a member proposed, which ``decision_problems`` reports.
    """
    need = policy.required_approvals
    if len(members) < need:
        return (f"{len(members)} eligible approver{'s' * (len(members) != 1)} but {need} approval"
                f"{'s' * (need != 1)} required")
    if not policy.allow_self_approval and len(members) == need and not exact_is_ok:
        return (f"exactly {need} eligible approver{'s' * (need != 1)} and allow_self_approval is false, so a "
                "decision proposed by one of them can never gather enough approvals")
    return None


def policy_problems(policy: DecisionPolicy) -> list[str]:
    """Plain-text problems with the policy alone (no decisions needed); each starts with its code."""
    found: list[str] = []
    if policy.approvers:
        why = _shortfall(policy, _pool(policy, policy.approvers))
        if why:
            found.append(f"quorum_unreachable: approvers lists {why}. " + FIX.format(where="approvers"))
    for rule in policy.path_approvers:
        why = _shortfall(policy, _pool(policy, rule.approvers))
        if why:
            found.append(f"quorum_unreachable: the path_approvers rule for {rule.path} has {why}. "
                         + FIX.format(where=f"the approvers of {rule.path}"))
    if policy.lead_approvers:
        why = _shortfall(policy, _pool(policy, policy.lead_approvers))
        if why:
            found.append(f"quorum_unreachable: lead_approvers has {why}. " + FIX.format(where="lead_approvers"))
    return found


def _proposer(decision: Decision) -> str:
    """The person the proposal is attributed to (the person an agent acts for), lower case."""
    principal = (decision.proposed_for or "").strip().lower()
    if principal:
        return principal.partition(":")[2] if principal.startswith(("human:", "agent:")) else principal
    label = (decision.proposed_by or "").strip().lower()
    return label[len("human:"):] if label.startswith("human:") else label


def proposer_of(decision: Decision) -> str:
    return _proposer(decision)


def decision_problems(policy: DecisionPolicy, decisions: list[Decision]) -> list[tuple[Decision, str]]:
    """Decisions that are actually stuck.

    * proposed or accepted decisions whose scope touches several rules that share too few approvers;
    * proposed decisions that a member of an exactly-big-enough pool proposed (``allow_self_approval: false``): the
      other members are too few for the quorum. Decisions proposed by anyone else are fine, so a two-person path rule
      with ``required_approvals: 2`` is only a problem for what its own two people propose.
    """
    found: list[tuple[Decision, str]] = []
    if not policy.path_approvers:
        return found
    for decision in decisions:
        if decision.status not in ("proposed", "accepted"):
            continue
        lists = policy.required_lists(decision.scope)
        if not lists:
            continue
        common = _pool(policy, lists[0][1])
        for _, entries in lists[1:]:
            common &= {entry.strip().lower() for entry in entries}
        rules = ", ".join(label for label, _ in lists)
        if len(lists) >= 2:
            why = _shortfall(policy, common, exact_is_ok=True)
            if why:
                found.append((decision, (
                    f"'{decision.title}' touches the rules for {rules}, which share {why}, so nobody can decide on it. "
                    "Narrow its scope to one area, or " + FIX.format(where="the rules involved").replace("Add", "add", 1))))
                continue
        if (decision.status == "proposed" and not policy.allow_self_approval
                and len(common) == policy.required_approvals and _proposer(decision) in common):
            members = ", ".join(sorted(common))
            found.append((decision, (
                f"'{decision.title}' was proposed by {_proposer(decision)}, one of the only {len(common)} people who may "
                f"decide on {rules} ({members}), and allow_self_approval is false, so it can never gather "
                f"{policy.required_approvals} approvals. Who can still propose such a decision: anyone other than "
                f"{members} (another team member, or an agent acting for someone else), then {members} approve it. Or "
                + FIX.format(where="the rules involved").replace("Add", "add", 1))))
    return found


def eligible(policy: DecisionPolicy, decision: Decision) -> int:
    """How many people may still approve this decision under "policy": listed in approvers and in every rule that
    covers its scope, minus the proposer when self-approval is off. (No path rule and no approvers: unlimited.)"""
    lists = policy.required_lists(decision.scope)
    pool: set[str] | None = None
    if policy.approvers:
        pool = {entry.strip().lower() for entry in policy.approvers}
    for _, entries in lists:
        names = {entry.strip().lower() for entry in entries}
        pool = names if pool is None else pool & names
    if pool is None:
        return 10 ** 6
    if not policy.allow_self_approval:
        pool.discard(_proposer(decision))
    return len(pool)
