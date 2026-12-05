# DeciGraph for product and engineering managers: a one-page guide

Decisions live in your repository under `.decisions/`, next to the code. People and AI agents propose them, approvers accept them, and a pull-request check refuses changes that edit or hide accepted decisions.

## 1. Install

```bash
pipx install "decigraph-core @ git+https://github.com/Hemlata009/decigraph-starter"
cd your-repo
decigraph init          # creates .decisions/ with a config.yaml to edit
decigraph doctor        # which protections are on; exits 0 (use `doctor --strict` as a readiness gate)
```

## 2. Say who you are

DeciGraph uses your Git e-mail (`git config user.email`) as your identity. Check it with `decigraph whoami`. In `.decisions/config.yaml` list who may approve, and map each e-mail to a GitHub login so approvals can be verified:

```yaml
approvers: [asha@example.com, ben@example.com]
identities:
  asha@example.com: asha-rao
  ben@example.com: ben-okoro
```

Commits that add decision events must be authored by the person the event names. If you commit through a `noreply` address or a web UI, an owner must map it under `author_aliases` first.

## 3. Propose a decision (with the paths it governs)

```bash
decigraph propose --title "Use PostgreSQL for orders" \
  --summary "Orders live in PostgreSQL." \
  --rationale "We need transactions across servers." \
  --path src/orders
```

`--path` matters: it decides which files the decision governs, who must approve it when `path_approvers` is set, and which decisions `decigraph why src/orders/db.py` shows. Commit `.decisions/` with the pull request that needs the decision.

`propose` prints hints, never a block. **Accepted** decisions that repeat or contradict your proposal come first, each with the reason ("duplicate or near-duplicate wording", "different database for the same thing: ..."), also when they govern a different path (marked `[another scope]`) **provided the scopes cannot tell the two apart**: your proposal or the accepted decision names no path or component (tags only, nothing, an imported ADR with no file named), or their folder names share the subject (`services/orders-v2` against `src/orders`), or the titles share at least two topic words. A contradiction on an unrelated folder with only one shared title word is NOT listed (separate areas may choose differently). A proposal with no path or component also gets a note saying so; `--json` has them as `accepted_conflicts`. An accepted decision whose wording or title your proposal merely repeats is called a repeat ("Repeats accepted decision ...", `repeats_accepted` in `--json`): it is already recorded, so comment on it or amend it instead of proposing it again, and supersede it only if the choice changes. Below them come the other decisions that cover the same path and any title that looks like a duplicate. The check is a word heuristic (it knows "Pg", "Postgres" and "PostgreSQL" are one name, but not what a sentence means), so expect noise and real misses: on the repository's own author-written probes it catches about three contradictions in four, and reviewers measured 40-60% on their own domain wording (a conflict phrased in words the rules do not know is not flagged at all, and a proposal in a different folder is only compared when the titles share topic words). Never read a quiet `propose` as "nothing conflicts"; if one of them really conflicts, link it with `decigraph link <yours> conflicts_with <other>` or supersede it.

## 4. Approve

Someone on the `approvers` list (not the proposer, if `allow_self_approval: false`) runs:

```bash
decigraph approve dec_3fa9c1d2 -m "Agreed, see the load test"     # or: decigraph accept
```

With `required_approvals: 2` the decision stays proposed until two different people have approved.

