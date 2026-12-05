"""Compare the approvals recorded in the journal with what the platform confirms.

Used by ``decigraph review`` only when the base branch's policy sets
``verify_approvals: true`` and a GitHub repository and pull request are given.
A person's approve/accept in the journal counts only when the person maps (policy
``identities``) to a GitHub login that currently approves the pull request, and,
when the base has a CODEOWNERS file that covers the decisions folder, is one of
its owners. Anything doubtful is an error: the check fails closed.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Mapping

from decigraph import codeowners as codeowners_module
from decigraph import gitio
from decigraph.codeowners import CodeOwners
from decigraph.platform_github import (DEFAULT_API_URL, ApproverReport, PlatformError, fetch_approvers,
                                       fetch_team_members)
from decigraph.review import Finding
from decigraph.service.journal import JournalEvent
from decigraph.schema import Scope
from decigraph.service.policy import DecisionPolicy

SIGN_OFF_ACTIONS = ("approve", "accept")


@dataclass(frozen=True)
class PlatformInfo:
    """Where to ask GitHub. The token is never shown in a repr or a message."""
    repo: str
    pr_number: int
    token: str = field(repr=False)
    head_sha: str
    api_url: str = DEFAULT_API_URL


@dataclass(frozen=True)
class ApprovalClaim:
    """One person's approve/accept recorded in the journal by the change under review."""
    decision_id: str
    title: str
    email: str                 # the git identity of the person who signed off
    proposed_by: str = ""      # "human:x@y" or "agent:z"
    proposed_for: str = ""     # the person the proposal was made for
    scope: Scope | None = None  # the decision's scope, to see whether path_approvers govern it


def codeowners_at(root: str | Path, ref: str) -> CodeOwners:
    """The CODEOWNERS file as it is at "ref" (absent when there is none)."""
    top = gitio.repository_root(root)
    if top is not None:
        for location in codeowners_module.LOCATIONS:
            try:
                text = gitio.run(top, "show", f"{ref}:{location}")
            except gitio.GitError:
                continue
            parsed = codeowners_module.parse(text.lstrip("﻿"))
            parsed.source = location
            return parsed
    return CodeOwners(status="absent")


def claims_from_events(events: Iterable[JournalEvent], decisions: dict) -> list[ApprovalClaim]:
    """The human approve/accept events among "events", one claim per person and decision."""
    seen: set[tuple[str, str]] = set()
    claims = []
    for event in events:
        relinked_to_accepted = event.action == "relink" and any(
            change.kind == "decision" and change.after_status == "accepted" for change in event.changes)
        if (event.action not in SIGN_OFF_ACTIONS and not relinked_to_accepted) or event.actor.kind != "human":
            continue
        for decision_id in event.decision_ids[:1]:
            if (decision_id, event.actor.id) in seen:
                continue
            seen.add((decision_id, event.actor.id))
            decision = decisions.get(decision_id)
            claims.append(ApprovalClaim(
                decision_id, decision.title if decision else decision_id, event.actor.id,
                (decision.proposed_by or "") if decision else "", (decision.proposed_for or "") if decision else "",
                decision.scope if decision else None))
    return claims


def _is_proposer(claim: ApprovalClaim) -> bool:
    proposer = claim.proposed_by.lower()
    principal = claim.proposed_for.lower()
    if not principal and proposer.startswith("human:"):
        principal = proposer[len("human:"):]
    return proposer == f"human:{claim.email}" or (bool(principal) and principal == claim.email)


def _owner_match(owners: list[str], login: str, email: str,
                 team_members: Mapping[str, Iterable[str]] | None = None) -> bool:
    wanted = {f"@{login}".lower(), email.lower()}
    teams = team_members or {}
    return any(owner.lower() in wanted or login.lower() in {m.lower() for m in teams.get(owner.lower(), ())}
               for owner in owners)


def team_owners(owners: Iterable[str]) -> list[tuple[str, str, str]]:
    """(owner as written, lowercased; org; team) for each ``@org/team`` entry."""
    found = []
    for owner in owners:
        if owner.startswith("@") and "/" in owner:
            org, _, team = owner[1:].partition("/")
            found.append((owner.lower(), org, team))
    return found


def _path_governed(claim: "ApprovalClaim", policy: DecisionPolicy) -> bool:
    """True when path_approvers cover the decision and the claimant is listed for every rule that does.

    Then the person's GitHub approval, tied to them through identities, replaces the whole-directory
    CODEOWNERS requirement: ownership is judged per path, not per folder of records.
    """
    if claim.scope is None:
        return False
    required = policy.required_lists(claim.scope)
    return bool(required) and all(claim.email.lower() in entries for _, entries in required)


