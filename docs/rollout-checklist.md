# Rollout checklist: from "records decisions" to "enforces them"

One page. Without these, DeciGraph **detects** tampering in a pull request but does not **block** it, and who a person or agent is stays **advisory**: a rogue agent running as the user's Git identity looks exactly like the user. `decigraph doctor --strict` exits 1 and lists each machine-checkable item below that is missing (`approvers`, `verify_approvals`, `require_signed_commits`, CODEOWNERS for `.decisions/` and for `.github/`, the merge driver); plain `decigraph doctor` still always exits 0.

## 1. Make the check a gate (GitHub settings, not DeciGraph settings)
- [ ] Add the sample workflow (README, "Making it a real gate"; pin the Action to a release or commit SHA) and make its job a **required check** in branch protection, with `fail-on: tamper`.
- [ ] Branch protection on the default branch: require pull requests, **require review from Code Owners**, include administrators, no force-push.
- [ ] `.github/CODEOWNERS` covers **`.decisions/`** and **`.github/`** (`/.decisions/ @your-org/decision-owners`, `/.github/ @your-org/decision-owners`). Without `.github/` a pull request can delete the check (README row `workflow-edit`). A team entry needs a token that can read teams, or its members listed under `codeowner_teams` (pm-guide, "CODEOWNERS with a team"); `decigraph doctor` warns when neither is in place.

- [ ] Outside contributors open pull requests from **forks**. Read "Pull requests from forks" in the README before relying on the comment or on `verify_approvals`: on a fork the token is read-only, so no comment is posted (the check result and the step summary still are), and a team in CODEOWNERS cannot be read. Keep the sample on `pull_request`; do not switch to `pull_request_target`. Name who clears `triage_required` on a fork pull request: a maintainer pushes a link commit to the contributor's branch (the contributor leaves "Allow edits by maintainers" on), and the pull request is then merged with a merge commit or rebase, never squashed. Tell contributors the first steps (install, `decigraph doctor --fix`, `decigraph commit`, propose only), and expect first-time contributors' workflow runs to wait for "Approve and run".

## 2. Make identity real
- [ ] List explicit `approvers` (e-mail addresses). Left unset, any e-mail address counts as a person, so an address nobody has seen can approve, and an agent can mint one. Tightening `approvers` or `allow_self_approval` later never invalidates decisions accepted before the change (they keep standing); only decisions accepted after it need the new rules.
- [ ] `verify_approvals: true` and `identities` (git e-mail to GitHub login) for every approver: an approval counts only if that account also approved the pull request.
- [ ] `require_signed_commits: true` and `signing_keys` (one REAL key fingerprint per person, not a stand-in such as `REPLACE_ME`; `decigraph doctor --strict` fails on placeholders), so a commit can carry only its signer's events. Import the keys on the CI runner from the base branch: [ci-signing.md](ci-signing.md). **This blocks outside contributors from adding decision records**: a contributor whose key is not in `signing_keys` fails `commit_unsigned` or `signer_mismatch` on any commit that carries an event. Decide the route now: a maintainer records the proposal from an issue, a policy pull request adds the contributor's key, or a signing bot under `trusted_committers` re-records it.
- [ ] `author_aliases` for GitHub noreply or second addresses (`12345+ben@users.noreply.github.com: ben@example.com`), or `actor_commit_mismatch` fires on honest commits. An agent that commits as `noreply@anthropic.com` needs the same mapping (or a `trusted_committers` bot with signing); a person's GitHub approval does not excuse events in a commit by an unlisted author.
- [ ] Turning these on is tightening: `review` reports it as the info finding `policy_strengthened` (one line in the pull request comment), and the check passes. Loosening any of them later (fewer approvals, `approvers` emptied, a check turned off) is the error `policy_weakened`, which no approval excuses: do it in its own reviewed pull request. Adding people (the onboarding path) is `policy_changed` until a CODEOWNER of `.decisions/config.yaml` approves that pull request on GitHub (`policy_change_approved`); make it a small policy-only pull request.