**Many at once.** `decigraph accept ID ID ...` (also `approve`) takes several ids, or chooses them: `--all-ready` (every proposed decision), `--query TEXT`, `--tag TAG`, `--from-import BATCH` (the decisions of an import file or folder). One lock, one unit of work, one journal event per decision (4,000 accepts take about 12 seconds on a laptop-class machine). Every decision is judged on its own by the rules a single `accept` applies (`approvers`, `path_approvers` for its scope, self-approval, your earlier approval, its state); one that fails is **skipped and reported with the reason**, the rest still go through (never all-or-nothing on a policy skip). People only: an agent accepts one decision at a time. Decisions imported with a legacy Rejected / Deprecated / Superseded status, or an undecided Draft / Proposed one (an unfinished RFC is not a decision), are skipped by `--all-ready`, `--query`, `--tag` and `--from-import` unless you add `--include-legacy` (naming one by id always works). A chosen proposal that looks like it contradicts an accepted decision (or another one in the same batch) is also skipped and listed with the other decision's name, so a bulk accept does not sign off contradictions silently; settle the pair (`link ... conflicts_with`, supersede, or a person's `related_to` with "independent: why") or add `--include-conflicts`. RFC headings import with readable ids too (`show RFC-21`). `decigraph review` of thousands of added decisions compares each one in full with the 12 most alike accepted decisions of overlapping scope and says how many pairs it did not compare (`candidate_compare_capped`, info).

Readable ids work wherever an id does: after `import`, `decigraph show ADR-7`, `accept adr-0007`, `link ADR-7 related_to ADR-8` all find the decision (case and leading zeros ignored). The readable id is stored as an `id:ADR-0007` scope tag; two spellings that match different decisions (`ADR-7` and `ADR-0007` both imported) are reported as ambiguous, never guessed.

**Agents.** An AI agent can always propose. Whether it may also accept depends on the file: `decigraph init` writes `allow_agent_accept: false` into a new `config.yaml`, so by default an agent cannot accept and a person decides. With **no** `config.yaml` at all the built-in default is `allow_agent_accept: true` (the agent may accept, and the decision stays flagged until a person runs `decigraph confirm`), so run `decigraph init` or add the file before relying on that. Setting `approvers` also limits an agent: it may accept only while acting for a listed person.

**Raising `required_approvals`, setting `approvers` or turning `allow_self_approval` off later is safe**: decisions accepted before the change stay valid (they are judged by the rules in force when they were accepted, read from the committed history of `config.yaml`, and shown as `grandfathered`); only new accepts need the new rules. This is what lets a single maintainer who bulk-imported and accepted ADRs add a second approver and `allow_self_approval: false`. Set explicit `approvers` early: with none, any e-mail address counts as a person (`decigraph doctor --strict` lists it). Commit dates have a one-second resolution, so an accept recorded in the same second as the commit that raises the number is held to the raised number (it fails closed). If review then reports `accepted_without_quorum` for such a decision, have the missing person run `decigraph approve` on it, or raise the number in a commit made a moment after the accept.

**`verify_approvals: true`.** An approval counts only if that person's GitHub account (mapped under `identities`) also approved the pull request. When `.github/CODEOWNERS` covers `.decisions/`, that account must **also be a CODEOWNER of `.decisions/`**: being listed under `approvers` is not enough, and a product manager who is not in CODEOWNERS gets `approver_not_code_owner` on their approval. Either add the PM to CODEOWNERS for `/.decisions/` (a team entry needs a token that can read teams), or list them in `path_approvers` for every rule that covers the decision's paths (then their own approval replaces the folder-wide CODEOWNER requirement). A local `decigraph review --local` cannot check this: the review comment says "Not checked here: approvals against GitHub reviews" at the top, and CI does the check.

**Who may decide where.** With `path_approvers`, paths and component names are matched regardless of letter case (`Services/Billing` is the rule for `services/billing`), and `propose` refuses a scope path that differs only in case from a tracked path. Widening an accepted decision's scope (`decigraph amend --path`) is a deciding action judged against the wider scope, so whoever does it must be listed for every rule on the new paths. An approval given before the widening is judged by the scope it saw, not by the later one; an approval dropped when a proposal is amended no longer counts.

