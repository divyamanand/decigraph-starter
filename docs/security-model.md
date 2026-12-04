# DeciGraph security model

This page says what DeciGraph protects, from whom, and where it stops. The short version: DeciGraph makes tampering with decision records **detectable** in a pull request, and it makes some of it **prevented** when the repository's platform settings back it up. It is not a sandbox, and on a single machine its identity checks are advisory.

## Assets

| Asset | Where | Why it matters |
|---|---|---|
| Decision records | `.decisions/decisions/dec_*.md` | What the team decided; accepted ones govern code |
| Journal | `.decisions/journal/*.json` | Who did what, hash-chained; the evidence behind every status |
| Links | `.decisions/graph/edges/` | `conflicts_with` links make contradictions visible |
| Policy | `.decisions/config.yaml` | Who may approve, how many approvals, whether agents may accept |
| Approvals | journal events, optionally checked against GitHub reviews | The human sign-off on a decision |

## Controls

- **Hashes.** Every decision and journal event carries a content hash; review recomputes them (`hash_mismatch`).
- **Chain.** Journal events link to their predecessor; inserts, reorders and rewrites are `chain_broken`, a branch is `chain_forked`.
- **Append-only journal.** Review compares with the base branch: modified or deleted events are `journal_modified` / `journal_deleted`; any decision that changed with no journal event is `unjournaled_change`; a removed decision is `decision_removed`. Review also compares the content of every decision accepted at the merge-base with head: any change to its text, rationale, title or alternatives is `accepted_content_changed` even when a hash-correct journal event vouches for it (unless the decision is superseded in the same change), and any other change is judged by its real effect (deprecate, supersede, rescope, confirm, implement) against the base policy, whatever the event's label claims (`accepted_change_not_permitted`). Approvals record a hash of the text they approved; editing text afterwards is `approval_content_changed` (review) or `approval_hash_mismatch` (`verify`). Removing a `conflicts_with` link without a journaled `unlink` by a permitted person is an error (`conflict_link_removed`) when either end is accepted.
- **Base-branch policy.** Review applies the rules from the merge-base, so a pull request cannot loosen its own rules (`policy_weakened`, `policy_violation`).
- **Verified approvals** (`verify_approvals: true`). A person's approval counts only if their mapped GitHub account approved the pull request (`approval_unverified`).
- **`--fail-on tamper`.** Fails on every error and on the tampering warnings below; the Action default.

| Warning code | Meaning |
|---|---|
| `conflict_link_removed` | A `conflicts_with` link was removed through a journaled `unlink` by a permitted person (without one it is an error) |
| `policy_changed` | The policy file changed without clearly weakening it |
| `chain_forked` | Two journal events share the same predecessor |
| `legacy_event_added` | A journal event without chain fields was added |
| `actor_unchecked` | An actor could not be checked against the policy or platform |

The list lives in one place, `TAMPER_CODE_DOCS` in `src/decigraph/review.py`. An agent decision that is only unconfirmed is not in it.

## Attackers

### Careless agent
Acts through the CLI or MCP server, by mistake or from a wrong prompt: proposes too much, accepts something it should not, edits a record file directly.
- **Prevented:** agent accept unless `allow_agent_accept` and the approver rules allow it; agents cannot approve, reject, deprecate, confirm, or remove a `conflicts_with` link on accepted decisions; accepted text cannot be edited through the service.
- **Detected:** hand-edited records (`hash_mismatch`, `unjournaled_change`, `accepted_content_changed`); agent-accepted decisions stay flagged until a person confirms.
- **Not covered:** a wrong but well-formed proposal that a reviewer waves through.

### Rogue agent
Deliberately works around the rules inside the user's shell: strips the environment markers so it counts as the Git user, sets `DECIGRAPH_ACTOR`, changes `git config user.email`, or edits files and the journal by hand.
- **Prevented:** nothing on the machine; identity is worked out from things the caller controls and is advisory.
- **Detected (in the pull request):** forged or edited records and journal entries (hashes, chain, append-only); policy loosening; with `verify_approvals`, approvals that no real GitHub account gave.
- **Not covered:** an approval forged for an identity whose owner really did approve the pull request; anything committed and merged without the check or review; secrets or code the agent can already reach.

### Malicious contributor
Opens a pull request that rewrites history, deletes a conflicting decision or link, weakens the policy, or fabricates approvals.
- **Prevented:** merge, when branch protection requires the DeciGraph check (with `fail-on: tamper`) and Code Owner review of `.decisions/`.
- **Detected:** every tampering finding listed above, judged against the base branch.
- **Not covered:** a change the check cannot see: a contributor who is also a legitimate approver can approve their own decision if `allow_self_approval` is on; a social-engineered reviewer; changes outside `.decisions/` that make a decision false.

### Malicious admin
Has admin rights on the repository: can disable branch protection, edit or remove the workflow, dismiss reviews, force-push, or merge past failing checks.
- **Prevented:** nothing. Administrators can bypass any platform setting, and DeciGraph runs inside the platform they control.
- **Detected:** after the fact, if anyone later runs `decigraph verify` against a copy of history they trust (hash and chain breaks, missing events). Signed commits and an external copy of the journal head make rewrites easier to prove.
- **Not covered:** a determined admin who rewrites history consistently, or who keeps the check from running.

## Things that are not a defence

- **Local-only edits** are not checked until they reach a pull request or someone runs `decigraph verify`.
- **The write lock** (`.decisions/.lock`) is a local file. It serialises writers on one machine; clones do not coordinate. Merges are safe because each record is a separate file with a unique ID.
- **CODEOWNERS teams** (`@org/team`) are not expanded by DeciGraph; path approvers that use them fail closed.

## Making it a real gate

See the README section of the same name: CODEOWNERS for `.decisions/`, branch protection that requires the Action and Code Owner review (including administrators), signed commits, `verify_approvals: true`, and `fail-on: tamper`. `decigraph doctor` reports which are in place.
