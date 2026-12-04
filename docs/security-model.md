# DeciGraph security model

This page says what DeciGraph protects, from whom, and where it stops. The short version: DeciGraph makes tampering with decision records **detectable** when the pull-request check (or `decigraph verify`) runs, and it **blocks** a merge only when the repository's platform settings enforce that check. It is not a sandbox. **Identity is advisory**: it comes from `git config user.email`, environment variables and the journal, which the caller controls. Without `verify_approvals` (an approval counts only if that person's GitHub account approved the pull request) and signed commits (`require_signed_commits`), a determined contributor with push access can forge a person's identity and DeciGraph cannot tell.

## Assets

| Asset | Where | Why it matters |
|---|---|---|
| Decision records | `.decisions/decisions/dec_*.md` | What the team decided; accepted ones govern code |
| Journal | `.decisions/journal/*.json` | Who did what, hash-chained per decision; the evidence behind every status |
| Links | `.decisions/graph/edges/` | `conflicts_with` links make contradictions visible |
| Policy | `.decisions/config.yaml` | Who may approve, how many approvals, whether agents may accept |
| Approvals | journal events, optionally checked against GitHub reviews | The human sign-off on a decision |

## What is and is not detected

Each row is checked by `tests/test_docs_claims.py`, which performs the attack in a temporary Git repository and runs the real review and `verify`. `undetected` means the test produced no error, warning or conflict and a clean `verify`.

