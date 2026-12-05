# DeciGraph

Git for decisions. DeciGraph records engineering decisions next to the code they govern: what was decided, why, which options were rejected, who was involved, and which files and lines it drives. People and AI coding agents share one record, and the record is plain files in your repository.

| You want to | Use |
|---|---|
| Ask "why is this line like this?" | `decigraph why src/app.py:42`, or hover the line in VS Code |
| Stop your coding agent re-deciding settled questions | The Claude Code plugin (or the MCP server with any agent) |
| Know who proposed, approved and confirmed a decision | `decigraph show`, `decigraph who` |
| Catch two decisions that contradict each other before merge | The GitHub Action |
| See how decisions depend on each other | `decigraph graph`, or the graph panel in VS Code |

## Install

Python 3.11 or newer and Git are required. The package is not on PyPI yet, so install from this repository:

```bash
uv tool install "decigraph-core[mcp] @ git+https://github.com/Hemlata009/decigraph-starter"
# or: pipx install "decigraph-core[mcp] @ git+https://github.com/Hemlata009/decigraph-starter"
```

This gives you the `decigraph` command and the `decigraph-mcp` server.

## Five-minute tour

```bash
cd your-repo
decigraph init

decigraph propose --title "Use PostgreSQL for orders" \
  --summary "Orders live in PostgreSQL." \
  --rationale "We need transactions across servers." \
  --alternative "MongoDB::Payments need multi-row transactions" \
  --path src/orders

decigraph accept dec_3fa9c1d2          # any unique prefix of the ID works
git add .decisions && git commit -m "Record the orders store decision"
```

Several people (or an agent acting for someone) recording decisions in one shared checkout? Review judges each
journal event against the author of the commit that added it, so use `decigraph commit` instead of `git commit`:
it makes one commit per person, authored by that person (the committer stays you), and leaves your other changes for
a final commit you name (`decigraph commit --final-message "Move orders to PostgreSQL"`; `--dry-run` shows the plan). A new, untracked `.decisions/config.yaml`, `.gitattributes` and `.gitignore` go into a first commit of their own (ahead of the events they govern; `--path` skips this). The final commit holds tracked changes only: untracked files outside `.decisions/` are listed and left alone unless you name them with `--path`. Author names come from the git history for that e-mail, never from your local `user.name`. **Under `require_signed_commits` with `signing_keys` it refuses**: it can only author as a person and sign with your key, which review judges `signer_mismatch`. Each person then commits and signs their own events, or a bot under `trusted_committers` makes and signs the commits; `decigraph commit --as-me` covers the one case where every event is yours.
It refuses, and commits nothing, when a person's e-mail cannot be determined or is not a known person (the current
git user, `identities` / `author_aliases` / approvers, or an author in the history). It fixes attribution mechanics
only: review still judges every event against its commit author, and a forged event naming a stranger still fails.

Carry out the decision and name it in the commit:

```bash
git commit -m "Move orders to PostgreSQL" -m "Decision: dec_3fa9c1d2"
decigraph why src/orders/db.py:12
```

```text
src/orders/db.py:12
  Last changed by 4c1d2e9a (Asha Rao, 2026-11-20 10:02): Move orders to PostgreSQL
  Decisions behind this line:
    dec_3fa9c1d2  accepted    Use PostgreSQL for orders
  Decisions covering this file:
    dec_3fa9c1d2  accepted    Use PostgreSQL for orders  [src/orders]
```