**Scope laundering (not detected).** A decision's scope is **self-declared** by whoever proposes it. A decision about payments that is scoped to `docs/` is not covered by the `path_approvers` rule for `services/payments/**`, so the people listed there never have to approve it, and no check can tell that the text is really about payments. The control is human review of the "Changes" table in the pull request comment (what each decision is scoped to) plus the `component_paths` and tag conventions the owners keep: map components to paths in `component_paths` so a component-only scope is judged by the rules of its paths, and have a CODEOWNER read the scope of every new decision. DeciGraph does not guess intent from the text.

## 5. Fix a typo in an accepted decision

Accepted text is frozen, so do not edit the file. Use:

For example, the accepted summary was committed as `Orders live in PostgreSLQ.`:

```bash
decigraph correct dec_3fa9c1d2 --field summary --value "Orders live in PostgreSQL." --reason "typo"
```

Fields are `title`, `summary`, `rationale`, `context`. It is journaled, and approvals given for the old wording are re-collected (with one required approval you become the approval; with more, the decision goes back to proposed until the others approve).

Corrections are for typos, so DeciGraph sizes them. A pure typo fix keeps this one-approver flow, and at `required_approvals: 2` or more a wording-only fix (case, punctuation, spacing, articles, small joining words, an abbreviation spelled out such as `val` to `validation`) leaves the decision `accepted`: the earlier approvals are carried to the corrected text with a visible "wording-only" note (the `correct` event is still journaled and hash-chained, and review prints `decision_corrected` with the old and new text); so does a change of case, punctuation, spacing, an article or a small joining word ("the", "a", "is", "of", "in", "on", "at", "to", "for", "with", "by", "from", "and", "or", "but", "as", "that", "this", "it" may be added or removed freely). The message says exactly which signal sent a correction back to proposed (for example "a negation was added or removed (not)") and how to go on: a second approver, or supersede. If the change is bigger than a typo, or looks like it changes the meaning (a number, a "not", "sync" versus "async", a different word), the decision goes back to proposed and a **second approver** must run `decigraph approve` on the corrected text, even when one approval is normally enough. A rewrite of more than half a field is refused: use `decigraph supersede` instead. In the pull request, the review comment shows the old and the new text of every correction under "Corrected text"; read it, because a warning `correction_meaning_may_change` means a person must check that the decision still says what was agreed. Once the corrected text is approved by enough people (at least two, and at least one who did not make the correction) the warning becomes the info `correction_meaning_reviewed`. The demotion message counts honestly ("1 of 2 approvals recorded ... 1 more approval(s) needed"). To change what was decided, use `decigraph supersede` instead.

Who may run it: a **person** (never an agent, and there is no MCP tool for it) who is listed under `approvers` in `.decisions/config.yaml`, and, when the policy has `path_approvers`, who is listed for every rule that covers the decision's scope. It is refused for a decision that is not accepted (use `amend` for a proposal), and the person who proposed it may not correct it if `allow_self_approval` is false. In a pull request, review accepts a changed accepted text only when `correct` events by people allowed to decide lead from the base text to the new text; a plain file edit stays `accepted_content_changed`. A refusal names the rule and the fix: for a decision that is not accepted it points to `decigraph amend`; for an agent or someone not under `approvers` it says to ask a listed person or add them in an onboarding pull request that a CODEOWNER approves; for the proposer under `allow_self_approval: false` it says to ask another approver; a missing `--reason` (also for `reject` and `deprecate`) says `--reason "why" is required`; a rewrite that is too large says to use `decigraph supersede`.

**Replacing a decision through review.** To replace an accepted decision with one that still needs approval, propose the replacement and record the intent first:

```bash
decigraph propose --title "Use PostgreSQL with a read cache for orders" --summary "..." --path src/orders
decigraph link dec_new supersedes dec_old -m "replaces the single-store design"
```

`link ... supersedes` is allowed only from a **proposed** replacement onto an **accepted** decision. It records the link (review does not ask for triage of that pair) but changes nothing else: the old decision stays accepted. It takes effect when the replacement is accepted: after the approvers accept `dec_new`, run `decigraph supersede dec_old --with dec_new` (accepting the replacement prints that exact command), which retires the old decision and keeps the link. Until then both decisions are accepted/proposed side by side and nothing is hidden.