| Attack | Outcome | Code | Precondition for this outcome |
|---|---|---|---|
| <!-- claim:hand-edit --> Hand edit of an accepted decision file | `error` | `accepted_content_changed` | `decigraph review` reports `accepted_content_changed` and `unjournaled_change` (and `approval_content_changed` when a proposal's approved text is edited); `decigraph verify` and `validate` report `hash_mismatch`. A merge is blocked only with a required check plus branch protection |
| <!-- claim:deletion --> Deleting a decision file | `error` | `decision_removed` | Review needs a base branch to compare with; `verify` reports `decision_missing` |
| <!-- claim:journal-edit --> Editing an existing journal event | `error` | `journal_modified` | Review compares with the merge-base, so it needs a pull request (`verify` alone reports `chain_broken`) |
| <!-- claim:journal-delete --> Deleting a journal event | `error` | `journal_deleted` | Same as above (`verify` alone reports `unjournaled_record` when the decision has no event left) |
| <!-- claim:journal-delete-first --> Deleting the only (first) journal event of a decision | `error` | `unjournaled_record` | Whole-tree `verify` and `validate`, no base needed: every decision file must be backed by at least one event |
| <!-- claim:journal-backdate --> Backdating a journal event before the event it follows in its decision's chain | `error` | `event_out_of_order` | Review compares the new event with its chain predecessor (and, as `event_timestamp_skew`, with the base commit date). Dates are self-reported, so a forger who stays after the previous event is not caught. Up to `clock_skew_tolerance_minutes` (default 5) before it is clock skew, see the next row |
| <!-- claim:journal-clock-skew --> Journal event dated a few minutes before the event it follows (honest clock skew between colleagues) | `info` | `event_clock_skew` | Within `clock_skew_tolerance_minutes` (default 5). Beyond the window it is the backdating row above (`event_out_of_order`, `chain_broken`) |
| <!-- claim:born-accepted --> Decision file written already `accepted`, with forged approvals and the propose event hand-edited to match (hashes correct) | `error` | `decision_born_accepted` | Review and `verify` cross-check approvals against the journal (`accepted_without_quorum`): no journalled approve by the people named in the file, a proposer approving themselves when `allow_self_approval` is false, someone outside `approvers`, or an agent accept the policy bans. Needs no base branch |
| <!-- claim:journal-postdate --> Post-dating a journal event (more than a day after its commit) | `warning` | `event_timestamp_skew` | A hint, not proof: both dates are self-reported |
| <!-- claim:journal-late-commit --> Committing an event days after it was recorded (honest late commit) | `info` | `event_recorded_earlier` | Only when the event is still dated after the event it follows and after the base commit; anything earlier is the backdating row above |
| <!-- claim:forged-event --> Hand-written, hash-correct event that rewrites accepted text | `error` | `accepted_content_changed` | Review compares accepted text with the merge-base, whatever the journal says. Needs a pull request |
| <!-- claim:forged-event-other-person --> Event naming a person who did not author the commit | `error` | `actor_commit_mismatch` | Commit is in the history review can see (not a shallow clone). Each event is judged on its own, also when the author's own events are in the same commit or every person is mapped |
| <!-- claim:spoof-committer --> Committer e-mail set to the victim's | `error` | `actor_commit_mismatch` | None: the committer e-mail is ignored, only the commit author counts |
| <!-- claim:spoof-author --> Commit author e-mail (`git config user.email`) set to the victim's | `undetected` | `-` | Review cannot tell it from an honest commit. `verify_approvals` (the victim's GitHub account must approve) and `require_signed_commits` are the controls aimed at it; neither is on by default |
| <!-- claim:spoof-author-signed --> Same forgery with `require_signed_commits: true` | `error` | `commit_unsigned` | The base config sets `require_signed_commits`. Tested with unsigned commits, and with a genuinely GnuPG-signed commit on an empty keyring (`E`, still refused) and after the key import (`G`); see docs/ci-signing.md |
| <!-- claim:env-forge-self --> `DECIGRAPH_ACTOR=human:<git user>` (or stripping the agent markers) so an agent acts as a person | `undetected` | `-` | The journal then names the Git user, exactly like an honest run. `verify_approvals` and signed commits are the controls aimed at it |
| <!-- claim:env-forge-other --> `DECIGRAPH_ACTOR=human:<someone else>` | `error` | `actor_commit_mismatch` | The forged person differs from the commit author, and no alias maps them |
| <!-- claim:config-weakening --> Pull request lowers `required_approvals` (or other rules) in `config.yaml` | `error` | `policy_weakened` | Review judges the change by the base branch's rules, not the pull request's |
| <!-- claim:policy-onboarding --> Pull request adds an approver to `config.yaml` | `error` | `policy_weakened` | Becomes `info` (`policy_change_approved`) only when a CODEOWNER of `config.yaml` verifiably approves the pull request on GitHub (needs CODEOWNERS and a token) |
| <!-- claim:conflict-link-removal --> Deleting a `conflicts_with` link while accepting the contradicting decision | `error` | `conflict_link_removed` | Either end accepted. A journaled `unlink` by a permitted person lowers it to `warning`, or to `info` (`conflict_link_unlinked`) when it states a `--reason` and neither decision's text changes. `decigraph unlink` prints that warning when it removes such a link |
| <!-- claim:schema-10-injection --> Hand-edit hidden behind a schema 1.0 journal event (no hashes) | `error` | `hash_mismatch` | The edited decision has an earlier hashed event. The 1.0 event is also reported (`legacy_event_added`: error when it is the newest event of its decision, else warning) |
| <!-- claim:squash-trick --> One commit carrying events by several people (squash) | `error` | `actor_commit_mismatch` | Every event by someone other than the commit author is an error, even when all people are mapped. Legitimate pair/mob/squash flows: one commit per person, or list a bot under `trusted_committers`, or `verify_approvals` (GitHub confirmed that person's approval), or `signing_keys` plus a commit signed with that person's key |
| <!-- claim:coauthor-trailer --> `Co-authored-by:` trailer naming the person whose event was forged | `error` | `actor_commit_mismatch` | A trailer is free text the committer controls, so it vouches only for a person that the base `author_aliases` names |
| <!-- claim:signer-mismatch --> Commit signed by someone else's trusted key | `error` | `signer_mismatch` | The base config sets `require_signed_commits` and `signing_keys`; the signer must be one of the commit author's keys. The message names the signer and the next steps (re-sign with the author's own key, GitHub web-flow key, second key); recipes in docs/ci-signing.md. Tested with a stubbed signature status |
| <!-- claim:second-agent-id --> Second agent id of the same Git user accepts what the first proposed (`allow_self_approval: false`) | `error` | `policy_violation` | Review judges by principal (the Git user an agent acts for), not by agent label, so the hand-written event is refused as the service would refuse it. The same holds for `approvers` and quorum |
| <!-- claim:base-config-invalid --> Base `config.yaml` exists but does not parse, and the pull request brings a loose one | `error` | `base_policy_invalid` | Strict defaults apply (no agent decides, no self-approval) and the head's config is never used as the base policy |
| <!-- claim:workflow-edit --> Pull request edits or deletes the workflow that runs the check | `undetected` | `-` | The check is the thing removed, so nothing reports it. Only CODEOWNERS for `.github/` with required Code Owner review, and branch protection requiring the check, stop it. `decigraph doctor` warns when CODEOWNERS lacks `.github/` |
| <!-- claim:correct-meaning-flip --> `decigraph correct` that flips the meaning with a one-word change ("Mature" to "Immature") | `warning` | `correction_meaning_may_change` | The decision goes back to `proposed` until a second person approves, and review shows old and new text. A heuristic: a flip with no number, negation, prefix or word-replacement signal reads as a typo |
| <!-- claim:correct-one-approver --> Hand-written `correct` event and edit that flips the meaning, approved by one person | `error` | `correction_needs_second_approver` | Review re-assesses the base text against the head text, whatever the event says; needs a pull request |
| <!-- claim:edge-hand-added --> Hand-added edge file (for example a forged human `related_to` waiver) with no journal event | `error` | `unjournaled_edge` | Review for new or changed edge files; `verify` and `validate` for every edge. An edge whose `created_by` differs from the journaled actor is `edge_actor_mismatch`, an edited one `edge_hash_mismatch`. The edge also never settles `triage_required` |
| <!-- claim:triage-self-waiver --> The proposer links their own conflicting decision `related_to` "independent: ..." | `error` | `triage_required` | Needs `required_triage: true`. Agents and proposers cannot waive; a person who proposed neither decision can |

Not in the table because they are not detectable by design: a repository admin who disables branch protection, and edits that never reach a pull request or a `verify` run.

## Controls

- **Hashes.** Every decision and journal event carries a content hash; review and `verify` recompute them (`hash_mismatch`).
- **Per-decision chain.** Each event records the hash of the previous event of its decision; inserts, reorders and rewrites are `chain_broken`. Two branches that both changed a decision are `chain_forked` (info); `decigraph repair` records the merge choice as a journaled `relink`, and `relink_unjustified` (error) rejects a relink that blesses a hand edit.
- **Every decision is backed by an event.** A decision file no event wrote is `unjournaled_record` (error) in `verify` and `validate`; a changed one is `unjournaled_change` in review.
- **Append-only journal.** Review compares with the merge-base: modified or deleted events are `journal_modified` / `journal_deleted`; a removed decision is `decision_removed`. `decigraph anchor` prints a journal head you can pin outside the repository and re-check later.
- **Accepted content is fixed.** Review compares every decision accepted at the merge-base with head: any change to its text, title, rationale or alternatives is `accepted_content_changed`, even when a hash-correct journal event vouches for it and even when the same change supersedes it (a supersede changes status only). Any other change is judged by its real effect (deprecate, supersede, rescope, confirm, implement) against the base policy, whatever the event's label claims (`accepted_change_not_permitted`). Approvals record a hash of the text they approved; editing text afterwards is `approval_content_changed`.
- **Corrections are sized (H24).** `decigraph correct` is for typos. Review shows the old and the new text of every correction (`decision_corrected`, info, and a "Corrected text" section in the comment and JSON). Size is a normalised edit distance per field; meaning signals are a changed number, an added or removed negation, a `sync`/`async`-style prefix flip, a word replaced by a different word, or more than two words added or removed. A signal is `correction_meaning_may_change` (warning, inside `--fail-on tamper`). Anything larger than a typo, or with a signal, needs a second person (the decision returns to `proposed`; review reports `correction_needs_second_approver` if only one person approved); a rewrite of more than half a field is refused by the service and is `correction_too_large` in review. Review judges base text against head text, so a chain of small corrections is judged by its total. The detector is a heuristic: a one-word flip with no signal looks like a typo, which is why the old and new text are always shown.
- **Triage waivers (H25).** With `required_triage`, only `conflicts_with` and `supersedes` settle a candidate pair for anyone. Every other link (`related_to` with a note, `depends_on`, ...) is a waiver and counts only when the journal event that created the edge records a human who proposed neither decision (nor acts for either proposer). `decigraph link` and the MCP tool warn `waiver_not_counted` when a link will not waive. Which human is at the keyboard stays advisory (rows `spoof-author`, `env-forge-self`).
- **Edge files are journaled records (H26).** Review (new or changed edge files) and `verify`/`validate` (every edge) require a journal event that wrote the edge and agrees with the file: `unjournaled_edge`, `edge_hash_mismatch` (file edited after the event) and `edge_actor_mismatch` (`created_by` is not the journaled actor) are errors. The event itself is checked like any other (`actor_commit_mismatch`).
- **Base-branch policy.** Review applies the rules from the merge-base, so a pull request cannot loosen its own rules (`policy_weakened`, `policy_violation`). A base with decisions but no `config.yaml` is judged by the defaults, not by the head's config.
- **`decigraph commit` is not an identity bypass.** It commits journal events person by person with that person as author (committer: you), so a shared checkout passes `actor_commit_mismatch` honestly. It only names a person whose e-mail is determinable and known (current git user, `identities`/`author_aliases`/approver lists, or an author in the history); an event naming a stranger is refused, and a modified journal file is refused. Naming a KNOWN colleague is exactly as strong as setting `git config user.email` by hand (`spoof-author`): `verify_approvals` and `require_signed_commits` (the signer must be the author's key, so the helper's commits fail `signer_mismatch`) are the controls aimed at that.
- **Authorship.** Each new event is tied to the commit that added it; only the commit author counts, and every event is judged on its own (`actor_commit_mismatch`), unless the commit is by a `trusted_committers` entry, the platform confirmed that person's approval (`verify_approvals`), or the commit is signed by that person's key (`signing_keys`). `Co-authored-by:` trailers only count for people the base `author_aliases` names. `require_signed_commits` adds `commit_unsigned`, and with `signing_keys` the signer must be the author's key (`signer_mismatch`). Event dates after the commit are `event_timestamp_skew`; a late commit of honest work is `event_recorded_earlier` (info); an event older than the one it follows by more than `clock_skew_tolerance_minutes` (default 5) is `event_out_of_order` (error), within it `event_clock_skew` (info). `review` and `verify` also cross-check every accepted decision against its own journal (`accepted_without_quorum`: approvals in the file must be backed by journalled approve/accept events by listed approvers, no self-approval when forbidden, no banned agent accept) and refuse a decision whose creating event already leaves it accepted (`decision_born_accepted`). A decision accepted before `required_approvals` was raised is judged by the number then in force (read from the committed history of `config.yaml`); a backdated accept event could try to claim that, which the backdating checks above report.
- **Verified approvals** (`verify_approvals: true`). A person's approval counts only if their mapped GitHub account approved the pull request (`approval_unverified`); with no pull request information the review fails (`verification_skipped`).
- **`--fail-on tamper`.** Fails on every error, every new conflict and the tampering warnings below; the Action default.

| Tampering warning | Meaning |
|---|---|
| `conflict_link_removed` | A `conflicts_with` link was removed through a journaled `unlink` by a permitted person (without one it is an error) |
| `policy_changed` | The policy file changed in a way that is not a clear weakening; a person should read the diff |
| `legacy_event_added` | A journal event without chain fields was added (an error when it is the newest event of its decision) |
| `actor_unchecked` | An actor could not be attributed to a commit (shallow clone, agent with no person); info findings are listed collapsed in the PR comment |
| `event_timestamp_skew` | An event is dated more than a day after its commit, or before its chain predecessor or the base commit |
| `event_recorded_earlier` | Info: an event was recorded days before it was committed (late commit), but after its predecessor and the base commit |

The list lives in one place, `TAMPER_CODE_DOCS` in `src/decigraph/review.py`. An agent decision that is only unconfirmed is not in it.

## Attackers

### Careless agent
Acts through the CLI or MCP server, by mistake or from a wrong prompt: proposes too much, accepts something it should not, edits a record file directly.
- **Prevented (by the service):** agent accept unless `allow_agent_accept` and the approver rules allow it; agents cannot approve, reject, deprecate, confirm, or remove a `conflicts_with` link on accepted decisions; accepted text cannot be edited.
- **Detected:** hand-edited records (`hash_mismatch`, `unjournaled_change`, `accepted_content_changed`); agent-accepted decisions stay flagged until a person confirms.
- **Not covered:** a wrong but well-formed proposal that a reviewer waves through.

### Rogue agent
Deliberately works around the rules inside the user's shell: strips the environment markers, sets `DECIGRAPH_ACTOR`, changes `git config user.email`, or edits files and the journal by hand.
- **Prevented:** nothing on the machine; identity is advisory.
- **Detected (in the pull request):** forged or edited records and journal entries; policy loosening; an event naming a person other than the commit author.
- **Not covered:** acting as the Git user (rows `env-forge-self`, `spoof-author`); with `verify_approvals`, only approvals that no real GitHub account gave are caught, not one for an identity whose owner really did approve the pull request.

### Malicious contributor
Opens a pull request that rewrites history, deletes a conflicting decision or link, weakens the policy, or fabricates approvals.
- **Prevented:** merge, when branch protection requires the DeciGraph check (with `fail-on: tamper`) and Code Owner review of `.decisions/` and `.github/`.
- **Detected:** the errors and warnings in the table above, judged against the base branch.
- **Not covered:** forging an author identity without `verify_approvals` or signed commits; editing or deleting the workflow when `.github/` is not under CODEOWNERS (row `workflow-edit`); a contributor who is also a legitimate approver approving their own decision when `allow_self_approval` is on; a social-engineered reviewer; changes outside `.decisions/` that make a decision false.

### Malicious admin
Has admin rights on the repository: can disable branch protection, edit or remove the workflow, dismiss reviews, force-push, or merge past failing checks.
- **Prevented:** nothing. Administrators can bypass any platform setting, and DeciGraph runs inside the platform they control.
- **Detected:** after the fact, if anyone later runs `decigraph verify` on a copy of history they trust, or `decigraph anchor --verify` against a head pinned elsewhere.
- **Not covered:** a determined admin who rewrites history consistently, or who keeps the check from running.

## Things that are not a defence

- **Local-only edits** are not checked until they reach a pull request or someone runs `decigraph verify`.
- **The write lock** (`.decisions/.lock` plus a ticket queue under `graph/index/queue/`) is local. It serialises writers on one machine in arrival order; clones do not coordinate. A writer that waits longer than `lock_timeout_seconds` fails with `repository_busy` having written nothing, so retrying is safe. Merges are safe because each record is a separate file with a unique ID; the Git merge driver (`decigraph doctor --fix`) merges same-link edges and implement records, and `decigraph repair` journals the result as two `merge` events (`merge_unjustified` is an error when such an event does not bind two real file versions of the decision; the content of the merged file is not re-derived by `verify`, so review the diff of a merge like any other).
- **CODEOWNERS teams** (`@org/team`) are resolved through the GitHub teams API, which needs a token that can read the organisation's teams; the default `GITHUB_TOKEN` cannot, and the check then fails closed (`team_unresolved`).
- **The first pull request that adds `.decisions/`** has no base policy to judge it by, so it is judged by its own `config.yaml`; review says so (`policy_bootstrap`, info; tested). Have a person read that file as the project's initial policy.
- **Signed commits** are verified with `git log --format=%G?`. Only unsigned commits being refused is tested; acceptance of a real signature has not been tested with real keys.

## Making it a real gate

See the README section of the same name and its [configuration reference](../README.md#configuration-reference): CODEOWNERS for `.decisions/` and `.github/`, branch protection that requires the Action and Code Owner review (including administrators), signed commits with `require_signed_commits`, `verify_approvals: true` with `identities`, and `fail-on: tamper`. `decigraph doctor` reports which are in place.