## 3. Make merging safe
- [ ] Merge strategy: **rebase** or **merge commit** (or a merge queue; then the workflow **must** trigger on `merge_group:` too when its job is a required check, or queue entries wait for a check that never reports: its run reports `verification_skipped_merge_group` as info, because approvals were verified by each pull request's own `pull_request` run, which must stay the required check; [ci-signing.md](ci-signing.md)). **No squash** for branches that carry decision events: a squash puts several people's events under one author. If you must squash, list one trusted bot under `trusted_committers` (it also needs a good signature when signing is on). Two pull requests that approve the same proposal conflict in a queue: a person merges the base into one branch, runs `decigraph repair`, pushes and re-queues it (the queue cannot run the merge driver or repair).
- [ ] Install the merge driver in every clone: `decigraph doctor --fix` (also run by `decigraph init`; a fresh clone needs it before `doctor --strict` can pass). After a merge run `decigraph repair`.
- [ ] Approvers: each `path_approvers` rule lists **at least one more person than `required_approvals`** (a third approver for a two-approval rule), so what a member proposes can still gather approvals. `decigraph doctor` warns `quorum_unreachable` for a rule with fewer people than `required_approvals`, and also for a rule with exactly that many people when `allow_self_approval` is false (what one of them proposes can never gather enough approvals).
- [ ] A **triage rota**: with `required_triage: true` an unresolved candidate conflict blocks the merge; name who triages (a person who proposed neither decision runs `decigraph link A related_to B -m "independent: why"`, or links `conflicts_with` / supersedes).

## 4. Agents
- [ ] Agents must NOT share a user's Git identity. Give every agent a bot identity of its own (its own Git user, its own GitHub account or app, its own key listed under `signing_keys`), and set `allow_agent_accept: false` (the `init` default) so a person decides. An agent that runs as the user can sign and approve as the user, and nothing in the repository can tell.
- [ ] Do not list a bot in `approvers` or `identities` unless a person must really delegate to it.

## 5. Verify it
- [ ] `decigraph doctor --strict` exits 0 in CI and in every clone that has run `decigraph doctor --fix` (the merge driver is a per-clone setting that a fresh clone does not have, so a fresh clone fails only that one item, which says so and names the command; plain `decigraph doctor` exits 0 everywhere); `decigraph review --base main --head HEAD` passes on a real pull request.
- [ ] Try one forged hand edit in a throwaway pull request and see the check fail.
- [ ] `verify` and `doctor --strict` cannot see rollback or truncation of the newest journal event, and nothing sees an administrator merge. Schedule `decigraph audit --json` on the default branch (it runs the review for every commit, so it sees a removal or rollback in the middle of history, and prints approvers, signature status and the policy version per accepted decision; a single `review --base <root commit> --head main --local` compares only the two ends and does not) and pin `decigraph anchor` somewhere an attacker with write access cannot edit.

## 6. Who does what

Signed commits per person and the command line are an engineering setup, not something to ask every product manager to do. Split the rollout like this:

| Task | Engineer | Product manager or other approver |
| --- | --- | --- |
| Branch protection, required check, CODEOWNERS, workflow, token | does it | - |
| `approvers`, `identities`, `signing_keys`, `author_aliases` in `config.yaml` (reviewed pull request) | opens it with the real e-mails and key fingerprints | confirms the list of approvers is the right people |
| Keys and signing set up on each machine | sets it up with the person once | signs commits without thinking about it |
| `decigraph doctor --strict` in CI and each clone | runs it, fixes the items | - |
| Proposing, accepting, rejecting, deprecating a decision | - | does it (CLI, or an engineer pairs for the first week) |
| Reading "Read these before signing" and the pull request comment | - | does it: this is the control that does not depend on the detector |
| Triage of `triage_required` (a person who proposed neither decision) | names the rota | takes turns |
| Merge repair after two branches changed one decision (`decigraph repair`) | does it | - |

A decision is accepted only by the person's own `decigraph accept` under their own identity (nobody can accept for someone else), so a product manager who will approve needs the CLI once, set up by an engineer. Plan for the first few decisions to be recorded together, with the engineer at the next desk, and keep `allow_agent_accept: false`.

## What remains undetected (by design)
- A repository **admin** who disables protection or the workflow; edits that never reach a pull request.
- A contributor acting as someone else's Git identity when signing and `verify_approvals` are off, or who holds that person's signing key or GitHub session.
- **Scope laundering**: a decision's scope is self-declared, so a payments decision scoped to `docs/` escapes the payments `path_approvers` rule. The control is a person reading the changes table, plus `component_paths` and tags.
- A wrong but well-formed decision that a reviewer waves through, and a meaning flip the `correct` heuristic reads as a typo.

Details: [security-model.md](security-model.md), the README tables "What is and is not detected" and "Making it a real gate", [pm-guide.md](pm-guide.md).