## 6. What fails the check, and why

| You see | Meaning | What to do |
|---|---|---|
| `accepted_content_changed`, `unjournaled_change`, `approval_content_changed` | An accepted decision (or an approved proposal) was edited by hand | Revert the edit; use `correct`, `amend` (proposals) or `supersede` |
| `hash_mismatch`, `chain_broken` (from `verify`) | A file or journal event does not match the journal | After merging two branches, run `decigraph repair` (the Git merge driver, installed by `init` or `decigraph doctor --fix`, merges same-link and implement-record conflicts for you; `repair` then records the merge); otherwise revert |
| `repository_busy` (CLI exit 75) | Another writer held the lock for the whole wait; nothing was written | Run the same command again |
| `status_regression` (error) | A superseded, rejected or deprecated decision is proposed or accepted again (a hand edit, or a merge that kept the older side) | Keep the retired side's file, or record a new decision; `repair` will not record the older status |
| `merge_dropped_change_recorded` (info) | A repaired merge kept one branch's file and dropped another branch's `amend`/`implement` | Re-apply the change with the CLI when it is still wanted |
| `merge_unjustified` | A `merge` journal event does not match the file versions it claims to combine | Re-run `decigraph repair` after a clean merge; never hand-write `merge` events |
| `journal_modified`, `journal_deleted` | An existing journal event was changed or removed | Never edit `.decisions/journal/`; add events through commands |
| `actor_commit_mismatch` | An event names a person who did not author the commit | Commit as yourself; ask an owner to map your alias. In a shared checkout (several people or an agent working side by side) run `decigraph commit` instead of `git commit`: one commit per person, authored by that person, committer you (`--final-message "..."` commits your other changes; `--dry-run` previews). A person whose e-mail is unknown is held back (their events stay uncommitted, the others are committed, and the output names the exact fix: list them in `identities` / `author_aliases` in a reviewed change, or have them commit their own files with `git commit --author`); it refuses outright when nobody is known, and refuses outright under `require_signed_commits` with `signing_keys` (use per-person signed commits, a signing bot under `trusted_committers`, or `--as-me` for your own events). Untracked files outside `.decisions/` are never swept into the final commit (`--path` includes them). It only fixes the attribution mechanics: review still judges each event against its commit author, so a forged event still fails |
| `policy_violation` | Someone not allowed (or not listed for that path) decided | Ask a listed approver. A decision whose paths cross several `path_approvers` rules needs someone listed for every rule (the refusal names them all); for a truly cross-cutting decision scope it by tag only (no path) so a `lead_approvers` person can decide it |
| `policy_weakened`, `policy_changed` | The pull request loosens `config.yaml` | Split it out and have a CODEOWNER approve it. Widening who may decide (more approvers or identities) passes once a CODEOWNER approves (`policy_change_approved`); a true weakening (lower `required_approvals`, a switch turned off) never passes on approval alone, so: a policy-only pull request, CODEOWNER approval, then an administrator merges it with the failing check overridden; later pull requests are judged by the new rules |
| `conflict_link_removed` (error) | A conflict link was deleted by hand | Use `decigraph unlink A conflicts_with B --reason "..."`, or supersede one decision |
| `verification_skipped` | `verify_approvals` is on but no pull request was given (an error in CI) | Run on `pull_request`; locally use `decigraph review --local`. **The rule:** `review` counts as CI when any of `CI`, `GITHUB_ACTIONS`, `GITLAB_CI`, `BUILDKITE`, `CIRCLECI`, `JENKINS_URL`, `TF_BUILD` is set (to anything but empty, `0` or `false`). Without `--github-repo`/`--pr` in CI that is the error `verification_skipped`, on any CI system. Outside CI the same run is a local preflight (info `verification_skipped_local`). `--local` states the preflight on a laptop; in CI it is ignored (CI never downgrades the skip), so a CI-like variable on a machine you use locally means unsetting it |
| `candidate_conflict` (warning), `triage_required` (error with `required_triage`) | A new decision may contradict or repeat an accepted one on an overlapping path (the message says `repeats accepted` when it only restates it, `may conflict with accepted` when it disagrees), or it proposes something an accepted decision recorded as a rejected alternative. Without `required_triage` it is only a warning; with it, the pair **blocks the merge** until it is triaged (there is no "ignore") | If they conflict: `decigraph link A conflicts_with B` or supersede; if independent: `decigraph link A related_to B -m "independent: why"` (a person, not an agent) |
| `cross_path_candidate` (warning, never an error) | Same topic on a non-overlapping path with the opposite choice (titles share two topic words) | Same as above; ignoring it is fine if the two areas really differ |
| `correction_meaning_may_change` (warning; the info `correction_meaning_reviewed` once the quorum approved the new text), `correction_needs_second_approver`, `correction_too_large` | A `correct` may have changed what a decision says, or skipped the second approver / rewrote too much | Read the old and new text in the comment; have a second approver approve it, or supersede the decision |
| `candidate_conflict` (warning), `triage_required` (error with `required_triage`) | A new decision may contradict or repeat an accepted one on an overlapping path (or, since H57, with no path or component, or in a folder whose name shares the subject), or it proposes something an accepted decision recorded as a rejected alternative. Without `required_triage` it is only a warning; with it, the pair **blocks the merge** until it is triaged (there is no "ignore") | If they conflict: `decigraph link A conflicts_with B` or supersede; if independent: `decigraph link A related_to B -m "independent: why"` (a person, not an agent) |
| `cross_path_candidate` (warning, never an error) | Same topic on a non-overlapping, unrelated path with the opposite choice (titles share two topic words) | Same as above; ignoring it is fine if the two areas really differ |
| `correction_meaning_may_change` (warning), `correction_needs_second_approver`, `correction_too_large` | A `correct` may have changed what a decision says, or skipped the second approver / rewrote too much | Read the old and new text in the comment; have a second approver approve it, or supersede the decision |
| `triage_required` | Two decisions on the same code look contradictory and nobody has triaged the pair | Link them `conflicts_with`, supersede one, or have a person who proposed neither run `decigraph link A related_to B -m "independent: why"`. A proposer's or an agent's link is recorded but does **not** count (the command says so); a later link by a person who proposed neither replaces it. After a bulk import, `decigraph triage waive --from-import decisions.json -m "independent: legacy ADRs"` waives all candidate pairs of that batch in one journaled event (people only; pairs you proposed yourself are left for someone else) |
| `unjournaled_edge`, `edge_hash_mismatch`, `edge_actor_mismatch` | A link file under `.decisions/graph/edges/` was added or edited by hand, or names a different person than the journal | Remove it and create the link with `decigraph link` |
| `quorum_unreachable` (warning), `stuck_proposal` (info) | The rules can never gather enough approvals. A proposal this pull request makes stuck is a warning; one that was already stuck on the base branch is one info line (`stuck_proposal`) with the command to retire it (`decigraph reject <id> --reason ...`) instead of a new warning on every pull request | See "When approvals are stuck" below |
| `path_approver_not_listed` | A `path_approvers` rule names someone who is not in `approvers`, so they can never approve (an error in the pull request that adds it, a warning in `doctor` and `validate`) | Add them to `approvers` or remove them from the rule |
| `approver_without_identity` (warning) | `verify_approvals` is on and an approver has no GitHub login under `identities`, so their approval fails `identity_unmapped` at the first approve (also an item in `doctor --strict`) | Add `identities: {<e-mail>: <login>}` |
| `policy_narrows_in_flight` (warning) | A policy pull request narrows who may decide and proposals already waiting can no longer gather their approvals (the message lists them) | Widen the rule again, or retire the proposals before merging |
| `decision_meta_file_changed` | `.decisions/.gitignore` or `.gitattributes` no longer holds what `decigraph init` writes (an ignore rule could hide journal files) | Restore it (`decigraph doctor --fix` for the attributes) |
| `policy_invalid` | `config.yaml` cannot be used, for example a key written twice | Fix the file; a duplicate key is an error, never "last one wins" |
| `journal_event_edited` | `verify` on this clone found an event file that changed after it was written | Restore it from Git; events are append-only |