def check_approvals(journal_approvals: Iterable[ApprovalClaim], policy: DecisionPolicy,
                    platform_report: ApproverReport, codeowners: CodeOwners | None, *,
                    prior_approvals: dict[str, int] | None = None,
                    newly_accepted: Iterable[str] = (), directory: str = ".decisions",
                    team_members: Mapping[str, Iterable[str]] | None = None) -> list[Finding]:
    """Errors for every journal approval the platform does not confirm, and for unmet quorums.

    team_members: ``@org/team`` (lowercased) -> member logins, for the teams that could be resolved.
    prior_approvals: decision id -> approvals the base already had (trusted, not re-checked).
    newly_accepted: ids of decisions this change moves to accepted by people.
    """
    claims = list(journal_approvals)
    findings: list[Finding] = []
    prior = prior_approvals or {}
    current = {login.lower() for login in platform_report.approvers}
    stale = {login.lower() for login in platform_report.stale}
    owners = codeowners.owners_for(directory + "/") if codeowners is not None and codeowners.status == "present" else []
    verified: dict[str, set[str]] = {}

    def error(code: str, claim: ApprovalClaim, message: str) -> None:
        findings.append(Finding(code, "error", f"'{claim.title}': {message}", (claim.decision_id,)))

    for claim in claims:
        login = policy.github_login(claim.email)
        if login is None:
            error("identity_unmapped", claim,
                  f"{claim.email} approved, but has no GitHub login under identities in the base config, "
                  "so the approval cannot be verified")
            continue
        if not policy.allow_self_approval and _is_proposer(claim):
            error("self_approval", claim,
                  f"{claim.email} approved their own proposal, which the base rules forbid "
                  "(a GitHub approval does not change that)")
            continue
        if login.lower() not in current:
            why = (f"GitHub shows an approval by {login} on an older commit (stale)"
                   if login.lower() in stale else f"GitHub does not show a current approval by {login}")
            error("approval_unverified", claim, f"{claim.email} approved, but {why}")
            continue
        if owners and not _path_governed(claim, policy) and not _owner_match(owners, login, claim.email, team_members):
            unresolved = [o for o, _, _ in team_owners(owners) if o not in (team_members or {})]
            hint = (f" (team owner(s) {', '.join(unresolved)} could not be resolved, so list people in CODEOWNERS or "
                    "give the Action a token that can read the organisation's teams)" if unresolved else "")
            error("approver_not_code_owner", claim,
                  f"{claim.email} ({login}) approved, but is not a CODEOWNER of {directory}/{hint}. "
                  f"GitHub shows a current approval by {login}; CODEOWNERS (base branch) lists "
                  f"{', '.join(owners)} for {directory}/. Fix: ask one of them to approve, or, in a separate "
                  f"reviewed pull request, add {login} to the CODEOWNERS entry for {directory}/")
            continue
        verified.setdefault(claim.decision_id, set()).add(login.lower())

    titles = {claim.decision_id: claim.title for claim in claims}
    for decision_id in sorted(set(newly_accepted)):
        have = prior.get(decision_id, 0) + len(verified.get(decision_id, ()))
        if have < policy.required_approvals:
            title = titles.get(decision_id, decision_id)
            findings.append(Finding(
                "quorum_not_verified", "error",
                f"'{title}' was accepted, but only {have} of {policy.required_approvals} required approvals "
                "are confirmed by GitHub", (decision_id,)))
    return findings


def verify_change(root: str | Path, base_commit: str, policy: DecisionPolicy, new_events: list[JournalEvent],
                  before, after, platform: PlatformInfo, directory: str = ".decisions") -> list[Finding]:
    """Everything review needs: fetch the approvers (failing closed) and run check_approvals."""
    if not platform.token:
        return [Finding("platform_unavailable", "error",
                        "Approvals could not be verified: no GitHub token was given (the GITHUB_TOKEN environment "
                        "variable is empty). In the Action, check the github-token input and the job's permissions. "
                        "The check fails closed.")]
    claims = claims_from_events(new_events, after.decisions)
    if not claims:
        return []
    try:
        report = fetch_approvers(platform.repo, platform.pr_number, platform.token, platform.head_sha,
                                 api_url=platform.api_url)
    except PlatformError as error:
        return [Finding("platform_unavailable", "error",
                        f"Approvals could not be verified against GitHub: {error}. "
                        "The check fails closed until GitHub answers.")]
    owners_file = codeowners_at(root, base_commit)
    members: dict[str, frozenset[str]] = {}
    unresolved: list[Finding] = []
    if owners_file.status == "present":
        for owner, org, team in team_owners(owners_file.owners_for(directory + "/")):
            try:
                members[owner] = fetch_team_members(org, team, platform.token, platform.api_url)
            except PlatformError as error:
                if owner in policy.codeowner_teams:        # H63: the base config lists the members explicitly
                    members[owner] = frozenset(policy.codeowner_teams[owner])
                    continue
                unresolved.append(Finding(
                    "team_unresolved", "error",
                    f"CODEOWNERS lists the team {owner} for {directory}/, but its members could not be read: {error}. "
                    "Approvals by team members cannot be verified (fails closed). Use a token that may read the "
                    "organisation's teams, list the team's members under codeowner_teams in the base config.yaml, "
                    "or list people in CODEOWNERS."))
    touched = {claim.decision_id for claim in claims}
    prior = {identifier: len(before.decisions[identifier].approvals)
             for identifier in touched if identifier in before.decisions}
    newly_accepted = [identifier for identifier in touched
                      if identifier in after.decisions and after.decisions[identifier].status == "accepted"
                      and (identifier not in before.decisions or before.decisions[identifier].status != "accepted")
                      and after.decisions[identifier].approval is not None
                      and after.decisions[identifier].approval.mode == "human"]
    findings = check_approvals(claims, policy, report, owners_file, prior_approvals=prior,
                               newly_accepted=newly_accepted, directory=directory, team_members=members)
    return unresolved + findings


def dedupe_self_approval(findings: list[Finding]) -> list[Finding]:
    """Report a self-approval once: drop the generic policy_violation when ``self_approval`` names the decision.

    The policy check (A10) and this module both notice a proposer approving their own proposal. The
    ``self_approval`` finding is the more specific one (it says a platform approval does not change it), so it
    stays. Other policy violations on the same decision (quorum, role) are kept.
    """
    flagged = {decision_id for finding in findings if finding.code == "self_approval"
               for decision_id in finding.decision_ids}
    return [finding for finding in findings
            if not (finding.code == "policy_violation" and "approved their own proposal" in finding.message
                    and flagged.intersection(finding.decision_ids))]