To try it on ready-made data, build the demo repositories: `python demo/build_demo.py` (see [Demo repositories](#demo-repositories)).

## Concepts

| Concept | Meaning |
|---|---|
| Decision | One Markdown file in `.decisions/decisions/`: title, summary, context, rationale, rejected alternatives, consequences, scope |
| Scope | The files, folders or globs a decision governs (`src/orders`, `**/migrations`), plus components and tags |
| Status | `proposed` → `accepted` or `rejected`; an accepted decision can later be `superseded` or `deprecated` |
| Link | `depends_on`, `supersedes` (both must stay free of loops), `conflicts_with`, `related_to`; one JSON file each |
| Journal | One file per action in `.decisions/journal/`: who did what, when. Hash-chained per decision and checked by the pull-request review and `decigraph verify`; tampering is detected, not prevented (see [What is and is not detected](#what-is-and-is-not-detected)) |
| Person | Identified by `git config user.email` |
| Agent | An AI coding agent; always recorded as acting on behalf of the Git user |

### Who may do what

| Action | Person | Agent |
|---|---|---|
| `propose`, `amend` a proposal, `comment`, `link`, `unlink`, `implement` | yes | yes |
| `unlink` a `conflicts_with` link when either decision is accepted | yes | no |
| `amend` the scope or review date of an accepted decision | yes | no |
| `accept`, `supersede` | yes | only if `allow_agent_accept` is on and one approval is enough |
| `approve`, `reject`, `deprecate`, `confirm` | yes | no |
| `correct` a typo in the text of an accepted decision | yes (approvers, `path_approvers`) | no |

When `approvers` is set, an agent may accept only while acting for one of them. A decision accepted by an agent is marked as such and reported until a person runs `decigraph confirm`. A command run inside an agent's shell (Claude Code, Cursor) acts as that agent, so an agent cannot approve its own work through the command line. On one machine this boundary is advisory. The pull-request check detects what it can see, and it blocks a merge only with the controls in [Making it a real gate](#making-it-a-real-gate).

## What is and is not detected

DeciGraph **detects** tampering when `decigraph review` (the GitHub Action) or `decigraph verify` runs on it. It **blocks** a merge only when the platform enforces the check (see [Making it a real gate](#making-it-a-real-gate)). Identity (who a person or agent is) is **advisory**: it is read from `git config user.email`, environment variables and the journal, all of which the caller controls. Without `verify_approvals` (an approval counts only if that person's GitHub account really approved the pull request) and signed commits (`require_signed_commits`), a determined contributor with push access can forge a person's identity, and the check cannot tell.

Each row below is checked by `tests/test_docs_claims.py`, which performs the attack in a temporary Git repository and runs the real review and `verify`. `undetected` means the test produced no error, warning or conflict and a clean `verify`.

| Attack | Outcome | Code | Precondition for this outcome |
|---|---|---|---|
| <!-- claim:hand-edit --> Hand edit of an accepted decision file | `error` | `accepted_content_changed` | `decigraph review` reports `accepted_content_changed` and `unjournaled_change` (and `approval_content_changed` when a proposal's approved text is edited); `decigraph verify` and `validate` report `hash_mismatch`. A merge is blocked only with a required check plus branch protection |
| <!-- claim:deletion --> Deleting a decision file | `error` | `decision_removed` | Review needs a base branch to compare with; `verify` reports `decision_missing` |
| <!-- claim:journal-edit --> Editing an existing journal event | `error` | `journal_modified` | Review compares with the merge-base, so it needs a pull request (`verify` alone reports `chain_broken`) |
| <!-- claim:journal-delete --> Deleting a journal event | `error` | `journal_deleted` | Same as above (`verify` alone reports `unjournaled_record` only when the decision has no event left: deleting the newest event and restoring the older file, or deleting a whole decision with its events, passes `verify` and `validate`; see "What `verify` alone cannot see") |
| <!-- claim:journal-delete-first --> Deleting the only (first) journal event of a decision | `error` | `unjournaled_record` | Whole-tree `verify` and `validate`, no base needed: every decision file must be backed by at least one event |
| <!-- claim:journal-backdate --> Backdating a journal event before the event it follows in its decision's chain | `error` | `event_out_of_order` | Review compares the new event with its chain predecessor (and, as `event_timestamp_skew`, with the base commit date). Dates are self-reported, so a forger who stays after the previous event is not caught. Up to `clock_skew_tolerance_minutes` (default 5) before it is clock skew, see the next row |
| <!-- claim:journal-clock-skew --> Journal event dated a few minutes before the event it follows (honest clock skew between colleagues) | `info` | `event_clock_skew` | Within `clock_skew_tolerance_minutes` (default 5). Beyond the window it is the backdating row above (`event_out_of_order`, `chain_broken`) |
| <!-- claim:born-accepted --> Decision file written already `accepted`, with forged approvals and the propose event hand-edited to match (hashes correct) | `error` | `decision_born_accepted` | Review and `verify` cross-check approvals against the journal (`accepted_without_quorum`): no journalled approve by the people named in the file, a proposer approving themselves when `allow_self_approval` is false, someone outside `approvers`, or an agent accept the policy bans. Needs no base branch |
| <!-- claim:journal-postdate --> Post-dating a journal event (more than a day after its commit) | `warning` | `event_timestamp_skew` | A hint, not proof: both dates are self-reported |
| <!-- claim:journal-backdate-chain --> Backdating a whole new decision chain (events, author date and committer date all set to the past, so they agree) | `warning` | `event_timestamp_skew` | Review compares the commit's committer date with its parent commit's (more than `clock_skew_tolerance_minutes` earlier) and, with `require_signed_commits`, a GnuPG signature's own time with the commit date; SSH signatures carry no time. Fails `--fail-on tamper`. All dates are self-reported: a forger who keeps the commit dated after its parent is not caught, so compare with when the push really happened |
| <!-- claim:journal-backdate-author-date --> Backdating events and only the AUTHOR date (`GIT_AUTHOR_DATE`), or setting back only the committer date | `warning` | `event_timestamp_skew` | Review compares the author date with the parent commit's author date (more than a day earlier), with the committer date (a commit authored a day or more before it was committed, with its events dated to match, which a rebase also does) and the event with the author date even when the committer date was set back to the event. Dates are self-reported: a forger who keeps every date after the parent commit is not caught |
| <!-- claim:stale-branch-removed-approver --> A person removed from `approvers` (or an approver the target branch tightened away) accepts on a branch that was cut before the removal | `error` | `policy_violation` | Review judges a branch's new decisions by the merge-base rules AND by the rules on the tip of the base branch when it has moved on (the stricter wins). Without a base tip that differs (a direct push, `--base` the merge-base itself) only the merge-base rules apply; whole-tree `verify` then judges the accept by the config in force when its file reached Git as well as by its own timestamp |
| <!-- claim:bulk-accept --> One person accepts or approves many decisions in one command (`--all-ready`, `--query`, several ids) or as a loop of single commands | `warning` | `bulk_action` | Each decision still has its own event, so it looks like individual review; the event note is marked `[bulk: true n=N]` and review counts them (also five or more by one person within ten seconds without the marker, so a shell loop of single `approve` calls is counted too). Fails `--fail-on warnings` only; `verify` reports it as `info`. A pull request approval covers the change, not each decision read |
| <!-- claim:policy-change-unsigned --> `config.yaml` changed in a commit that is not signed, with `require_signed_commits` on in the base | `error` | `policy_change_unsigned` | Review names every commit that changed the policy file, with its author and signature, in the policy finding. A policy commit carries no journal event, so no other check asks for its signature. An administrator merge or a direct push to the default branch leaves nothing for review to see |
| <!-- claim:journal-late-commit --> Committing an event days after it was recorded (honest late commit) | `info` | `event_recorded_earlier` | Only when the event is still dated after the event it follows and after the base commit; anything earlier is the backdating row above |
| <!-- claim:forged-event --> Hand-written, hash-correct event that rewrites accepted text | `error` | `accepted_content_changed` | Review compares accepted text with the merge-base, whatever the journal says. Needs a pull request |
| <!-- claim:forged-event-other-person --> Event naming a person who did not author the commit | `error` | `actor_commit_mismatch` | Commit is in the history review can see (not a shallow clone). Each event is judged on its own, also when the author's own events are in the same commit or every person is mapped |
| <!-- claim:spoof-committer --> Committer e-mail set to the victim's | `error` | `actor_commit_mismatch` | None: the committer e-mail is ignored, only the commit author counts |
| <!-- claim:spoof-author --> Commit author e-mail (`git config user.email`) set to the victim's | `undetected` | `-` | Review cannot tell it from an honest commit. `verify_approvals` (the victim's GitHub account must approve) and `require_signed_commits` are the controls aimed at it; neither is on by default |
| <!-- claim:spoof-author-signed --> Same forgery with `require_signed_commits: true` | `error` | `commit_unsigned` | The base config sets `require_signed_commits`. Tested with unsigned commits, and with a genuinely GnuPG-signed commit on an empty keyring (`E`, still refused) and after the key import (`G`); see [docs/ci-signing.md](docs/ci-signing.md) |
| <!-- claim:env-forge-self --> `DECIGRAPH_ACTOR=human:<git user>` in a shell that still carries an agent marker (`CLAUDECODE`, `CURSOR_AGENT`, `DECIGRAPH_AGENT`) so an agent acts as a person | `warning` | `actor_env_override` | The event note carries `[env-actor]`, review warns, and `decigraph commit` refuses to author such an event as the named person unless you pass `--allow-env-actor`. A tripwire, not a lock: it fails `--fail-on warnings` only |
| <!-- claim:env-forge-stripped --> The same, after stripping the agent markers (`env -u CLAUDECODE DECIGRAPH_ACTOR=human:<git user> decigraph accept ...`) | `undetected` | `-` | The journal then names the Git user, exactly like an honest run, and `decigraph commit` is only as strong as `git config user.email`. `verify_approvals` and signed commits are the controls aimed at it |
| <!-- claim:env-forge-other --> `DECIGRAPH_ACTOR=human:<someone else>` | `error` | `actor_commit_mismatch` | The forged person differs from the commit author, and no alias maps them |
| <!-- claim:config-weakening --> Pull request lowers `required_approvals` (or other rules) in `config.yaml` | `error` | `policy_weakened` | Review judges the change by the base branch's rules, not the pull request's. A weakening never passes on approval alone (not even a CODEOWNER's): after CODEOWNER approval of a policy-only pull request an administrator merges it with the check overridden; later pull requests use the new rules |
| <!-- claim:policy-onboarding --> Pull request adds an approver to `config.yaml` | `error` | `policy_weakened` | Becomes `info` (`policy_change_approved`) only when a CODEOWNER of `config.yaml` verifiably approves the pull request on GitHub (needs CODEOWNERS and a token). A team owner (`@org/team`) counts when the token can read the team or the BASE config lists its members under `codeowner_teams`; otherwise the error names the team and the fix |
| <!-- claim:conflict-link-removal --> Deleting a `conflicts_with` link while accepting the contradicting decision | `error` | `conflict_link_removed` | Either end accepted. A journaled `unlink` by a permitted person lowers it to `warning`, or to `info` (`conflict_link_unlinked`) when it states a `--reason` and neither decision's text changes. `decigraph unlink` prints that warning when it removes such a link |
| <!-- claim:schema-10-injection --> Hand-edit hidden behind a schema 1.0 journal event (no hashes) | `error` | `hash_mismatch` | The edited decision has an earlier hashed event. The 1.0 event is also reported (`legacy_event_added`: error when it is the newest event of its decision, else warning) |
| <!-- claim:squash-trick --> One commit carrying events by several people (squash) | `error` | `actor_commit_mismatch` | Every event by someone other than the commit author is an error, even when all people are mapped. Legitimate pair/mob/squash flows: one commit per person, or list a bot under `trusted_committers`, or `verify_approvals` (GitHub confirmed that person's approval of the head commit) **and** the commit's author is itself listed under `author_aliases` or `trusted_committers`, or `signing_keys` plus a commit signed with that person's key |
| <!-- claim:bot-forged-approved-events --> A bot or agent commit (its own author e-mail, for example `noreply@anthropic.com`) carries accept/approve events in the names of people who approved the pull request on GitHub (`verify_approvals`) | `error` | `actor_commit_mismatch` | A person's GitHub approval of the head commit excuses an event they did not author only when the commit's author is itself listed under the base `author_aliases` or `trusted_committers`. An unlisted author is an error however many named people approved; the message names the onboarding steps. If the bot IS listed there (or the bot's commit is signed with the named person's key), its events pass: that is the trust you granted |
| <!-- claim:merge-group-approvals --> Merge-queue (`merge_group`) run with `verify_approvals: true` | `info` | `verification_skipped_merge_group` | A queue run has no pull request, so approvals are not re-checked there (the run says so); each queued pull request's own `pull_request` run checked them, so that run must stay a required check. Hashes, chains, signing, policy and quorum are still checked on the queue commit. `decigraph doctor` warns when the queue is the only run |
| <!-- claim:coauthor-trailer --> `Co-authored-by:` trailer naming the person whose event was forged | `error` | `actor_commit_mismatch` | A trailer is free text the committer controls, so it vouches only for a person that the base `author_aliases` names |
| <!-- claim:signer-mismatch --> Commit signed by someone else's trusted key | `error` | `signer_mismatch` | The base config sets `require_signed_commits` and `signing_keys`; the signer must be one of the commit author's keys. The message names the signer and the next steps (re-sign with the author's own key, GitHub web-flow key, second key); recipes in [docs/ci-signing.md](docs/ci-signing.md). Tested with a stubbed signature status |
| <!-- claim:second-agent-id --> Second agent id of the same Git user accepts what the first proposed (`allow_self_approval: false`) | `error` | `policy_violation` | Review judges by principal (the Git user an agent acts for), not by agent label, so the hand-written event is refused as the service would refuse it. The same holds for `approvers` and quorum |
| <!-- claim:base-config-invalid --> Base `config.yaml` exists but does not parse, and the pull request brings a loose one | `error` | `base_policy_invalid` | Strict defaults apply (no agent decides, no self-approval) and the head's config is never used as the base policy |
| <!-- claim:workflow-edit --> Pull request edits the workflow that runs the check (switches its trigger off, changes what it runs) | `undetected` | `-` | The check is the thing edited, so nothing reports it. Only CODEOWNERS for `.github/` with required Code Owner review, and branch protection requiring the check, stop it. `decigraph doctor` warns when CODEOWNERS lacks `.github/`. (Deleting the workflow, or rewriting it so that no workflow runs `decigraph review`, is reported: see `governance-file-removed`) |
| <!-- claim:governance-file-removed --> Pull request removes the `.decisions/` entry from CODEOWNERS (or empties it), deletes the workflow that runs `decigraph review`, or removes the `identities` map | `error` | `governance_file_removed` | Review only (it needs the base to compare with); nothing is reported when the base had none of them. Detecting is not preventing: only Code Owner review of `.github/` and branch protection stop a pull request that removes its own gate |
| <!-- claim:correct-meaning-flip --> `decigraph correct` that flips the meaning with a one-word change ("Mature" to "Immature") | `warning` | `correction_meaning_may_change` | The decision goes back to `proposed` until a second person approves (then see the next row), and review shows old and new text. A heuristic: a flip with no number, negation, prefix or word-replacement signal reads as a typo |
| <!-- claim:correct-meaning-approved --> The same meaning-changing `correct`, once a second person approved the corrected text (the quorum is met) | `info` | `correction_meaning_reviewed` | The warning clears because a person other than the corrector read and approved the new text; the old and new text stay in the review. Until then it is `correction_meaning_may_change` (warning) |
| <!-- claim:status-resurrect --> A person's `reject` of a proposal is dropped by a merge resolution that keeps the other branch's file (`git checkout --ours/--theirs`), so the proposal is `proposed` again; `repair --acknowledge` would record keeping it | `error` | `status_regression` | `verify` and `review` both fail whichever of the accept and the reject has the later timestamp, and whoever resolved the merge (`merge_dropped_change` warns too); `repair --acknowledge` refuses to keep the file over a rejection unless the repairer names the decision with `--keep-over-rejection` and an id prefix of at least 8 hex characters after `dec_` (an approver only; recorded in the journal as the person's choice, and then `review` accepts it with a `rejection_overridden` warning, next row). A contested accept-versus-reject of one proposal stays a person's call through `repair`; a merge commit by someone who is not an approver cannot settle it |
| <!-- claim:repair-override-rejection --> An approver keeps a file over another person's reject with `decigraph repair --keep-over-rejection ID` (the id needs 8 or more hex characters after `dec_`; a plain `repair` after a second merge is refused the same way) | `warning` | `rejection_overridden` | The PR comment names who overruled whose reject; one approver can still do it alone, so a second person should read the line. `merge_choice_recorded` (warning) lists, once, any accept, deprecate or implement the recorded merge choice dropped |
| <!-- claim:retire-below-quorum --> One person deprecates an ACCEPTED decision that needed `required_approvals` people to accept | `warning` | `retired_below_quorum` | Warning by default (fails `--fail-on warnings`); with `retire_requires_quorum: true` it is an error and the service records a retire vote per person and deprecates only once enough distinct people ran `decigraph deprecate` (single-approver projects never see it) |
| <!-- claim:status-resurrect-hand-edit --> A superseded, rejected or deprecated decision's status line is edited back to `accepted` or `proposed` by hand | `error` | `status_regression` | `verify` and `review` both fail; `repair` refuses to record the older status |
| <!-- claim:journal-duplicate-event --> A journal event file is copied under a second file name (same event id) | `error` | `journal_duplicate_event` | `verify` and `review` both fail; delete the copy. Only a plain copy is caught here: an event with a changed id is a different event and goes through the hash-chain checks |
| <!-- claim:correct-wording-only --> `decigraph correct` that only changes case, punctuation, whitespace, an article or a small joining word added or removed ("the", "a", "an", "is", "of", "in", "on", "at", "to", "for", "with", "by", "from", "and", "or", "but", "as", "that", "this", "it"); swapping one joining word for another (`and` to `or`, `in` to `at`, `before` to `after`) is a meaning change | `info` | `decision_corrected` | Typo-class: the one-approver flow stays and there is no meaning warning. A changed number, a negation, a replaced word or an added or removed content word still sends the decision back to `proposed`, and the message names the signal and the way on (a second approver, or `supersede`) |
| <!-- claim:triage-bulk-waiver --> A person records one bulk waiver (`decigraph triage waive --from-import BATCH -m "independent: ..."`) for the candidate pairs of an import batch | `info` | `bulk_triage_waiver` | Needs `required_triage: true`. One journaled event shown as one finding with the pair count. Each pair still has to count on its own (a person who proposed neither decision); it binds those pairs only, so pairs that appear later need triage; agents cannot record it (`bulk_triage_waiver_not_counted`) |
| <!-- claim:correct-one-approver --> Hand-written `correct` event and edit that flips the meaning, approved by one person | `error` | `correction_needs_second_approver` | Review re-assesses the base text against the head text, whatever the event says; needs a pull request |
| <!-- claim:edge-hand-added --> Hand-added edge file (for example a forged human `related_to` waiver) with no journal event | `error` | `unjournaled_edge` | Review for new or changed edge files; `verify` and `validate` for every edge. An edge whose `created_by` differs from the journaled actor is `edge_actor_mismatch`, an edited one `edge_hash_mismatch`. The edge also never settles `triage_required` |
| <!-- claim:triage-self-waiver --> The proposer links their own conflicting decision `related_to` "independent: ..." | `error` | `triage_required` | Needs `required_triage: true`. Agents and proposers cannot waive; a person who proposed neither decision can |
| <!-- claim:meta-file-edit --> Pull request edits `.decisions/.gitignore` (for example `journal/*.json`) or `.gitattributes` so records vanish from Git or merge wrongly | `error` | `decision_meta_file_changed` | Any change that does not leave the file with the rules `decigraph init` writes; `verify` and `doctor` also report ignore rules that would hide journal, decision or edge files |
| <!-- claim:config-duplicate-key --> `config.yaml` with a key written twice (YAML would keep the last one silently) | `error` | `policy_invalid` | The file is a config error, so it cannot be used (and as the base file: `base_policy_invalid`); `verify` reports it too |
| <!-- claim:journal-newest-edit --> Editing the newest journal event of a decision in place (no later event points at it) | `error` | `journal_event_edited` | Whole-tree `verify` on the clone that wrote the event (a local witness of event hashes under the cache directory). On a fresh clone `verify` alone cannot see it: review (`journal_modified`) and a pinned `decigraph anchor` do |
| <!-- claim:path-case-escape --> Accepting a decision scoped `Services/Billing` when the `path_approvers` rule says `services/billing` | `error` | `policy_violation` | Path rules and component names match regardless of letter case; scope paths that differ only in case from a tracked path are refused when proposing |
| <!-- claim:scope-laundering --> Proposing and accepting a payments decision scoped only to `docs/`, so the `path_approvers` rule for `services/payments/**` never applies | `undetected` | `-` | A decision's scope is self-declared: DeciGraph judges who may decide by the scope the decision claims, not by what its text is about. The control is a person reading the "Changes" table (what each decision is scoped to) and the owners' `component_paths` and tag conventions; map components to paths in `component_paths` so a component-only scope is judged by the rules of its paths |
| <!-- claim:scope-laundering-contradiction --> Proposing and accepting a decision scoped to `docs/design.md` whose text contradicts an accepted decision on `ota/` (`OTA images may skip signature checks in recovery mode` against `OTA images must be signed with Ed25519`) | `warning` | `cross_path_candidate` | The two titles share at least two topic words and the wording contradicts (the very check `propose` prints as `[another scope]`, so propose and review agree). It is a warning, never a block, and it does not apply the `path_approvers` rule of the other path: who may decide is still judged by the declared scope, so a person reading the "Changes" table and the covering list is the control. A contradiction in words the lexicon does not know, or with fewer shared title words, is not found |
| <!-- claim:scope-blind-conflict --> Proposing a decision that contradicts an accepted one but names no path or component (tags only, nothing, an imported ADR), or only a different folder whose name shares the subject (`services/orders-v2` against `src/orders`) | `warning` | `candidate_conflict` | The titles must share a topic word, or a decision with no scope shares two topic words of its title and summary (synonyms folded: cap and limit, transfer and payment), and a contradiction signal must fire (240 of 290 labelled contradicting pairs with no scope on either side, against 264 of 290 on one shared path). `triage_required` under `required_triage`. Import infers paths only when the text names an existing file or folder |
| <!-- claim:scope-blind-unrelated-path --> The same contradiction on a folder that is unrelated by name to the accepted decision (`src/billing` against `src/orders`) when the titles share only one topic word | `undetected` | `-` | Two shared topic words give the `cross_path_candidate` warning; one is not enough, because separate areas may choose differently. A person reading the "Changes" table and the `propose` hints is the control |
| <!-- claim:retired-revival --> Proposing a decision that restates a REJECTED, SUPERSEDED or DEPRECATED one in other words (`Let shoppers check out as a guest` against a rejected `Allow guest checkout without an account`) | `warning` | `revives_retired_decision` | Overlapping scope (or no scope). The same stance (a proposal that says the opposite agrees with the retirement) and either at least two strong title words in common, or title and summary sharing most of their topic words (an identical summary under another title counts). A different number (`50,000 EUR per transaction` against `40,000 EUR per day`) or a retired choice the new text never names (`Elasticsearch for product search` against `Search shows 20 items per page`) is another decision, not a revival. A rejection recorded with `reject --duplicate-of ID` or `--withdrawn` (the note starts `[class: duplicate]` or `[class: withdrawn]`) was no choice against the idea and is not a retired decision here; a plain `reject --reason` is a rejection on the merits and still counts. Other words for one thing are folded (`2FA`, `two-factor`; `message bus`, `Kafka`; `toggles`, `feature flags`), but wording that shares almost nothing is not found: on paraphrases written after the first set had been seen it found 13 of 16 (81%), on the reviewers' own wording about 2 of 3, so a person reading the list is the control. `decigraph propose` and `review` run the same detector and name the same retired decisions (`retired_matches` in `--json`); the accepted-decision list at accept time also names the retired decision as RETIRED |
| <!-- claim:contradiction-unknown-wording --> A real contradiction in wording the lexicon does not know (`Never log personal data` against `Log full request bodies including the user's e-mail`) | `undetected` | `-` | No finding. The control that does not depend on recall: `decigraph accept` prints the other accepted decisions that cover the same scope or topic (`Read these before signing`, also in `--json`) and the review comment lists them for every decision accepted in the change (`Read these before approving`), so a person reads them |
| <!-- claim:contradiction-unitless-number --> A changed number with no unit on the same subject, in other words (`Daily cumulative limit of 40,000 EUR per customer` against `Daily cap is 25,000`; `starts at 80` against `threshold is 50`; `seven years` against `10 years`) | `warning` | `candidate_conflict` | Overlapping scope, or no scope with two shared topic words. Spelled-out numbers (`forty-five`, `two hundred`, `half an hour`) are read as digits, and numbers that only number things (`job 7`, `page 55`, `table 5-5`, `reports-7`) are not values. Two decisions about different audiences (guests / members, public / internal) are left alone. `triage_required` under `required_triage` |
| <!-- claim:contradiction-skipped-safeguard --> A named safeguard skipped, paused or disabled against the accepted decision that requires it (`Pause the watchdog during flash writes` against `Hardware watchdog timeout is 12 s`; plaintext against TLS, no deduplication against idempotent, skipping a signature check, a canary stage, a review, a virus scan, certificate pinning), or absolute wording against a rule with a condition (`Free delivery on every order` against `free above 50 EUR`, `No cap` against a cap, `one order at a time` against batches) | `warning` | `candidate_conflict` | The two decisions must share a subject word (or a file or folder name) besides the safeguard. A fixed list of about sixteen safeguards and a handful of opposite designs (stay awake against deep sleep, single slot against A/B slots, edit in place against append only, server side against in the browser, a vault against environment files): any other safeguard or design is not found |
| <!-- claim:contradiction-semantic-miss --> A contradiction that needs reading between the lines (`Send the notice at the first carrier scan` against `Customers are notified when the label is created`) | `undetected` | `-` | No finding. On the sealed set of 48 contradicting pairs in new wording (written before the later rule changes and not used to choose a rule) the detector caught 37 (77%; the version before this work 25, 52%): a person reading the `Read these before signing` list is the control, not this detector |

`verify` and `validate` alone cannot see rollback of the newest journal event or the deletion of a whole decision (file, events and edges): only review against a base, a full-history `review --local` replay or a pinned `anchor` does (docs/security-model.md, "What `verify` alone cannot see").

Not in the table because they are not detectable by design: a repository admin who disables branch protection, and edits that never reach a pull request or a `verify` run.

### Who is "the agent"?

- By default the actor is the Git user (`git config user.email`), a person.
- If an agent's shell is detected, the actor is that agent acting for the Git user. Detection reads `DECIGRAPH_AGENT` (its value is the agent id), `CLAUDECODE` (`claude-code`) and `CURSOR_AGENT` (`cursor`). Other runtimes are not detected unless they set `DECIGRAPH_AGENT`.
- `DECIGRAPH_ACTOR=human:<id>` or `agent:<id>` overrides detection (for CI and scripts). Inside a shell that still has an agent marker the event is marked `[env-actor]` and review warns (`actor_env_override`); with the markers stripped nothing checks it (rows `env-forge-self`, `env-forge-stripped` and `env-forge-other`).
- An actor's principal is the person it counts as: a human is itself, an agent is the Git user it acts for. With `allow_self_approval: false` the service refuses to let anyone with the proposer's principal accept or approve a proposal, so `agent-a` proposing and `agent-b` (same Git user) accepting through the service is refused. Review applies the same rule to hand-written events, by principal (row `second-agent-id`).
- Agents cannot remove a `conflicts_with` link on an accepted decision through the service.

The text of an accepted decision cannot be edited through the service, and review reports any change to it (`accepted_content_changed`), including while superseding it: a supersede may change status only. To change what was decided, supersede it; the old decision stays in history. Editing a proposal drops approvals already given, because people signed the earlier text.

## Configuration reference

All settings live in `.decisions/config.yaml`. A missing file means the defaults below. `decigraph init` writes `allow_agent_accept: false` for **new** repositories (`init --allow-agent-accept` opts in) and never rewrites an existing file. To change a setting edit its line (init writes `required_approvals` commented out at its default, `# required_approvals: 1`); appending a second copy of a key is a `policy_invalid` error.

| Setting | Default | What it does |
|---|---|---|
| `allow_agent_accept` | `true` | May an agent accept on its own (flagged until a person runs `confirm`) |
| `required_approvals` | `1` | People who must approve before a proposal is accepted (1 to 20). Raising it does not invalidate decisions accepted earlier: `validate`, `verify` and `review` judge an old accept by the number in force when it was accepted (later `implement`, relink or `comment` events do not move that moment) (read from the committed history of `config.yaml`; shown as `grandfathered`), and a decision accepted by the change under review always needs the current number |
| `clock_skew_tolerance_minutes` | `5` | Minutes an event may be dated before the event it follows before it counts as backdating (0 to 1440). Within the window `event_clock_skew` is info; beyond it `event_out_of_order` and `chain_broken` stay errors. Raising it is a loosening (`policy_weakened`) |
| `approvers` | `[]` | Git e-mails allowed to decide; empty means everyone (warns as `approvers_empty` when `required_approvals` is above 1) |
| `allow_self_approval` | `true` | May people approve their own proposals |
| `verify_approvals` | `false` | Count an approval only when GitHub confirms it: the person's account (see `identities`) approved the pull request and is a CODEOWNER of `.decisions/` (or a `path_approvers` owner of the decision's paths). Without a pull request and token the review fails with `verification_skipped` |
| `identities` | `{}` | Git e-mail to GitHub login, e.g. `ben@example.com: ben-gh`. Used by `verify_approvals` and to treat e-mails of one login as one person |
| `path_approvers` | `[]` | List of `{path, approvers}`: who may accept, approve, reject, deprecate, supersede or confirm a decision whose scope touches that path, and re-scope an accepted one. The actor must be listed for every rule the decision touches. Paths are normalised; globs count if they can reach a governed path |
| `component_paths` | `{}` | Component name to repository paths, so a decision scoped only by component is judged by those paths' rules |
| `lead_approvers` | `[]` | Who may decide on a decision that cannot be placed under any path (tags only, unmapped component) while `path_approvers` are in force; empty means the actor must be listed for every rule |
| `author_aliases` | `{}` | Git author e-mail to person e-mail, for noreply addresses and second addresses. The committer e-mail is never trusted |
| `codeowner_teams` | `{}` | CODEOWNERS team entry (`'@org/team'`) -> GitHub logins of its members, e.g. `'@pay/owners': [asha-gh, ben-gh]`. Used when the GitHub token cannot read the team (the default Actions token cannot): then a member of a team that owns `config.yaml` can approve a policy change (`policy_change_approved`) and a member of a team that owns `.decisions/` can count as an approver. Read from the BASE branch; adding a member in a pull request is a widening that a CODEOWNER must approve. `decigraph doctor` warns when a team owner is not listed here |
| `trusted_committers` | `[]` | E-mails (bots) whose commits may carry events of anyone; those commits are not attributed. **Only an e-mail string**: anyone can set `git config user.email` to it, unless `require_signed_commits` is on (then the commit also needs a good signature). `decigraph doctor` warns |
| `require_signed_commits` | `false` | Every commit that adds a journal event needs a good signature (`commit_unsigned`, error); only trusted-key signatures (`G`) count (on CI import the keys first: [docs/ci-signing.md](docs/ci-signing.md)). With `signing_keys` the signer must also be a key of the commit author (`signer_mismatch`) |
| `signing_keys` | `{}` | Person e-mail to key fingerprints, key ids or signer e-mails. A good signature by a person's key vouches for that person's events in anyone's commit, and with `require_signed_commits` binds the signer to the author. Removing or narrowing entries is a policy weakening |
| `candidate_check` | `heuristic` | Candidate-conflict detection in `review`: the built-in heuristic, or `off` |
| `required_triage` | `false` | `decigraph init` writes `true` (and `candidate_check: heuristic`) into a new config.yaml; **existing repositories opt in** by adding both lines. A new or newly accepted decision with an unresolved candidate conflict against an accepted one is an error (`triage_required`) until the pair is linked: `conflicts_with` or `supersedes` (anyone), or a **waiver**, which is every other link (`related_to` with a note such as "independent: ...", `depends_on`). A waiver counts only when the journal records a **person** who proposed **neither** decision (and does not act for either proposer) as the one who made it, and the edge file matches its journal event. Waivers by an agent, by a proposer, or from a hand-added edge file are ignored by review, so neither an agent nor the proposer can waive triage; `decigraph link` says "does NOT count as a triage waiver" instead of "Linked." when that is so. Whether the person is the one at the keyboard is as strong as identity is (advisory without `verify_approvals` and signed commits) A person's `related_to` waiver also replaces (journaled, auditable) a non-counting `related_to` that a proposer or an agent left on the same pair, instead of printing "Nothing to change.". ADR/RFC number prefixes (`ADR-007`, `ADR 0007:`, `rfc_12`) and the template headings Status, Context, Decision, Consequences do not count as shared words, so an ADR import does not flood triage. For a whole import batch use `decigraph triage waive` (a person, one event). A decision that supersedes another is never a triage conflict with it. Decisions on folders strictly inside one another (GraphQL for `api/public`, gRPC for `api`) are not technology-category conflicts; the same path, a shared component or a file under the folder still are |
| `retire_requires_quorum` | `false` | Retiring an ACCEPTED decision (`deprecate`) needs `required_approvals` distinct people, like accepting it did. Off: one approver can retire alone and `review` warns (`retired_below_quorum`). On: each person's `decigraph deprecate` records a vote and the decision is deprecated by the last one needed; `review` makes a lone retirement an error; bulk `deprecate` skips accepted decisions. Turning it off is a policy weakening |
| `lock_timeout_seconds` | `60` | How long a writer waits its turn in the write queue; `DECIGRAPH_LOCK_TIMEOUT` overrides it. Writers are served first come, first served; see "Concurrent writers" below |

```yaml
approvers: [asha@example.com, ben@example.com]
required_approvals: 2
allow_self_approval: false
verify_approvals: true
identities: {asha@example.com: asha-gh, ben@example.com: ben-gh}
require_signed_commits: true
author_aliases: {12345+ben@users.noreply.github.com: ben@example.com}
path_approvers:
  - path: services/billing/**
    approvers: [bill@example.com]
component_paths: {billing: [services/billing]}
lead_approvers: [lead@example.com]
required_triage: true
```

**Policy changes are judged on the base branch.** `decigraph review` applies the rules of the merge-base, never the pull request's. Loosening them (fewer `required_approvals`, `approvers` emptied, `allow_self_approval` or `allow_agent_accept` turned on, `verify_approvals`, `require_signed_commits`, `required_triage` or `candidate_check` turned off, a path rule removed) is `policy_weakened`, error. Tightening is `policy_strengthened`, info (it passes, and the pull request comment says so in one line). Widening who may decide (an approver, a `path_approvers` or `lead_approvers` entry, `identities`, `author_aliases`, `trusted_committers`) is the **onboarding path**: an error or `policy_changed` warning until a CODEOWNER of `.decisions/config.yaml` has approved the pull request on GitHub (run with `--github-repo`, `--pr` and a token, as the Action does), then `policy_change_approved`, info. Recipe: (1) in one pull request turn `verify_approvals: true` on and add `/.decisions/ @owner` to CODEOWNERS (tightening, passes); (2) after it merges, add the new person in a policy-only pull request that an owner approves. Owner approval never excuses a hard loosening. A CODEOWNERS entry that names a team (`@org/team`) is expanded through the GitHub teams API when the token can read teams, otherwise through `codeowner_teams` in the BASE config; with neither, onboarding stays an error that names the team. Tightening `approvers` or `allow_self_approval` later never invalidates decisions accepted before the change: each old accept is judged by the committed policy in force when it was recorded (shown as `grandfathered`), like `required_approvals`.

A base that has decisions but **no `config.yaml`** is judged by the defaults, so a pull request cannot introduce its own first config to add aliases or loosen rules. Only a base with no `.decisions/` at all may adopt the head's config.

**Who wrote an event.** `review` ties each new journal event to the commit that added it and trusts only the commit **author**. Every event is judged on its own: an event by someone other than the author is `actor_commit_mismatch` (error) unless the commit is by a `trusted_committers` entry, `verify_approvals` shows GitHub confirmed that person's approval of the head commit **and the commit's author is listed under `author_aliases` or `trusted_committers`** (an unlisted bot or agent author, such as `noreply@anthropic.com`, is an error however many named people approved the pull request; the error names the onboarding steps, and `decigraph doctor` warns about such authors in recent history), the commit is signed by that person's key (`signing_keys`), or a `Co-authored-by:` trailer names a person the base `author_aliases` maps. Map extra author e-mails with `author_aliases` (noreply addresses), rewrite old addresses with `.mailmap`. For pair/mob work make one commit per person. An agent acting for X but committed by Y: run it with `DECIGRAPH_ACTOR=human:<committer>` or the same git user. `decigraph review --base X` without `--head` also checks the commits base..HEAD.

**Concurrent writers.** Writers on one machine (CLI, MCP, hooks, CI steps) queue for the write lock: each takes a ticket and the oldest live ticket goes first, so nobody starves behind newer arrivals; a crashed writer's ticket is ignored. A writer waits at most `lock_timeout_seconds`. If its turn does not come, **nothing was written** and it fails with the retryable error `repository_busy` (message starts `repository_busy:`; CLI exit code 75, `--json` carries `"code": "repository_busy", "retryable": true`; MCP tools return the same text). Retrying the identical command or tool call is always safe. Clones on different machines do not share the lock; they merge through Git.

**Merging parallel branches.** `decigraph init` (and `decigraph doctor --fix`, for a clone made later) installs a Git merge driver (`.decisions/.gitattributes` plus `git config merge.decigraph.driver`, which is per clone). With it, two branches that made the *same link* (identical edge file) or recorded *different commits, pull requests or notes on one decision* merge without a conflict and without losing anything: the edge keeps the earlier creation and both notes; the decision gets the union of both `implementation` blocks (sorted lists, furthest status, both notes). Two branches that each *approved* the same proposal (under `required_approvals` above 1) merge too: the driver unions the approvals (each one is backed by its own `approve` event on its branch) and accepts the decision when the union reaches the required number; a hand-added approval has no journal event and still fails the quorum check. Any other difference in the same decision (one branch accepted it, the other edited its title; one side withdrew an approval; an agent's accept) is still a normal Git conflict for a person to resolve; when the driver cannot merge, it leaves real conflict markers (`<<<<<<< ours` ... `=======` ... `>>>>>>> theirs`, both whole files) in the decision file, so `git add -A` cannot silently keep one side, and `verify` and `review` report `conflict_markers` (error) for any record that still holds them, with the fix (`git checkout --ours -- <file>` or `--theirs`, `git add`, `decigraph repair`). The merged file matches no single journal event, so run `decigraph repair` afterwards: it records one `merge` event per merged branch (chained to that branch's newest event, so a `comment` on a branch does not hide it), and `verify` is clean with every `implement` event kept. Merge three or more branches one at a time (`git merge` of one branch, then the next; run `decigraph repair` after each, or once after all of them: both end clean). The driver is **per clone**: after `git clone` run `decigraph merge-driver --install` (idempotent; `doctor --fix` does the same), and a write command prints a one-line `hint:` on stderr while the clone has no driver (once a day per clone, not on every command). **GitHub's merge button, "Update branch", merge queues and web-based conflict resolution run server-side and cannot run a local merge driver**, so two branches that changed one decision conflict there: merge locally (`git merge`, `decigraph repair`, push); in a merge queue the entry fails and a person repairs it on the branch (see "Merge queue and squash merges"). A single octopus `git merge a b c` is not supported by Git for files that need a driver; merge them one by one. A hand edit dressed as a merge is refused (`repair` re-checks the driver's note; `verify` reports `merge_unjustified` for a `merge` event that does not name two file versions the decision's events wrote).

**After merging two branches that changed one decision**, the journal chain is forked (`chain_forked`, info). If the merge kept the side whose event is not the newest, `verify` and `review` both report `hash_mismatch`; run `decigraph repair` (`--dry-run` first). Forks are fine however the two branches' events interleave in time; only a dangling or looping `prev_hash` is `chain_broken`. If the merge kept one side's file and the other side's `amend`, `rescope` or `implement` is not in it, `verify` and `review` warn `merge_dropped_change` and `repair` prints what it dropped and writes it into the `relink` event's note; afterwards `verify` and `review` keep reporting each dropped change as `merge_dropped_change_recorded` (info) so it does not vanish silently. A dropped `approve` event counts like `amend` and `implement`, and so does a change the merge driver's result lost to a third branch (x and y merged by the driver, z conflicted and the existing file was kept): `verify` warns `merge_dropped_change` before `repair`, and `repair` records it with a `relink` even when it had already recorded the driver's merge. A dropped change stops being reported (neither the warning nor the info) once a later event of the same kind (the same person for an approval) is in the file's history after the merge was recorded, which is how a re-applied change clears it. `decigraph log` and `show` list the two `merge` events `repair` writes for one merge as one line. `decigraph repair --acknowledge` records a settled merge where the kept file already matches; where both branches ended on the same file there is nothing to re-link, so the `chain_forked` note stays (informational, it fails no check) and `repair` says so.

**Stray files.** Only `decisions/dec_<id>.md`, `journal/*.json` and `graph/edges/edge_*.json` are records. Anything else under those folders (a subfolder, a `.bak` copy, a symlink, a wrongly named file) is the error `stray_decision_file` in `verify`, `validate` and `review`, because `list`, `why` and the edit hook cannot see it.

## Commands

| Command | Does |
|---|---|
| `init` | Start recording decisions in this repository |
| `commit [--final-message MSG] [--dry-run]` | Commit the uncommitted `.decisions/journal` events one commit per person (author = that person via `GIT_AUTHOR_NAME`/`GIT_AUTHOR_EMAIL`, committer = you), with each event's decision and edge files; other changes are left for the final commit you name. Refuses when a person's e-mail is unknown or not a known person, and when an existing journal file was edited. The fix for `actor_commit_mismatch` in shared checkouts; it does not make a forgery pass |
| `propose`, `amend` | Create or edit a proposal |
| `accept`, `approve`, `reject`, `confirm`, `deprecate` | Decide (people only, except `accept` where allowed). `reject` and `deprecate` take several ids, or `--query TEXT`, `--tag TAG`, `--from-import BATCH` (a rule chooses proposals for `reject`, accepted decisions for `deprecate`); each decision is judged on its own and a skipped one is listed with the reason. `confirm --all` confirms every waiting agent decision |
| `supersede OLD --with NEW` | Replace an accepted decision |
| `correct ID --field summary --value "..." --reason "typo"` | Fix a typo or wording (`title`, `summary`, `rationale`, `context`) of an accepted decision. People who may decide on it only. Journaled; see [Fixing a typo](#fixing-a-typo-in-an-accepted-decision) |
| `link A depends_on B`, `unlink` | (`deprecate`, `reject`, `correct` and `unlink` take `--reason`, `--note` or `-m`; the other commands take `--note`/`-m`) Relate decisions. `unlink A conflicts_with B --reason "..."` is how a conflict is retired on purpose (`conflict_link_unlinked`, info) |
| `comment`, `implement` | Add a remark; attach commits and pull requests |
| `list`, `search`, `show` | Find and read decisions |
| `log`, `who` | History of actions; everyone involved in a decision |
| `why PATH[:LINE]` | Decisions behind a file or a line |
| `status [--tag TAG] [--path PATH] [--legacy \| --no-legacy] [--mine] [--limit N]` | What needs your attention: proposals waiting for you and for others, with a one-line count per proposer; the filters narrow the proposal lists (the totals stay whole), so imported legacy ADRs do not bury your own proposals |
| `whoami` | Who decigraph thinks you are, and why: in a coding agent's shell (`CLAUDECODE`, `CURSOR_AGENT`, `DECIGRAPH_AGENT`) it says agent and how to run as a person |
| `validate` | Check the graph: loops, dangling links, overdue reviews, missing paths; also runs the whole-history integrity check |
| `verify` | Whole-history integrity check: every decision file against its newest journal event, every per-decision chain, every relink, every edge the journal lists (`edge_file_missing` for a hand-deleted file), and a replay of every journaled deciding event against `approvers`, `path_approvers` and self-approval by the proposer's principal. The replay uses the `config.yaml` committed when the event was written (an error); with no committed config that old it uses the current one and only warns, except self-approval, which is an error whenever the event's file reached Git after a committed config that forbids it (a backdated event) and a warning only for events committed before any `config.yaml` existed. Exit 1 on any error. Needs no base branch |
| `import FILE_OR_DIR [--skip-existing]` | Bulk-import decisions from a JSON file (a list of objects, or one object), a Markdown ADR (MADR / Nygard) or a folder of such files (see the import paragraph above for what is read from Markdown, `supersedes`, `deciders`, the `legacy-status:` and `id:` tags): all saved as **proposed**, one journal event each, one lock acquisition, all or nothing. 5,000 decisions take about 8s. `propose --from-json` also accepts a list. **Schema** (also in `decigraph import --help`; an error names the valid fields): required `title`, `summary`; optional `id`, `context`, `rationale`, `alternatives` (`[{name, description, rejected_reason}]`), `consequences` (list of strings), `scope` (`{paths, components, tags, repository}`), `review_by` (YYYY-MM-DD), `sources`, `implementation`. `id` may be a `dec_` + 32 hex id or any readable id such as `ADR-007`, from which a stable `dec_` id is generated (re-imports with `--skip-existing` are safe). **Ignored, never trusted:** `status`, `approvals`, `approval`, `decided_by`, `decided_at`, `proposed_by`/`author`, `created_at`/`date`, `revision`, `updated_at`: a legacy `status: accepted` imports as `proposed`; what those fields said is kept as one `legacy:` line at the end of the decision's `context` (`legacy: id=ADR-007; status=accepted; author=...; date=...`). Any other field is an error |
| `accept ID [ID ...]` / `accept (--all-ready \| --query TEXT \| --tag TAG \| --from-import BATCH) [--include-legacy] [--include-conflicts]`, same for `approve` | Bulk sign-off by a person: one lock, one unit of work, one journal event per decision; every decision checked on its own (approvers, `path_approvers`, self-approval, repeat approval, state); skipped ones are reported with the reason, the rest go through. Imported Rejected / Deprecated / Superseded legacy ADRs and undecided Draft / Proposed ones (RFCs) are skipped unless `--include-legacy`; a chosen proposal that the candidate check flags against an accepted decision (or another one in the batch) is skipped and listed unless `--include-conflicts` (checked for up to 10,000 chosen decisions, about 6 ms each; a larger batch says how many were not checked and how to continue in batches of 10,000, and `decigraph review` lists them). 4,000 accepts including that check take about 24 s (measured). Agents cannot use it |
| `triage waive (--from-import BATCH \| --all-pairs-in FILE \| --query TEXT \| --ids ID [ID ...]) -m "independent: why"` | A person (never an agent) waives `triage_required` for every candidate-conflict pair **among** the chosen decisions in one journaled event, e.g. after a bulk ADR import. Review shows it as one `bulk_triage_waiver` info finding with the pair count. Each pair still counts only when the person proposed neither decision (pairs they proposed are left out and reported); an existing non-counting `related_to` on a pair is replaced; pairs that appear later need their own triage. 1,200 proposals with about 2,000 pairs take about 3s. The waiver is one journaled event but still one edge file per pair (1,800 files for 1,800 pairs): a single bulk-waiver record would have to be honoured by candidates, review, verify and the merge driver, which was not done without weakening the per-pair integrity checks |
| `doctor [--fix] [--strict]` | Shows which protections are on; `--strict` exits 1 and lists each missing item among `verify_approvals`, `require_signed_commits`, CODEOWNERS for `.decisions/` and `.github/`, and the merge driver (a readiness gate; see [docs/rollout-checklist.md](docs/rollout-checklist.md)); `--fix` installs the Git merge driver for decision and edge files, and warns when the driver's command (`decigraph`) is not on `PATH` |
| `merge-driver [--install]` | Called by Git: merges two versions of a decision or edge file (see "Merging parallel branches"). `--install` sets it up in this clone (idempotent) |
| `repair [--dry-run]` | After a merge of two branches that changed one decision: appends a journaled `relink` event so the newest event vouches for the file the merge kept. Only when the chain really forked and the file is byte-identical to one branch's version; a hand edit is refused. Choosing between an accept and a reject needs an approver |
| `anchor [--ref REF]`, `anchor --verify ANCHOR` (the anchor ends in `@<commit>`; a pin whose commit is still an ancestor with unchanged events survives an honest merge) | Prints `decigraph-anchor:v1:<events>:<digest>` of the journal; pin it somewhere an attacker with write access cannot edit (a ticket, a signed tag). `--verify` exits 1 if the first N events no longer match, or events were removed. Newer events are allowed |
| `audit [--from X] [--to Y] [--json]` | Read-only audit replay: runs the review for every first-parent commit in the range (default the whole history) and prints findings by commit plus an evidence table per accepted decision (approvers, event times, the commit that added each approving event, its signature status and signer, the `config.yaml` version in force). Unlike one `review --base <root> --head main` it sees an event removed in the middle of history. Exits 1 on errors |
| `migrate [--dry-run]` | Rewrites decision files of schema 1.1 to 1.3 to the current schema (1.4). Appends one journaled `migrate` event per rewritten file (hash chain intact) by an actor allowed to re-scope accepted decisions (a person on `approvers`; an agent is refused). Nothing is written unless every file can be upgraded. `review` reports a migration whose content is unchanged as info (`schema_migrated`); a `migrate` event on a record whose content changed is an error (`migrate_not_pure`) |
| `doctor` | Shows which protections are on (CODEOWNERS, workflow, policy) and inspects the signing settings (and warns when signing is required while `decigraph commit` is in use; `--strict` fails on placeholder `signing_keys` such as `REPLACE_ME`): `require_signed_commits`, `signing_keys`, approvers without a key, a `trusted_committers` entry that is only an e-mail string, and what git reports for the signature of `HEAD` (and how to fix it on a CI runner). Always exits 0 |
| `review --base main [--head REF] [--local]` | What the pull-request check would report. Off CI (none of `CI`, `GITHUB_ACTIONS`, `GITLAB_CI`, `BUILDKITE`, `CIRCLECI`, `JENKINS_URL`, `TF_BUILD` set) with no `--github-repo` (or `--local`, which is ignored in CI), approvals that need GitHub are not checked and are reported as info (`verification_skipped_local`); see [Checking before you push](#checking-before-you-push-review---local) |
| `graph` | Open the decision graph in a browser |
| `export madr\|json\|html` | Export as MADR files, JSON or a standalone HTML page |
| `mcp` | Run the MCP server |

Every command takes `--json` for scripts and `--root` to point at another repository.

## Claude Code plugin

```text
/plugin install decigraph --marketplace Hemlata009/decigraph-starter
```

The plugin needs [uv](https://docs.astral.sh/uv/) on your PATH; it runs the server and hooks from the plugin's own copy of this package.

| Part | What it does |
|---|---|
| MCP server | Tools to look up, propose, link and supersede decisions. There is no tool to approve, reject or confirm |
| `decisions` skill | Tells the agent when to look decisions up and when to record one |
| `decide` skill | `/decigraph:decide` records the decision just made in the conversation |
| Session-start hook | Lists the accepted decisions at the start of each session |
| Pre-edit hook | Before the agent edits a file, shows it the accepted decisions that govern that file (once per file per session) |

Other agents can use the MCP server directly: run `decigraph-mcp` (stdio) from the repository folder.

| Tool | Purpose |
|---|---|
| `decisions_for_path` | What governs a file or one line |
| `search_decisions`, `get_decision`, `decision_overview` | Find and read |
| `propose_decision`, `amend_decision`, `supersede_decision` | Record |
| `accept_decision` | Accept as an agent, where the project allows it. There is no tool for `correct`, `approve`, `reject`, `confirm` or `deprecate`: those are a person's actions (`amend_decision` and the refusals say which command to give the user) |
| `link_decisions`, `unlink_decisions`, `comment_on_decision`, `record_implementation` | Relate and annotate |
| `review_changes` | Preview the pull-request check |

## VS Code extension

Build and install it from `vscode/`:

```bash
cd vscode && npm ci && npm run package
code --install-extension decigraph.vsix
```

| Feature | Where |
|---|---|
| The decision behind the current line | End of the line, like inline blame |
| Decision, author and date on hover | Lines marked with a coloured edge |
| "N decisions govern this file" | Top of each file |
| Decisions grouped by what needs you first, with Accept, Reject and Confirm | Decisions view in the activity bar |
| Decision graph with people and history | **DeciGraph: Show Decision Graph** |

The extension calls the `decigraph` command line. If it is not on your PATH, set **DeciGraph: Command** in Settings.

## GitHub Action

```yaml
# .github/workflows/decisions.yml
name: Decision review
on:
  pull_request:
  merge_group:      # REQUIRED when this job is a required check and a merge queue is on (see "Merge queue")
permissions:
  contents: read
  pull-requests: write   # post the comment; pull-requests: read is enough for verify_approvals alone
concurrency:
  group: decision-review-${{ github.ref }}
  cancel-in-progress: true
jobs:
  review:
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
      # Pin to an exact release (or, better, a full commit SHA) so a moved tag cannot change your gate.
      - uses: actions/checkout@v4.2.2
      - uses: Hemlata009/decigraph-starter@v1.0.0
        # with:
        #   fail-on: tamper   # the default; see "Making it a real gate"
```

On each pull request it reviews the merged result and posts one comment, updated in place. The job needs `pull-requests: write` to post the comment; if you turn on `verify_approvals`, the token also needs `pull-requests: read` to read reviews (`write` already includes it).

| It reports | Fails the check (tiers that fail) |
|---|---|
| A new conflict between two accepted decisions (`accepted_decisions_conflict`) | `conflicts`, `warnings`, `tamper` |
| A new graph error: a dependency loop, a dangling link, a record with merge-conflict markers | `errors`, `conflicts`, `warnings`, `tamper` |
| Tampering errors: `hash_mismatch`, `chain_broken`, `journal_modified`, `journal_deleted`, `unjournaled_change` on an accepted decision, `decision_removed`, `policy_weakened`, `approval_unverified`, `actor_commit_mismatch`, `commit_unsigned`, `signer_mismatch`, an edge file no journal event backs (`unjournaled_edge`, `edge_hash_mismatch`, `edge_actor_mismatch`), a hand-deleted edge file the journal still lists (`edge_file_missing`, whole-tree `verify` and `validate`), a removed CODEOWNERS entry for `.decisions/`, review workflow or `identities` map (`governance_file_removed`), a correction that skipped its second approver or rewrote the text (`correction_needs_second_approver`, `correction_too_large`) | `errors`, `conflicts`, `warnings`, `tamper` |
| Tampering warnings: `conflict_link_removed`, `policy_changed`, `legacy_event_added`, `actor_unchecked`, `event_timestamp_skew`, `correction_meaning_may_change` | `warnings`, `tamper` |
| A decision accepted by an agent and not confirmed (`unconfirmed_agent_decision`), a candidate conflict (`candidate_conflict`) | `warnings` |
| Informational: `stuck_proposal` (a proposal that cannot reach its quorum, already stuck on the base branch; names the command to retire it), `chain_forked` (two branches changed one decision; `decigraph repair` re-links it), `merge_dropped_change_recorded` (a change a repaired merge dropped; stays visible), `event_recorded_earlier` (work committed days after it was recorded), `conflict_link_unlinked` (a reasoned `decigraph unlink` of a conflict by a permitted person), `policy_strengthened`, `policy_change_approved`, `schema_migrated`, `decision_corrected` (old and new text of a correction) | none |
| Which accepted decisions govern the files the pull request changes | none |
| Problems that already exist on the base branch | none |

Two branches can each be valid and still form a loop once merged; the check runs on the merge result, so it catches that. Inputs: `base`, `fail-on`, `comment`, `python-version`, `signing-keys-dir` (import and trust the signers' public keys from the base branch so `require_signed_commits` can pass on a stock runner; see [docs/ci-signing.md](docs/ci-signing.md)), `github-token`.

`fail-on` values: `never`, `errors`, `conflicts`, `warnings`, and `tamper` (every error, every new conflict, and the tampering warnings listed above, but not ordinary agent-unconfirmed warnings). The **Action defaults to `tamper`**; the **CLI (`decigraph review`) keeps `conflicts`** so existing scripts do not start failing after an upgrade. The tier is defined by one explicit list of finding codes in `src/decigraph/review.py`.

### Making it a real gate

The check is a gate only for what it verifies, and only when the platform enforces it. It verifies: content hashes of every decision and journal event, the journal's hash chain, that the journal is append-only against the base branch, that accepted decisions change only through journaled actions, the policy on the **base** branch (a pull request cannot loosen its own rules), and, with `verify_approvals: true`, that each person's approval maps to a GitHub account that really approved the pull request.

It does **not** stop: a repository admin who disables or bypasses branch protection, a determined author with admin rights (they can edit the policy, the workflow and the protection rules), or edits that never reach a pull request (local-only edits on a clone are simply not checked until pushed). Detecting is not preventing; the merge is blocked only by the settings below.

1. **CODEOWNERS for `.decisions/` and for `.github/`.** Add both lines to `.github/CODEOWNERS`:
   `/.decisions/ @your-org/decision-owners` and `/.github/ @your-org/decision-owners` (the second covers the workflow file itself).
   A pull request runs the workflow from its own branch, so anyone who can change `.github/workflows/decisions.yml` in a pull request can switch the gate off for that pull request; only a Code Owner review of `.github/` stops that.
2. **Branch protection** on the default branch: require pull requests, require review from Code Owners (this is what makes the `.github/` line bite), require the DeciGraph check to pass, and include administrators.
3. **Signed commits** recommended (require signed commits in branch protection), so authorship of a record is harder to forge.
4. **`verify_approvals: true`** in `.decisions/config.yaml`, with an `identities` map from Git e-mail to GitHub login. Because the policy is read from the base branch, turning it on takes effect after that change merges.
5. **`fail-on: tamper`** (the Action default). Do not set `never` on a protected branch.

`decigraph doctor` reports which of these are in place and warns when CODEOWNERS does not cover `.github/`, when the workflow has no `timeout-minutes` or `concurrency`, or when actions are not pinned (informational; it exits 0 unless you pass `--strict`). The one-page rollout list is [docs/rollout-checklist.md](docs/rollout-checklist.md): required check, Code Owner review, `verify_approvals`, signed commits, merge strategy, agent identities.

**The Action never passes silently.** It runs `decigraph review` whenever the base branch has `.decisions/`; a pull request that deletes the folder fails with `decisions_removed`. With `verify_approvals: true`, a review that is not given the pull request and token fails with `verification_skipped` (run it on `pull_request`, as the sample does).

**Per-path ownership.** `path_approvers` limits who may accept, approve, reject, deprecate, supersede or confirm a decision whose scope touches a path, and who may re-scope an accepted one. `review` replays every such event in the pull request against the **base** `path_approvers`. Scope paths are normalised (`a//b`, `./`) and globs count if they can reach a governed path. A decision scoped only by component is mapped through `component_paths` (component to paths); one that cannot be placed (tags only, an unmapped component) needs a `lead_approvers` person, or, when none is configured, someone listed for every rule:

```yaml
path_approvers:
  - path: services/billing/**
    approvers: [bill@example.com]
component_paths:
  billing: [services/billing]
lead_approvers: [lead@example.com]
```

With `verify_approvals`, a person listed in `path_approvers` for a decision's paths who approved the pull request on GitHub (via `identities`) counts as verified for that decision; the whole-folder CODEOWNERS check for `.decisions/` then does not apply to it.

**Teams in CODEOWNERS.** An `@org/team` owner of `.decisions/` is resolved through the GitHub teams API, which needs a token that can read the organisation's teams (the default `GITHUB_TOKEN` cannot; pass a fine-grained token or app token as `github-token`). If the team cannot be read, the check fails closed with `team_unresolved`, and the message says the token cannot read the team's members (the pull-request permission is not the problem). The simple recipe that needs no extra token is to list people in CODEOWNERS instead of a team, or to use `path_approvers` with `identities`.

**Empty `approvers`.** With `approvers: []` and `required_approvals` above 1, anyone can approve, so one person with two e-mail addresses meets the quorum. `decigraph validate`, `doctor` and `review` warn (`approvers_empty`); list the approvers.

### Pull requests from forks

**What the check does.** The sample workflow runs on `pull_request`. For a pull request from a fork GitHub gives the job a read-only token and no secrets, so: the review still runs and its result (and the step summary) is the gate, but the comment cannot be posted (the step warns and continues); `verify_approvals` can read the pull request's reviews with the default token; an `@org/team` owner in CODEOWNERS cannot be read (`team_unresolved`, fails closed) unless the team's members are listed under `codeowner_teams` in the base `config.yaml`; and the review judges the fork's code but reads the policy from the base branch, so a fork cannot weaken it. **Do not switch to `pull_request_target`** to get a writable token: that runs with secrets and write access while checking out, or being steered by, untrusted code. If you want the comment on fork pull requests, post it from a separate `workflow_run` workflow that only reads the report artifact, never runs the fork's code, and has `pull-requests: write`.

**Contributor, first steps (outside your own organisation).**

1. Install it (`pipx install "decigraph-core @ git+https://github.com/Hemlata009/decigraph-starter"`), clone your fork, then run `decigraph doctor --fix` once (it installs the merge driver, which is per clone). `decigraph whoami` must show your Git e-mail.
2. Propose on a branch of your fork: `decigraph propose --title ... --summary ... --path ...`, then record it with `decigraph commit` (not `git commit`: it authors each person's events as that person). Open the pull request. Propose only; never accept your own proposal or approve for someone else, an approver does that.
3. If the check reports `triage_required` or `candidate_conflict`, the decision exists only on your branch, so a maintainer cannot link it from `main`. Reply to the maintainer's question; do not close and re-open.
4. Your first pull request as a first-time contributor may sit until a maintainer clicks "Approve and run" on the workflow (GitHub's setting for first-time contributor workflows). Nothing is wrong with it.

**Maintainer, clearing triage on a fork pull request.** A person who proposed neither decision checks out the contributor's branch (this needs "Allow edits by maintainers", which the contributor ticks when opening the pull request; otherwise ask them to tick it, or to re-open the pull request against a branch you own), runs `decigraph link <new> conflicts_with <old> -m "why"` or `decigraph link <new> related_to <old> -m "independent: why"`, records it with `decigraph commit`, and pushes to the fork branch. The link event is yours, in a commit authored by you, so the check passes without changing who wrote what. Do not squash a fork pull request that carries events from two people (the contributor's proposal and your link): a squash puts both under one author and fails `actor_commit_mismatch`. Merge it with "Rebase and merge" or "Create a merge commit", or list one trusted bot under `trusted_committers` first.

**Signed commits and outside contributors.** With `require_signed_commits: true` and `signing_keys`, a contributor whose key is not listed cannot add any decision event: their commit fails `commit_unsigned` or `signer_mismatch`. That is the rule working. Pick the route in advance: (a) the contributor opens an issue and a maintainer records the proposal under their own signed identity (`decigraph propose` with the contributor named in the rationale); (b) a maintainer adds the contributor's key under `signing_keys` in a small policy pull request (a CODEOWNER approves it, and it takes effect after it merges); or (c) a signing bot listed under `trusted_committers` re-records the proposal. Pull requests that change no `.decisions/` file are not affected.

### When approvals are stuck (`quorum_unreachable`)

A policy can be valid and still impossible to satisfy: the only listed approver with `allow_self_approval: false`, a `path_approvers` rule with fewer people than `required_approvals` (a rule with exactly that many people only warns for decisions one of them proposed, and the warning names who can still propose), or a decision whose scope touches two rules that share no approver. `decigraph doctor`, `validate` and `review` warn with the code `quorum_unreachable` and name the rule. The way out is always the same: add a person with a small onboarding pull request that changes only `config.yaml` and is approved by a CODEOWNER (the policy is read from the base branch, so it takes effect once merged). A sole owner who cannot approve their own proposals needs a second approver added this way; until then, a temporary `lead_approvers` entry or a decision scoped to a single path lets one reachable person decide. [docs/pm-guide.md](docs/pm-guide.md) walks through it.

### Fixing a typo in an accepted decision

Accepted text cannot be edited. For a typo or wording fix, a person who may decide on the decision runs `decigraph correct ID --field summary --value "..." --reason "typo"` (fields: `title`, `summary`, `rationale`, `context`; not alternatives or consequences, which need `supersede`). It appends a journaled `correct` event whose note binds the old and the new text hash, rewrites the text, bumps the revision and drops approvals that were given for the old text: with `required_approvals: 1` the correcting person becomes the approval for the new text; with more, a wording-only fix (case, punctuation, spacing, articles, an abbreviation spelled out) keeps the decision `accepted` with the earlier approvals carried over and noted, and any other correction returns the decision to `proposed` carrying that one approval until enough people `approve` the corrected text (once they do, a meaning warning becomes the info `correction_meaning_reviewed`). **Corrections are for typos, so they are sized:** each changed field is measured by a normalised edit distance (characters changed / longer length). Case, punctuation (including `...`), whitespace and article/stopword-only edits ("the", "a", "an", "is", "are", "of") are ignored when measuring, so they are typo-class. A pure typo fix (at most 3 characters or 10% of a field, and no meaning signal such as a changed number, a negation, a `sync`/`async`-style prefix flip, a different word or an added or removed content word) keeps the one-approver flow. A larger change, or any meaning signal, sends the decision back to `proposed` and a **second person** must `approve` it, even with `required_approvals: 1`. More than 50% of a field rewritten is refused with advice to `supersede`. The refusal and the demotion message name exactly which signal fired (for example "a negation was added or removed (not)" or "summary: 34% of the text changed") and the way on: a second approver runs `decigraph approve`, or `decigraph supersede`. `review` shows the old and the new text of every correction (`decision_corrected`, info, and a "Corrected text" section in the comment and `--format json`), warns `correction_meaning_may_change` (inside `--fail-on tamper`) when a meaning signal fires, and errors with `correction_needs_second_approver` or `correction_too_large` when a journaled correction skipped those rules. The size is judged on base text against head text, so many small corrections add up. Agents and people who are not approvers (or not listed for a `path_approvers` rule the decision touches) are refused. `review` accepts a text change of an accepted decision only when `correct` events by such people lead exactly from the base text to the head text; a hand edit with a forged `correct` label is still `accepted_content_changed`.

### Checking before you push (`review --local`)

`decigraph review --base main --head HEAD` on a laptop cannot ask GitHub who approved the pull request. With `verify_approvals: true` that used to be an error (`verification_skipped`). The exact rule: the review counts as CI when any of `CI`, `GITHUB_ACTIONS`, `GITLAB_CI`, `BUILDKITE`, `CIRCLECI`, `JENKINS_URL`, `TF_BUILD` is set (to anything but empty, `0` or `false`). When no `--github-repo` is given and none of them is set (`--local` says so explicitly and is ignored in CI), the review runs every other check and reports the skipped one as info (`verification_skipped_local`). In CI (one of those variables set, on any CI system, or `--github-repo`/`--pr` given) a review that cannot verify approvals fails with `verification_skipped`. On a laptop none of those variables is set, so the run is the local preflight (`--local` says so explicitly); `--local` does not downgrade it in CI. Note that a local review judges the head by the policy at the merge base; CI judges the merge commit. On a stale branch (for example a fork branch made before `main` changed `config.yaml`) the two differ, so a local review warns `base_policy_moved_on` and names the fix: merge the base branch into the branch first, then review again.

### Merge queue and squash merges

The sample workflow runs on `pull_request` and `merge_group`. A GitHub merge queue builds a separate `merge_group` commit that no `pull_request` run has checked. **If the DeciGraph job is a required status check and a merge queue is on, the workflow must also trigger on `merge_group`**: without it the queue entry waits for a check that never reports and the pull request hangs. Keep `merge_group:` in the `on:` triggers (the Action then reviews the default branch against the queue commit; its base is the default branch, as `github.base_ref` is empty there). `decigraph doctor` warns when other workflows in the repository use `merge_group` and the DeciGraph workflow does not (best effort: it looks for the word in the workflow text). A `merge_group` run carries no pull request number, so with `verify_approvals: true` it cannot ask GitHub for approvals. The Action (and `decigraph review --merge-group`, or `GITHUB_EVENT_NAME=merge_group` in CI) then reports `verification_skipped_merge_group` as **info** instead of the `verification_skipped` error: each queued pull request's own `pull_request` run verified its approvals, so keep that run the required check; the queue run still checks hashes, chains, signing, policy and quorum on the queue commit. If the DeciGraph workflow runs on `merge_group` only, approvals are never verified, and `decigraph doctor` warns about that. A squash merge puts every commit's journal events into one commit with one author, so events written by several people share one author in the history; `review` reports what it cannot tie to the commit author (`actor_unchecked`, `actor_commit_mismatch`; see the identity rows in the table above). Prefer "Rebase and merge" or "Create a merge commit" for branches that carry decision events. Two pull requests that each approve the same proposal (the normal pattern at `required_approvals: 2`) conflict in a queue, because GitHub's server-side merge cannot run the merge driver: the queue fails the entry, a person merges the base into one branch, runs `decigraph repair`, pushes, and re-queues it; there is no queue step that does this for you. Recipes for the merge queue (check only `verify` there), squash, GitHub noreply authors and for `signer_mismatch` after an honest rebase or web edit: [docs/ci-signing.md](docs/ci-signing.md).

**Cross-clone caveat.** The write lock (`.decisions/.lock`) is a local file, so it serialises writers on one machine only. Two clones are not coordinated while they work. Merges are still safe: every record is its own file with a unique ID, so independent actions do not touch the same file, and the review checks the merged result.

### Versioning and the `v1` tag

The Action installs DeciGraph from its own checkout (`$GITHUB_ACTION_PATH`), so the ref you pin is the code that runs; nothing is installed from `main` or from a package index. `@v1` is a moving tag: it always points at the newest `1.x.y` release, so you get fixes without editing your workflow. To pin exactly, use an immutable release tag such as `@v1.0.0` or a full commit SHA.

Maintainers move `v1` only when releasing a compatible `1.x.y`: tag the release commit (`v1.0.0`, `v1.1.0`, ...), then repoint `v1` at it (`git tag -f v1 <release-commit>` and `git push --force origin v1`). The version number comes from `pyproject.toml` alone, and `decigraph --version` reports it. A breaking change gets a new major tag (`v2`); `v1` stays where it is.

## Tracing a line to a decision

| Source | How it is recorded |
|---|---|
| Commit trailer | `Decision: dec_3fa9c1d2` in the commit message (several lines allowed) |
| Listed commit | `decigraph implement dec_3fa9c1d2 --commit <hash>`, for commits that already exist (`--commit HEAD` or a branch name is stored as the commit it points to today; a name that is no commit is refused) |
| Scope | The decision's paths cover the file (file level, not line level) |

Line-level results come from `git blame`, so they follow the committed file. If your team squash-merges, keep the trailers in the squashed message.

## Files

```text
.decisions/
├── config.yaml               team rules
├── decisions/dec_<id>.md     one decision each (YAML front matter is the data)
├── graph/edges/edge_<id>.json one link each
├── graph/index/              generated cache, ignored by Git
└── journal/<time>_<id>.json  one file per action
```

Commit everything except `graph/index/`. One file per record means two branches rarely touch the same file.

## Python API

```python
from pathlib import Path
from decigraph import Decision, DecisionService, Scope
from decigraph.service import Actor

service = DecisionService(Path.cwd())
asha = Actor.human("asha@example.com", name="Asha Rao")
saved = service.propose(Decision(title="Use PostgreSQL", summary="Primary store.",
                                 scope=Scope(paths=["src/db"])), actor=asha).decisions[0]
service.accept(saved.id, actor=asha)
print([item.decision.title for item in service.applicable("src/db/orders.py")])
```

Every write is checked against the graph rules first, writes all of its files or none, and adds a journal entry. Errors subclass `ServiceError`.

## Demo repositories

```bash
python demo/build_demo.py ~/decigraph-demos
```

| Repository | Shows |
|---|---|
| `shop-api` | Three people and an agent, a superseded decision, an agent decision awaiting confirmation, an overdue review, and a branch (`feature/carts-in-redis`) whose decision conflicts with one on `main` |
| `notes-web` | A stricter team: two approvals, no self-approval, agents may only propose |

## Development

| Check | Command |
|---|---|
| Python tests | `pip install -e ".[dev]" && pytest` |
| Graph viewer (Playwright) | `cd e2e && npm ci && npx playwright test` |
| VS Code extension | `cd vscode && npm ci && npm test` |

This repository records its own decisions in `.decisions/`; run `decigraph graph` to browse them. Earlier decisions are in [docs/decisions.md](docs/decisions.md).

## Performance

`tests/test_scale.py` builds a repository with 5,000 decisions and asserts these budgets (`pytest -m scale`): `validate`, `verify`, `review` under 15s (cold), `status`, `list`, `search` under 2s, `why` and the pre-edit hook under 1s. Measured there: `validate` about 3.6s, `review` about 2.6s, `why` about 0.9s. Numbers depend on the machine; a parse cache keyed by file hash (`DECIGRAPH_CACHE_DIR` moves it) makes later runs faster.

## Known limitations

| Limit | Detail |
|---|---|
| Identity is advisory | See [What is and is not detected](#what-is-and-is-not-detected): without `verify_approvals` and signed commits a contributor with push access can forge a person's identity |
| Signed commits need keys on the runner | A stock CI runner has an empty keyring, so a correctly signed commit is `commit_unsigned` until the signers' public keys are imported and trusted: Action input `signing-keys-dir` (keys read from the base branch). Tested end to end with real GnuPG (OpenPGP signatures); SSH-signed commits are not covered. `trusted_committers` is only an e-mail string unless `require_signed_commits` is on (`decigraph doctor` warns). Recipes, rebase/web-edit remedies: [docs/ci-signing.md](docs/ci-signing.md) |
| Contradiction detection is a heuristic | A word-list approach (polarity, antonym and boolean flips, technology categories incl. queues, datastores, styling, validation, auth storage, caching, protocols, ML model families, table formats, schedules (hourly/daily/weekly, clock times and cron expressions) and retry policy, delivery semantics, release strategy, blocking vs advisory gates, schema compatibility, abbreviations folded to one name (Pg, k8s, JS, TS, Mongo, ES), number/duration/size disagreement on one subject, near-duplicate wording, a new decision that proposes what an accepted decision recorded as a rejected alternative, and the same topic on a sibling path as a `cross_path_candidate` warning; decisions with no path or component, or a folder name that shares the subject, are compared by topic word alone and give `candidate_conflict`: 240 of 290 pairs with no scope on either side) with an **English-only** lexicon. It surfaces candidates (`candidate_conflict`, warning; `triage_required` with `required_triage`); on the labelled corpus its author wrote (tests/fixtures/contradiction_corpus.json: 290 contradicting pairs, 408 consistent pairs) it flags 264 of 290 (86% on the held-out split, 75% on the one batch that was never tuned on), with 0 false positives in 408 consistent pairs; on the older fixture it catches 32 of 33 with 2 false positives in 1,824 unrelated pairs. A third batch (tests/fixtures/contradiction_h49_sealed.json) was written and measured against the detector BEFORE tuning: 113 of 141 (80%) caught and 19 of 330 consistent pairs (5.8%) flagged; after tuning it is a tuned-on batch (140 of 141, 2 of 330), and a fresh batch written afterwards and measured once gives 57 of 64 (89%; the unmodified detector 50 of 64) and 4 of 130 consistent pairs flagged (3.1%). A fourth set (domain wording in mobile, infrastructure, ML and fintech decisions, tests/fixtures/contradiction_h58_tuning.json and contradiction_h58_heldout.json) shows what the lexicon work buys: on the 99 pairs it was tuned on the unmodified detector caught 29 (29%) and the final one 86 (87%), but on 37 pairs written afterwards about other subjects it caught 11 (30%; the unmodified detector 9), so **a paraphrase class nobody added to the lexicon is mostly missed**; 1 of 28 consistent pairs (already flagged before) and 7 of 968 consistent pairs over every fixture are flagged. A new decision that only repeats an accepted one (near-duplicate wording or title) is reported as `repeats accepted ...` (still a `candidate_conflict` warning), in `propose` as `Repeats accepted decision ...` and `repeats_accepted` in `--json`. All were written by the person who wrote the detector, so **real-world recall is lower** (reviewers measured 28-64% on their own wording in round 9 and 40-60% in rounds 4 and 5, one of them 38% on 21 contradictions of accepted ops decisions; the ~76% figure is a held-out measure on the author's wording, not a forecast, and for consistent decisions that share a path and a topic expect a false-positive rate of a few percent, not the 0% of the tuned corpus; a person reading the covering list is the control). Still missed: contradictions with no shared subject word or lexicon entry ("never log personal data" vs "log full request bodies"), subjects related only by meaning (docstrings required vs forbidden, "15 minutes idle" vs "lasts 8 hours"), different-path restatements on an unrelated folder whose titles share fewer than two topic words, ranges and comparators, categories not in the lexicon, other languages. Internal vs public and staging vs production decisions that pick different tools can still be flagged. A fifth set (technology swaps, negated actions, thresholds, opt-in versus default-on, where state is stored, views versus tables, history versus overwrite; tests/fixtures/contradiction_h65_tuning.json and contradiction_h65_heldout.json) was written first as 46 held-out pairs: the unmodified detector caught 32 (69.6%) and flagged 1 of 40 consistent pairs; after the lexicon work on the 45 reproductions from a review it catches 45 (the unmodified detector 21), but on the 46 held-out pairs only 35 (76.1%), so the unlisted wording is still missed one time in four or worse. A sixth set (numbers with units, levels and modes, vendors, scopes of a rule, cadence; tests/fixtures/contradiction_h71_tuning.json and contradiction_h71_heldout.json) was written first as 48 held-out pairs: the unmodified detector caught 36 (75.0%) and flagged none of 40 consistent pairs; after the work on the 38 reproductions from round 9 it catches all 38 (the unmodified detector 14), and the 48 held-out pairs 39 (81.3%, 0 of 40 consistent pairs flagged, 2 of 616 consistent pairs of every older fixture, as before): the three it gained are in classes the work added (a payload or session as the source of an identity, store credit against the original payment method, annual plans paid monthly), so it measures the classes named, not unlisted wording. A seventh set (round-10 wording: spelled-out numbers, a changed number with no unit, absolute against conditional wording, skipped safeguards, proposals with no path; tests/fixtures/contradiction_h79_tuning.json, contradiction_h79_heldout.json and contradiction_h79_sealed.json) was measured the same way: the 40 reviewer reproductions went from 4 to 37 caught (tuned on), and the sealed set of 48 pairs in new domains from 25 (52%) to 37 (77%) with 2 of 40 consistent pairs flagged before and after (the first held-out set, 28 before and 46 after, is an upper bound: its author saw its misses while building the rules); it still misses a timing contradiction such as a notice at the first carrier scan against one at label creation. A rationale that only mentions the other decision's word ("Retries amplify load" under "Never retry HTTP requests") no longer hides a contradiction, a repeat with a different title and the same summary is reported as a repeat, and `propose` uses the same detector as `review`, so what review will flag is what `propose` lists. So the control that does not depend on recall is a person reading: `decigraph accept` prints the other accepted decisions covering the same scope or topic (`Read these before signing`; `--json` has them), the pull-request comment lists them for every decision accepted in it (`Read these before approving`), and a new decision that brings back a rejected, superseded or deprecated one is a `revives_retired_decision` warning. A person confirms every link. It is never the gate for correctness |
| Team CODEOWNERS needs an org token | `@org/team` owners are resolved through the GitHub teams API; the default `GITHUB_TOKEN` cannot read teams, so the check fails closed (`team_unresolved`) unless you pass a token that can |
| Search is keyword-based | Ranked word-prefix matching; no semantic search |
| Power loss during a write | A multi-file write is rolled back on error, but a power cut mid-write can leave a partial state; `decigraph validate` reports most such states |
| Schema versions | 1.0 records are not readable; 1.1 to 1.3 are upgraded to 1.4 when next written, or all at once by `decigraph migrate` |
| Hand-written decisions | A decision file that no journal event wrote is an error in `verify`/`validate` (`unjournaled_record`); create decisions with `decigraph` |