Run the same check before you push: `decigraph review --base main --head HEAD --local` (locally, approvals that need GitHub are not checked: the comment starts with "Not checked here" and the finding `verification_skipped_local` is info; CI still checks them). `decigraph validate` checks the working tree.


### After a merge

Parallel branches that touch one decision are the normal case; recovery is always the same few steps.

1. Merge one branch at a time (`git merge <branch>`). Do not use an octopus merge of several branches. The Git merge driver (installed by `init` or `decigraph doctor --fix`) merges identical links, `implement` records, and approvals of two branches that each approved one proposal; a `comment` on a branch never gets in the way.
2. If Git reports a conflict in a decision file (a title edited on one side and accepted on the other, say), keep one side's file (`git checkout --ours` or `--theirs <file>`) and `git add` it.
3. Run `decigraph verify`. `hash_mismatch` on a merged decision is expected until the next step.
4. Run `decigraph repair --dry-run`, then `decigraph repair`. It records a journaled `merge` event per merged branch (driver result) or one `relink` event (the file you kept). Choosing between accepted and rejected needs an approver. It refuses a hand edit; use `correct`, `amend` or `supersede` for those.
5. A third branch: repeat steps 1 to 4 after it (or run `repair` once after merging all of them).
6. If the relink dropped a change (an `amend` or `implement` from the branch you did not keep), `repair` prints it, writes it into the relink event, and `verify`/`review` keep it as `merge_dropped_change_recorded` (info). Re-apply it through the CLI when it is still wanted; once a later `amend`/`implement` (or the same person's `approve`) of that kind is in the file the note goes away. A dropped `approve` is reported the same way.
7. Commit `.decisions/journal/` together with the merge (finishing the merge with the repair events staged puts them in the merge commit; `review` attributes events a merge commit adds to that commit, so it no longer reports them as "shallow history"). `repair` also prints `conflict_markers` when a record file still holds `<<<<<<<` lines instead of saying "Nothing to repair", and a `chain_forked` note says the merge was already recorded as settled once `repair` has recorded it.
8. A decision that was superseded, rejected or deprecated never comes back: if you keep the older side's file (the one that still says `accepted` or `proposed`), `verify` and `review` fail with `status_regression`, and `repair` refuses to record it and tells you which side to keep (the one that says superseded, rejected or deprecated), or to propose a new decision. The one exception is two branches that decided one proposal differently (one accepted, one rejected): that stays a choice an approver makes with `repair`.

## 7. When approvals are stuck

`decigraph doctor` warns `quorum_unreachable` when the policy cannot be satisfied, for example:

- **Sole owner.** One approver and `allow_self_approval: false`: nobody else can approve what the owner proposes, and the owner cannot approve their own. Escape: open a small pull request that changes only `.decisions/config.yaml` to add a second approver, and have a CODEOWNER of that file approve it on GitHub. The policy is read from the base branch, so it applies after that merge. In the meantime, a temporary `lead_approvers: [owner@example.com]` entry lets the owner decide decisions that no path rule places; remove it when the second approver is in.
- **Small `path_approvers` pool.** A rule lists fewer people than `required_approvals`. Add approvers to that rule the same way, or lower `required_approvals` in a separate, reviewed change.
- **A decision touching two rules with no common approver.** Narrow its scope to one area, or add a shared approver to both rules.

Everything that adds approvers goes through a pull request approved by a CODEOWNER: it is how the project keeps its owners honest.

**CODEOWNERS with a team.** If `.github/CODEOWNERS` names `@your-org/decision-owners` (a team) rather than people, the check has to ask GitHub who is in that team, and the default `GITHUB_TOKEN` of a workflow cannot read teams. Without a token that can (a fine-grained token or GitHub App token with read access to organisation members, passed to the Action as `github-token`), the check fails closed with `team_unresolved` and the owner approval is not counted. Either supply that token, list the team's members under `codeowner_teams` in `.decisions/config.yaml` (`'@your-org/decision-owners': [login, ...]`, read from the base branch, so add it in an earlier reviewed change), or list the people individually in CODEOWNERS for `/.decisions/`. With `codeowner_teams` a team member's approval onboards an approver (`policy_change_approved`). `decigraph doctor` does not test the token, but warns when a team owner has no `codeowner_teams` entry.

## Importing many decisions at once

`decigraph import decisions.json` (or a folder of `.json` files) proposes every decision in the file as **proposed**; nobody is approved and nothing is accepted by the import. Each item needs at least `title` and `summary`; `id` (a readable one such as `ADR-007` is fine), `scope`, `context`, `rationale`, `alternatives`, `consequences`, `review_by` and `sources` are optional (`decigraph import --help` lists them; an error names the valid fields). A legacy `status: accepted`, approvals, author, date and `deciders` in the input are ignored as facts and kept as a `legacy:` line at the end of `context`; the legacy status is also stored as a filterable `legacy-status:<value>` tag (`decigraph list --tag legacy-status:accepted`), and a readable id as an `id:ADR-0007` tag. **Warning for a legacy ADR import:** a Rejected, Deprecated or Superseded ADR arrives as a plain *proposed* decision like the rest. Do not loop `decigraph accept` over `list --status proposed`: use `decigraph accept --from-import decisions.json` (or `--all-ready`), which skips those and lists them; then `decigraph reject` them with a reason (`list --tag legacy-status:rejected`). `supersedes` (`"ADR-3"` or a list) creates a journaled `supersedes` edge from the imported decision to those (found in the batch or the repository; no status changes, an import only proposes); one that cannot be found is a warning. A folder of **Markdown** ADRs (`decigraph import docs/adr/`, or one `.md` file) is read the same way: MADR and Nygard / adr-tools layouts, `# 3. Title` or `# ADR-0003: Title` headings, Status as front matter, `* Status:` bullet, `Status:` line or `## Status` section, Context / Decision (Decision Outcome) / Consequences / Considered Options sections, Date and Deciders lines, `Supersedes ADR-n` and `Superseded by ADR-n` lines. README files and templates are skipped and listed. ADR numbers and the headings Status/Context/Decision/Consequences do not count as shared words in the conflict check. Review of the pull request lists the first 50 changes and then a count, and says once how many proposals wait for a person. Accept them in batches with `decigraph list --status proposed` and `decigraph accept`.

## Recovering after a merge

See [After a merge](#after-a-merge) above: merge branches one at a time, run `decigraph repair` (use `--dry-run` first), and expect `chain_forked` and `merge_dropped_change_recorded` as lasting information. Install the merge driver in every clone with `decigraph merge-driver --install` (or `decigraph doctor --fix`); write commands print a `hint:` while a clone lacks it. GitHub's merge button cannot run the driver (it merges server-side): use a merge queue with a bot step that runs `decigraph repair`, or merge locally and push. If the driver cannot merge, the decision file keeps conflict markers and `verify`/`review` fail with `conflict_markers` until you resolve it.

## Rolling this out to an organisation

[docs/rollout-checklist.md](rollout-checklist.md) is the one-page checklist (required check, branch protection with Code Owner review, `verify_approvals`, signed commits, merge strategy, agent identities, what stays undetected). `decigraph doctor --strict` exits non-zero until the machine-checkable items are in place.
