# Rollout checklist: from "records decisions" to "enforces them"

One page. Without these, DeciGraph **detects** tampering in a pull request but does not **block** it, and who a person or agent is stays **advisory**: a rogue agent running as the user's Git identity looks exactly like the user. `decigraph doctor --strict` exits 1 and lists each machine-checkable item below that is missing (`approvers`, `verify_approvals`, `require_signed_commits`, CODEOWNERS for `.decisions/` and for `.github/`, the merge driver); plain `decigraph doctor` still always exits 0.

## 1. Make the check a gate (GitHub settings, not DeciGraph settings)
- [ ] Add the sample workflow (README, "Making it a real gate"; pin the Action to a release or commit SHA) and make its job a **required check** in branch protection, with `fail-on: tamper`.
- [ ] Branch protection on the default branch: require pull requests, **require review from Code Owners**, include administrators, no force-push.
- [ ] `.github/CODEOWNERS` covers **`.decisions/`** and **`.github/`** (`/.decisions/ @your-org/decision-owners`, `/.github/ @your-org/decision-owners`). Without `.github/` a pull request can delete the check (README row `workflow-edit`). A team entry needs a token that can read teams, or its members listed under `codeowner_teams` (pm-guide, "CODEOWNERS with a team"); `decigraph doctor` warns when neither is in place.

## 2. Make identity real
- [ ] List explicit `approvers` (e-mail addresses). Left unset, any e-mail address counts as a person, so an address nobody has seen can approve, and an agent can mint one. Tightening `approvers` or `allow_self_approval` later never invalidates decisions accepted before the change (they keep standing); only decisions accepted after it need the new rules.
- [ ] `verify_approvals: true` and `identities` (git e-mail to GitHub login) for every approver: an approval counts only if that account also approved the pull request.
- [ ] `require_signed_commits: true` and `signing_keys` (one key fingerprint per person), so a commit can carry only its signer's events. Import the keys on the CI runner from the base branch: [ci-signing.md](ci-signing.md).
- [ ] `author_aliases` for GitHub noreply or second addresses (`12345+ben@users.noreply.github.com: ben@example.com`), or `actor_commit_mismatch` fires on honest commits. An agent that commits as `noreply@anthropic.com` needs the same mapping (or a `trusted_committers` bot with signing); a person's GitHub approval does not excuse events in a commit by an unlisted author.
- [ ] Turning these on is tightening: `review` reports it as the info finding `policy_strengthened` (one line in the pull request comment), and the check passes. Loosening any of them later (fewer approvals, `approvers` emptied, a check turned off) is the error `policy_weakened`, which no approval excuses: do it in its own reviewed pull request. Adding people (the onboarding path) is `policy_changed` until a CODEOWNER of `.decisions/config.yaml` approves that pull request on GitHub (`policy_change_approved`); make it a small policy-only pull request.

## 3. Make merging safe
- [ ] Merge strategy: **rebase** or **merge commit** (or a merge queue with `merge_group:` in the workflow: its run reports `verification_skipped_merge_group` as info, because approvals were verified by each pull request's own `pull_request` run, which must stay the required check; [ci-signing.md](ci-signing.md)). **No squash** for branches that carry decision events: a squash puts several people's events under one author. If you must squash, list one trusted bot under `trusted_committers` (it also needs a good signature when signing is on).
- [ ] Install the merge driver in every clone: `decigraph doctor --fix` (also run by `decigraph init`; a fresh clone needs it before `doctor --strict` can pass). After a merge run `decigraph repair`.
- [ ] Approvers: each `path_approvers` rule lists **at least one more person than `required_approvals`** (a third approver for a two-approval rule), so what a member proposes can still gather approvals. `decigraph doctor` warns `quorum_unreachable` for a rule with fewer people than `required_approvals`, and also for a rule with exactly that many people when `allow_self_approval` is false (what one of them proposes can never gather enough approvals).
- [ ] A **triage rota**: with `required_triage: true` an unresolved candidate conflict blocks the merge; name who triages (a person who proposed neither decision runs `decigraph link A related_to B -m "independent: why"`, or links `conflicts_with` / supersedes).

## 4. Agents
- [ ] Agents must NOT share a user's Git identity. Give every agent a bot identity of its own (its own Git user, its own GitHub account or app, its own key listed under `signing_keys`), and set `allow_agent_accept: false` (the `init` default) so a person decides. An agent that runs as the user can sign and approve as the user, and nothing in the repository can tell.
- [ ] Do not list a bot in `approvers` or `identities` unless a person must really delegate to it.

## 5. Verify it
- [ ] `decigraph doctor --strict` exits 0 in CI and in every clone that has run `decigraph doctor --fix` (the merge driver is a per-clone setting that a fresh clone does not have, so a fresh clone fails only that one item, which says so and names the command; plain `decigraph doctor` exits 0 everywhere); `decigraph review --base main --head HEAD` passes on a real pull request.
- [ ] Try one forged hand edit in a throwaway pull request and see the check fail.
- [ ] `verify` and `doctor --strict` cannot see rollback or truncation of the newest journal event, and nothing sees an administrator merge. Schedule `decigraph review --base <root commit> --head main --local` on an audit branch (it replays signatures, authorship and policy changes) and pin `decigraph anchor` somewhere an attacker with write access cannot edit.

## What remains undetected (by design)
- A repository **admin** who disables protection or the workflow; edits that never reach a pull request.
- A contributor acting as someone else's Git identity when signing and `verify_approvals` are off, or who holds that person's signing key or GitHub session.
- **Scope laundering**: a decision's scope is self-declared, so a payments decision scoped to `docs/` escapes the payments `path_approvers` rule. The control is a person reading the changes table, plus `component_paths` and tags.
- A wrong but well-formed decision that a reviewer waves through, and a meaning flip the `correct` heuristic reads as a typo.

Details: [security-model.md](security-model.md), the README tables "What is and is not detected" and "Making it a real gate", [pm-guide.md](pm-guide.md).
