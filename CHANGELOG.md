# Changelog

All notable changes to DeciGraph are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html). What counts as a breaking
change is defined in [docs/semver-policy.md](docs/semver-policy.md).

## [Unreleased]

### Added
- Repair, merge and retire: a plain `decigraph repair` after a second merge no longer keeps an accepted file over a person's reject (it asks for `--keep-over-rejection` like the first one); the flag needs 8 or more hex characters after `dec_`; a keep-over-rejection is a `rejection_overridden` warning naming who overruled whose reject; a dropped accept, deprecate or implement is named once in the review comment (`merge_choice_recorded`); the `hash_mismatch` hint mentions rebase; `retired_below_quorum` (warning) when an accepted decision is deprecated by fewer people than `required_approvals`, and the config key `retire_requires_quorum: true` (default off) makes it an error and makes the service collect the people first (each `decigraph deprecate` records a vote).
- `decigraph audit [--from X] [--to Y] [--json]` (read-only): replays the review for every first-parent commit and prints an evidence table per accepted decision (approvers, event times, adding commit, signature status and signer, config.yaml version in force) and findings by commit. A single `review --base <root> --head main --local` compares only the two ends and does not see an event added and removed inside the range; the README, security model and rollout checklist now say so.
- `review` judges a branch's new deciding events by the config on the tip of the base ref as well as by the merge-base's, so an approver removed on the target branch cannot approve on a stale branch.
- `verify` and `validate` also judge each deciding event by the config in force when its journal file first reached Git, so a self-accept dated into an older looser window but committed after a stricter config is an error.
- `event_timestamp_skew` also covers the author date: a committer date set back to the event while the author date is later, an author date more than a day before the parent commit's, and an author date a day or more before the commit date with the events dated to match (a rebase also does this).
- `bulk_action` is also raised for five or more accepts or approves by one person within ten seconds (a loop of single commands), not only in the same second.
- `DECIGRAPH_ACTOR=human:<id>` in a shell that still has an agent marker (`CLAUDECODE`, `CURSOR_AGENT`, `DECIGRAPH_AGENT`) writes `[env-actor]` into the event note; review warns `actor_env_override`, and `decigraph commit` refuses to author such an event as the named person unless `--allow-env-actor` is given. A tripwire: stripping the markers defeats it, and `decigraph commit` is as strong as `git config user.email`.
- Review: `policy_makes_unratifiable` (warning) when a policy change strands existing proposals (exactly N approvers, no self-approval); one `triage_required` item per new decision flagged against three or more same-path decisions, with `decigraph triage waive --around NEW --ids ...`; `cross_path_candidate` warnings past 50 become one summary; a normal quorum of people who each accept or approve the same decisions no longer draws `bulk_action`.
- Contradiction recall on semantic wording (round-10 finding on recall): the one detector that `propose` and `review` share now also reads a number with no unit changed on the same subject (`limit 40,000` / `cap is 25,000`, `starts at 80` / `threshold is 50`; spelled-out numbers such as `forty-five` or `half an hour` are read as digits, and numbers that only number things such as `job 7` or `page 55` are not values), absolute wording against a condition (`free delivery on every order`, `no cap`, `one order at a time`, `next working day only`), a named safeguard skipped, paused or disabled against the decision that requires it (watchdog, signature check, TLS, deduplication, canary stage, review, virus scan, rate limit, certificate pinning, brown-out detector, screening), a few opposite designs (stay awake / deep sleep, single slot / A/B slots, edit in place / append only, server side / in the browser, vault / environment files), a TLS version below the accepted minimum, retry paraphrases (`re-run`, `re-execute`, `resubmit`) and LMDB, RocksDB, LevelDB and DuckDB as datastores. A decision with no path or component is also compared by the words of its title and summary (synonyms folded) and a title that names a safeguard finds the accepted decisions about the same safeguard. On a sealed set of 48 contradicting pairs in new wording (written before the later rule changes and not used to choose a rule) recall rose from 25 to 37 (52% to 77%) with no new false positive on 1,076 consistent pairs of every older fixture; the reviewers' own 40 reproductions went from 4 to 37 (tuned on), and a first held-out set that its author saw while building the rules from 28 to 46 of 48 (an upper bound, not a measurement). Reviewers measured 28-64% on their own wording: a person reading the covering list is still the control.
- `propose` names a decision that is awaiting its second approval (for example one that `correct` sent back to proposed) when the new proposal contradicts it: `contradicts a decision awaiting its second approval` (`awaiting_approval_conflicts` in `--json`). It constrains nothing yet, so `review` does not treat it as accepted.
- Audit: `event_timestamp_skew` now also covers a commit dated earlier than its parent commit (a chain backdated with matching Git dates) and, with `require_signed_commits`, a GnuPG signature made later than the commit's date. Bulk `accept`/`approve` of several decisions marks each event `[bulk: true n=N]`; `verify` reports `bulk_action` (info) and review warns (`bulk_action`, fails `--fail-on warnings`), also for five or more accepts by one person in one second. Review names every commit that changed `config.yaml`, with its author and signature, in the policy finding, and an unsigned one under `require_signed_commits` is `policy_change_unsigned` (error). `decigraph anchor` prints `@<commit>` after the digest, and `anchor --verify` accepts a pin whose commit is still an ancestor with unchanged events (an honest merge of an older branch) and says "history was rewritten" when it is not. `doctor --strict` fails when HEAD is unsigned while signing is required, and when the approval rules are weaker than the committed ones they replaced. `doctor` no longer warns forever about commits made with `decigraph commit --as-me`. Docs say plainly that `verify` alone cannot see rollback or truncation.
- `decigraph accept` shows "Read these before you accept" first when a person is at the terminal (answer `y` to record; `--yes`, `--json` or no terminal print it after, under a heading that says the accept is already recorded) with the other accepted decisions that cover the same path, component or topic (five, then a count, ranked by shared wording so the contradicted one is near the top; retired decisions the text revives are listed first, marked `RETIRED`);
  `--json` has `read_before_signing`; a bulk accept lists them per decision. The review comment gains "Read these before approving" for every decision
  accepted in the change (also in `review --format json` as `covering`). None of it depends on the contradiction word lists, and it is also made when `candidate_check` is off.
- `revives_retired_decision` (warning, replaces `superseded_repeat`): a new decision that brings back a rejected, superseded or deprecated one, by its title or by the
  same topic in other words in an overlapping scope. `propose` says "This revives a retired decision" (`retired_matches` in `--json`).
### Changed (onboarding docs and small fixes)
- Docs: a fork-and-PR workflow for contributors and maintainers (README "Pull requests from forks": first steps, who clears `triage_required` on a fork pull request by pushing a link commit with "Allow edits by maintainers", do not squash a multi-person fork pull request, first-time-contributor workflow approval), and the statement that `require_signed_commits` blocks outside contributors with the routes around it. Merge-queue docs now agree: the sample workflow triggers on `merge_group` (required when the check is required), there is no queue step that runs `repair`, and two pull requests approving one proposal conflict in a queue (repair by hand, re-queue). The `codeowner_teams` bootstrap starts with individual logins in CODEOWNERS. `conflicts_with` is documented as a temporary marker (`accepted_decisions_conflict` stays until one side is superseded or deprecated). The shared-checkout trap moved to the top of the pm-guide; a long `GNUPGHOME` is documented in ci-signing.md; legacy Obsolete and Withdrawn statuses are documented.
- `review` warns `base_policy_moved_on` when a local review of a stale branch applied the merge base's `config.yaml` while the base tip's differs.
- `reject --query --dry-run` no longer asks for `--reason`; `implement --commit HEAD` (or any ref) stores the commit it points to and refuses a name that is no commit; `decigraph commit` takes display names from the oldest git-history name for that e-mail, never from the local `user.name` (which `git_identity` no longer pairs with another person's `GIT_AUTHOR_EMAIL`); `commit` says what "Nothing to commit" checked, and names the first commit of new policy files; the missing-merge-driver hint prints once per clone per day.
### Changed
- A person no longer listed under `approvers` may `reject` or `deprecate` a proposal they made themselves (review accepts it too). One shared domain word with replacement language ("Drop tenant_id index" against "Tenant quotas ...") is no longer a candidate conflict. The refusal for a tag-only decision under `path_approvers` names the tag-only rule (lead_approvers, or a person in every rule).
- Contradiction check, recall and labels (round 9): a rationale that only names the other decision's word ("Retries amplify load" under "Never retry HTTP requests") no longer silences the check (the title and summary decide a side; the rationale counts only when they say nothing about it); numbers with a physical unit (V, mV, Hz, mA, W, kg), level labels (QoS 1, tier 2), business days and clock times are compared across decisions about the same thing even when the sentences are worded differently; new folds and pairs for skipping a named safeguard (RLS, 3-D Secure), shared key against mutual TLS, store credit against the original payment method, SMS and e-mail against e-mail only, cheapest against fastest carrier, split shipments, a payload or the session as the source of an identity, per-IP against per-tenant limits, a reason recorded or not, annual plans paid upfront or monthly, immediate against throttled writes, auto DDL against migrations, shipping carrier, payment provider and e-mail provider categories. A repeat with a different title and the same summary (7 or more content words, 85% alike, same numbers) is `repeats accepted`; same wording with a different number is a conflict, never a repeat. `propose` now runs the very detector `review` runs (replacement language, same-slot choices, rejected alternatives, repeats), so a pair review flags is listed by `propose`, with the same reason. Measured on 48 pairs written before the work: 36 to 39 caught, 0 of 40 consistent pairs flagged; the 38 reproductions from the round-9 reviewers: 14 to 38. Reviewers measured 28-64% on their own wording; a person reading the covering list is the control.
### Changed (PM ergonomics and onboarding docs)
- `deprecate --query` and `reject --query` print the titles they matched; beyond 3 matches they change nothing without `--yes` (or `--dry-run`, which lists and writes nothing), and a script without a terminal exits non-zero with the exact command. `deprecate --tag` and `--from-import` also take proposed and rejected decisions, so legacy Deprecated and Superseded ADRs can be retired as `deprecated` by an approver (one journaled event each; the import itself still accepts nothing).
- `show` and `status` count the approvals a decision sent back by a guarded `correct` really needs (`1 of 2 (needs 1 more)`, not `1 of 1`).
- A triage waiver by the person an agent proposed for says so ("on whose behalf agent:x proposed ..."), and `review` adds to `triage_required` why an existing link between the pair does not count.
- The team-lookup 403 no longer blames the pull-request permission; it says the token cannot read the team's members and names the fixes.
- `doctor --strict` fails on placeholder `signing_keys` values (`REPLACE_ME`, `<fingerprint>`, zeros, one repeated character).
- Docs: pull requests from forks (read-only token, no comment, no team read, why not `pull_request_target`), who does what in a rollout, the shared-checkout trap, recall stated as ~76% held out and 28-64% on reviewers' own wording, and the journal-delete row no longer implies `verify` alone sees every deletion.
- Review carries the propose-time topic hint across paths: a decision on another path whose text contradicts an accepted decision (two shared topic words, polarity included) is a `cross_path_candidate` warning instead of passing silently. A plain repeat on another path stays quiet.
- `revives_retired_decision` also finds a paraphrase: title and summary words are compared (an identical summary under a new title, or most topic words shared), and two shared title words alone no longer fire it. One detector now serves `propose` and `review` (they used to disagree in both directions: a near-identical title was flagged by `propose` only, a paraphrase by `review` only); other words for one thing are folded (2FA / two-factor, message bus / Kafka, toggles / feature flags, Postgres / PostgreSQL), and a different number or a retired choice the new text never names no longer fires it. `reject --duplicate-of ID` and `reject --withdrawn` record the class in the event note (`[class: duplicate]`, `[class: withdrawn]`); such a rejection is not a retired decision for revival, the read-these list or `propose`, while a plain `reject --reason` (merits) still is. `status_regression` is unchanged: a duplicate or withdrawn rejection still cannot be reopened.
- A single `decigraph accept` runs the conflict screen a bulk accept runs (refused until linked, or `--include-conflicts`); bulk skip messages name both decisions (no `<other>` placeholder, balanced backticks), `--json` has `partners` per held decision and the text names the first ten.
- Contradiction recall: the word lists cover technology swaps (thiserror/anyhow, env_logger/tracing, SwiftUI/UIKit, DX12/Vulkan/Metal, AES/3DES ...), skipped or
  disabled safeguards ("skip encryption", "disable MFA", "password only", "retries set to zero", "never rollback"), unlimited and forever as numbers, opt-in versus on by default,
  where state is stored, encryption in transit only, views versus tables and history versus overwrite. Measured on 46 pairs written beforehand: 32 to 35 caught; 21 to 45 of 45 on the reproductions.
- An "opposite choices" reason now names the words that put each decision on its side, and a noun such as "unsafe blocks" no longer reads as blocking.
### Fixed (grandfathering anchor, dropped rejections)
- Grandfathering is anchored at the event that brought a decision to `accepted`, not at the newest event that leaves it
  accepted: `implement`, a relink, `comment` or `link` on an old accepted decision no longer makes `verify`, `validate` and
  `review` fail `accepted_without_quorum` after `required_approvals` is raised (same for `allow_self_approval` and
  `approvers`). An accept in the same second as the commit that tightens the rules is grandfathered (it used to fail closed).
- `decigraph correct`: swapping one joining word for another (`and`/`or`, `in`/`at`, `to`/`from`, `before`/`after`,
  `with`/`without`, `if`/`unless`) is a meaning change (back to `proposed`, a second approver), not a typo.
- A person's `reject` dropped by a merge resolution that kept the other branch's file is `status_regression` (error) and
  `merge_dropped_change` (warning until `repair` records it); `merge_dropped_change` now also covers dropped accept, reject,
  deprecate and supersede events. `repair --acknowledge` refuses to keep a proposed or accepted file over a rejection unless the
  repairer names it with `--keep-over-rejection <id>`.
- A journal event stored under a second file name (same event id) is `journal_duplicate_event` (error) in `verify` and `review`.
- pm-guide and the security model say that a `repair` which decides a status needs an approver (a bot or agent is refused) and
  give the merge-queue path. The README status-resurrect claim now runs the merge repro.
### Fixed (policy history and resurrected rejections)
- A wording-only `decigraph correct` (the decision stays accepted) no longer moves the grandfathering anchor, so it cannot make `verify`, `validate` and
  `review` fail `accepted_without_quorum` after `required_approvals` or `approvers` were tightened. A meaning-changing correction still sends the decision back to `proposed`.
- `verify` and `validate` report a self-approval as an error (not a warning) when its journal file reached Git after a committed config that forbids it, even if the event is dated before the first config.
- `decigraph commit` puts a new `config.yaml`, `.gitattributes` and `.gitignore` in a first commit ahead of the events; `init` says to commit them first.
- A person's `reject` dropped by a merge is `status_regression` whichever of the accept and the reject is newer, and a non-approver's merge commit does not settle it; `verify` sees it without a base. `repair --keep-over-rejection <id>` is recorded, and then `review` passes too; the id needs at least 8 characters. `repair` names the routes that pass for an amend-versus-accept race.
### Added (policy diagnostics)
- `path_approver_not_listed` (error in review of the config pull request, warning in `doctor` and `validate`): a `path_approvers`
  entry for someone who is not in `approvers`. `approver_without_identity` (warning; an item in `doctor --strict`): an approver
  with no `identities` login while `verify_approvals` is on. `policy_narrows_in_flight` (warning): a policy pull request that
  narrows who may decide while proposals already waiting could no longer be approved; the message lists them.
- `stuck_proposal` (info): a proposal the base branch already cannot get approved is one line with the retire command, not a new
  warning on every pull request; a proposal a pull request makes stuck is still a new `quorum_unreachable` warning.
### Changed
- `decigraph commit` with an unknown proposer no longer refuses the whole commit: it commits the known people, holds that
  person's files back and prints the exact fix (`held` in `--json`). With nobody known it still refuses.
- `doctor --strict` in a fresh clone names the merge driver as the one per-clone item (`strict_per_clone` in `--json`) and says
  to run `decigraph doctor --fix` once in each clone; the rollout checklist agrees.
- The GitHub 403 error says what GitHub answered (the permissions it needs) and the workflow permission to set; the
  `approver_not_code_owner` error says who the CODEOWNERS entry lists and how to fix it. The `policy_weakened` message states
  the supported route for a weakening (policy-only pull request, CODEOWNER approval, administrator merge).
### Changed (docs, messages and ergonomics)
- pm-guide section 6 has one row per finding code (the duplicated candidate/triage/cross-path/correction rows are merged), no
  internal ticket ids, and the import advice no longer contradicts itself. It documents that `--path` is repeated per path (two
  paths after one `--path` is now an error that says so), that `verify_approvals` approval is per pull request and not per
  decision (what that means for an agent carrying a person's name), and the rollout checklist step 2 now says what review
  does: tightening is `policy_strengthened` (info, passes, one visible line in the pull request comment), loosening is
  `policy_weakened` (error).
- `decigraph-mcp` without the `[mcp]` extra prints one line with the install command instead of a traceback (new entry point
  `decigraph.mcp_cli`).
- `status` takes `--tag`, `--path`, `--legacy` / `--no-legacy`, `--mine` and `--limit`, and prints a one-line count per proposer.
  `reject` and `deprecate` take several ids and `--query` / `--tag` / `--from-import`. A legacy status of several words
  ("Under discussion") is kept whole in the tag and the skip message. `whoami` says why it reports an agent and how to run as a
  person.
- Bulk `accept` checks conflicts for up to 10,000 chosen decisions (was 1,000; 4,000 accepts take about 24 s with the check);
  beyond that it names the exact way to continue in batches. Skips of one kind are grouped even when the other decision's
  title differs.
- Review shows near-duplicate pairs that one change adds together (at least 5 decisions, at least as many pairs as decisions)
  as ONE item per cluster with the single `decigraph triage waive --ids ...` command (new `--ids`) instead of one error per
  pair. A lone pair or a pair against an older accepted decision is reported as before.

### Changed (H60, H63; AC4, AC7)
- Tightening `allow_self_approval` or `approvers` no longer invalidates decisions accepted earlier: `validate`, `verify` and
  `review` judge an old accept by the committed policy in force when it was recorded (counted as `grandfathered`), like
  `required_approvals`. An event older than every committed config is judged by the defaults (a self-approval there is a
  warning). Decisions accepted by the change under review use the base policy.
- `doctor --strict` lists empty `approvers` as missing; the rollout checklist and the `init` template say why.
- New setting `codeowner_teams` (`'@org/team'` -> GitHub logins, read from the base branch): a team CODEOWNERS entry can now
  approve policy onboarding (`policy_change_approved`) and count for decision approvals when the token cannot read teams;
  otherwise the error names the team. `doctor` warns when a team owner is unresolved.
- Merge queue: a `merge_group` run (Action, `review --merge-group`, or `GITHUB_EVENT_NAME=merge_group` in CI) reports
  `verification_skipped_merge_group` (info) instead of the `verification_skipped` error; `doctor` warns when the queue is the
  only run or does not re-verify approvals. README, checklist and ci-signing.md agree.
- A person's GitHub approval now excuses an event they did not author only when the commit's author is listed under
  `author_aliases` or `trusted_committers`: a bot committing as `noreply@anthropic.com` is `actor_commit_mismatch` even when the
  named people approved the pull request. The error (and `doctor`) give the onboarding steps for agent author addresses.
### Fixed (AC3 / H59, AC5 / H61)
- `status_regression` (error, `verify` and `review`): a decision the journal superseded, rejected or deprecated can no longer
  be `proposed` or `accepted` again, whether by hand or by keeping the older side of a merge conflict. `repair` refuses the
  older status and says which file to keep. A contested accept-versus-reject of one proposal stays a choice for an approver.
- Events a merge commit itself adds (pm-guide step 7: repair events committed with the merge) are now attributed to that
  commit by `review`; the wrong "shallow history" `actor_unchecked` warning is gone.
- `repair` reports `conflict_markers` (and exits 1) instead of "Nothing to repair" when a record file still holds conflict
  markers; the `chain_forked` note says the merge was already recorded once `repair` ran.
- `correct`: at `required_approvals` of 2 or more a wording-only correction (punctuation, case, spacing, articles, small joining
  words, an abbreviation spelled out such as `val` to `validation`) keeps the decision `accepted`; earlier approvals are carried
  to the corrected text with a "wording-only" note, still journaled and hash-chained (`correction_wording_only`, info).
  A meaning-changing correction approved by a second person clears `correction_meaning_may_change` (it becomes the info
  `correction_meaning_reviewed`). The demotion message now says "N of M approvals recorded ... K more needed" and why.
### Changed (H57, AC1)
- Scope blind spot: a contradiction no longer depends on a shared path. A new decision with no path or component (tags only, or
  nothing), an accepted one with none (an imported ADR), or a folder whose name shares the subject with the other decision
  ("services/orders-v2" against "src/orders", title says "order" on both) is compared with ONE shared topic word and every rule of
  an overlapping pair: `candidate_conflict` (`triage_required` under `required_triage`), also at `propose` time as an accepted
  conflict. Two shared topic words on unrelated folders stay the `cross_path_candidate` warning; one is not looked at. False
  positives on the 408 + 330 + 130 consistent pairs are unchanged (0, 2, 3 with no scope; 0, 2, 4 on one path); recall with no
  scope on either side is 240 of 290 (264 of 290 on one path).
- `decigraph import` and `propose --from-json LIST` use the existing files and folders that a decision's text names
  (`src/orders/store.py`, `src/orders/`) as its scope when it has none, say how many, and print a warning listing the imported
  decisions that still have no path or component. `propose` of a scope-less decision prints a note. `accept --all-ready`
  says how many of the accepted decisions have no scope. pm-guide section 3 now says when another-path decisions are listed.
### Changed (H58, AC2)
- Contradiction detection knows more domain wording (mobile, infrastructure, ML, fintech): public vs private exposure, signed vs
  unsigned images, io1/gp3/st1/NVMe volumes, Keychain/Keystore vs SharedPreferences/UserDefaults, consent before analytics vs
  analytics at launch, fixed vs random seed, default vs tuned threshold, test split used once vs tuned on, group vs random split,
  fit on training only vs on all data, a ban on storing card numbers vs storing them encrypted, dual control vs one person,
  token bucket/sliding window, rounding modes, saga vs two-phase commit, WebView vs native, JWT vs static API keys, single vs
  multi availability zone, remote vs in-repository state, offline-first vs online-only, double vs single entry, biometric vs PIN,
  background vs foreground sync, dead-letter vs discard, opt-in vs automatic collection, and about 25 more wording families
  (``src/decigraph/contradiction.py``, "H58"). A negated and an affirmative title that share two words covering two thirds of the
  shorter one now also read as opposite polarity.
- Measured (fixtures ``contradiction_h58_tuning.json`` and ``contradiction_h58_heldout.json``): tuned-on pairs 29 of 99 (29%, unmodified
  detector) to 86 of 99 (87%); never-tuned pairs written afterwards 9 of 37 to 11 of 37 (30%). 7 of 968 consistent pairs flagged over every
  fixture (0 of the 408 older negatives). The lexicon fixes the classes it names and generalises hardly at all: real recall is lower.
- A new decision that only repeats an ACCEPTED decision (near-duplicate wording or title) is reported as `repeats accepted '...'` in
  review (`candidate_conflict`, still a warning, `triage_required` with `required_triage`), as `Repeats accepted decision ...` in `propose`
  and as `repeats_accepted` in `propose --json`; contradictions still say `may conflict with accepted`.
### Changed (H62 AC6, H64 AC8)
- Bulk `accept` is linear: one journal listing per batch (4,000 accepts in about 12 s, was 131 s); `review` of 3,800 added
  accepted decisions takes about 25 s (was 137 s): path and title look-ups are cached, each new decision is compared in
  full with the 12 most alike accepted decisions of overlapping scope (`candidate_compare_capped`, info, counts the rest),
  and overlap is summarised per component above 300 changed decisions.
- Bulk `accept` skips imported Draft / Proposed / Under discussion ADRs and RFCs (`--include-legacy`), skips and lists
  proposals the candidate check flags against an accepted decision (`--include-conflicts`; up to 1,000 chosen), and
  `RFC N:` headings get readable ids (`show RFC-21`). `review` prints per-code totals when problems exceed the table.
- `doctor --strict` also needs CODEOWNERS for `.github/`; the version line says "regular install" unless it really is an
  editable one; a path rule with exactly `required_approvals` people warns `quorum_unreachable` at policy level when
  self-approval is off; a `quorum_unreachable` on a decision added by the pull request is "introduced here"; the local
  review "Not checked here" note comes first; `actor_commit_mismatch` labels each event with its own action; `init` writes
  `required_approvals` commented out at its default; "Nothing was approved." (typo); the no-op waiver `link` message no
  longer tells the proposer to unlink and relink; rollout checklist and pm-guide wording corrected.

### Changed (H54, AB7)
- CI detection: `decigraph review` counts as CI when any of `CI`, `GITHUB_ACTIONS`, `GITLAB_CI`, `BUILDKITE`, `CIRCLECI`,
  `JENKINS_URL`, `TF_BUILD` is set; without pull-request information `verification_skipped` is then an error on any CI
  system (it was only GITHUB_ACTIONS). Outside CI the run stays a local preflight; `--local` now really forces it.
- `decigraph link A supersedes B` is allowed for a PROPOSED replacement onto an ACCEPTED decision (records the intent; review
  asks no triage for the pair). Accepting the replacement prints `decigraph supersede B --with A`, which retires B.
- `decigraph init` writes `approvers`, `allow_self_approval` and `candidate_check` commented out (same behaviour), so adding
  them later no longer makes a duplicate key.
- `correct` also ignores added or removed in/on/at/to/for/with/by/from/and/or/but/as/that/this/it.
- `quorum_unreachable` for a path rule with exactly `required_approvals` approvers (and `allow_self_approval: false`) now warns
  only for proposed decisions one of those people proposed, and names who can still propose.
- `accepted_scope_overlap` info lines collapse beyond 10 per folder ("and N more"); `approvers_empty` is "Introduced here:
  no" when the base has the same config.
- Messages: `repair` names what the merge combined (approvals, implementation records, or both) and prints no "Recorded 0"
  after a refusal; the case-mismatch error names the full tracked path; a missing `--reason` is `--reason "why" is
  required`; the triage text says the pair blocks the merge (no "ignore this"); an unparsable accepted decision file is
  reported as unreadable with the parse error (code `decision_removed`), not "deleted"; `chain_forked` shows once per
  decision and says how to settle it; a no-op `link` says who made the link and whether it counts.
- Docs: pm-guide `correct` example is a true typo (tested by running it), scope laundering documented as undetected (claim
  `scope-laundering`), supersede-through-review flow.

### Added
- Merge family (H48): `merge_dropped_change` now covers a third branch lost after the driver merged two (also when
  repaired after each merge, and before `repair` from the driver's local note), dropped `approve` events, and clears once
  the change is re-applied by a later event of the same kind; `decigraph merge-driver --install` (idempotent) and a
  one-line hint from write commands in a clone without the driver; the driver leaves real conflict markers when it cannot
  merge and `verify`/`review` report `conflict_markers` (error) for any record still holding them; `log`/`show` list a
  merge's two events as one line; README and pm-guide document that GitHub's merge button cannot run the driver.
- Bulk accept/approve and ADR import ergonomics (H50, H51). `decigraph accept|approve ID [ID ...]` and `--all-ready`,
  `--query TEXT`, `--tag T`, `--from-import BATCH` sign off many proposals in one lock and one unit of work (one journal
  event per decision; 700 accepts take a few seconds, was 3m25s serial). Each decision is judged on its own
  (`approvers`, `path_approvers`, self-approval, repeat approval, state); skipped ones are reported with the reason and
  never block the rest. People only. Import keeps a legacy status as a `legacy-status:<value>` tag (`list --tag
  legacy-status:rejected`), bulk accept skips Rejected/Deprecated/Superseded legacy ADRs unless `--include-legacy`,
  `supersedes` and `deciders` are accepted (supersedes becomes a journaled edge), and readable ids (`ADR-7`,
  `adr-0007`) resolve everywhere through an `id:` tag, ambiguity reported. `decigraph import` reads Markdown ADRs
  (MADR 2/3, Nygard / adr-tools; a file or a folder) into the same records. `triage waive` for 1,200 proposals and ~2,000
  pairs takes about 3s (was ~20s): candidate checks use an index instead of all pairs, the journal is read once, files
  are written in one bulk unit of work. It is still one edge file per pair.
- H52: `decigraph commit` refuses under `require_signed_commits` with `signing_keys` (its per-person commits are signed by
  the committer, so review judges them `signer_mismatch`), explains the supported routes (each person signs their own
  commits; a signing bot under `trusted_committers`), and offers `--as-me` for events that all belong to you. `doctor`
  warns when signing is required and the helper is in use. The final commit no longer sweeps in untracked files outside
  `.decisions/` (they are listed as left alone; `--path` names files to include), and author names come from git history.
- H53: whole-tree `verify` / `validate` report `edge_file_missing` (a journaled edge whose file was deleted by hand) and
  replay every journaled deciding event against `approvers`, `path_approvers` and self-approval by principal (a second
  agent id of the proposer), using the committed `config.yaml` of the event's day (error) or the current one (warning;
  self-approval stays an error). `review` reports `governance_file_removed` (error) when a pull request removes the
  CODEOWNERS entry for `.decisions/`, the workflow that runs `decigraph review`, or the `identities` map.
- Contradiction recall and propose-time hints (H49, round 6): schedules now compare clock times ("03:30" vs "02:00",
  "at 4am") and cron expressions; new folds and lexicon entries for delivery semantics, release strategy (rolling, blue-green,
  all-at-once), tests offline vs live network, docs in the repo vs a wiki, append-only vs editable audit rows, maker-checker vs
  auto-approve, blocking vs advisory gates ("regardless of", "warnings only", "block merges"), backward-compatible vs unrestricted
  schemas, opaque session ids vs JWT, TanStack Query as the only data layer, Wouter / React Hook Form / vanilla-extract, and
  abbreviations folded to one name (Pg, Postgres, PostgreSQL, k8s, JS, TS, Mongo, ES). False positives fixed: different objects with
  one swapped noun ("retry webhooks 3 times" vs "retry refunds 5 times"), technologies named in passing ("the Tailwind config",
  "Dagster experiments", "Spark in notebooks"), different tiers (downsampled vs full-resolution retention), different parts
  (frontend vs backend, unit vs integration, staff vs customer), build artifacts and telemetry as residency data, and numbered
  templates ("Decision 14:", "Standard 12 -", "Policy 3.1:"). `decigraph propose` lists ACCEPTED decisions that repeat or contradict the
  proposal FIRST, with the reason, also when they sit in another scope (`accepted_conflicts` in `--json`); an accepted contradiction is
  no longer pushed out of the capped list by proposed ones. Near-duplicate titles fold technology spellings. Cross-path candidates also
  match a title that differs only in its technology. Measured on `tests/fixtures/contradiction_h49_sealed.json` (written by the same
  author as the detector): BEFORE any change 113 of 141 contradicting pairs (80.1%) and 19 of 330 consistent pairs flagged (5.8%); after
  tuning on it 140 of 141 and 2 of 330 (so no longer held out); a fresh batch written afterwards and measured once: 57 of 64 (89.1%,
  unmodified detector 50 of 64) and 4 of 130 consistent pairs flagged (3.1%). Pooled with the older corpus: 6 of 868 consistent pairs
  flagged (0.7%). Real-world recall is lower and the false-positive rate on consistent same-path pairs is a few percent.
- Contradiction detection (H40): about 35 new lexicon categories and rule-based negation handling (TLS library, libc, argument parser, async runtime, tuner, markup, docs generator, error format, snapshot semantics, region, CI service, purpose clauses, "without", "remove retries", counts and schedules as numbers), ADR boilerplate ignored, three round-5 false positives fixed. On the author-written corpus (290 contradicting, 408 consistent pairs) 264 of 290 are flagged with 0 false positives; the one never-tuned batch scores 75%, so expect 50-75% on real decisions.
- `decigraph commit [--final-message MSG] [--dry-run]` (H47): commits uncommitted journal events one commit per person
  (author set from the event's person via `GIT_AUTHOR_NAME`/`GIT_AUTHOR_EMAIL`, committer stays you), refusing when a
  person's e-mail cannot be determined or is not a known person; non-decision changes wait for a final commit you
  name. Documented in the README and pm-guide as the fix for `actor_commit_mismatch` in shared checkouts; it fixes
  attribution mechanics only and review still judges each event against its commit author.
- `decigraph doctor` reports whether the merge driver's command resolves on `PATH` (`merge_driver_command` in JSON) and
  warns how to fix it (H46).
- `deprecate`, `reject`, `correct` and `unlink` accept `--note` as an alias of `--reason` (and `-m`) (H46).

### Fixed
- `whoami` (and every command's identity) honours `GIT_AUTHOR_EMAIL`/`GIT_COMMITTER_EMAIL` (and the name variables)
  before `git config`, as git does (H46).
- `actor_commit_mismatch` no longer prints the event count after each person's name (the stray "6") (H46).
- A refusal under `path_approvers` for a decision that crosses several rules names every blocking rule and points at
  the tag-only / `lead_approvers` route (H46).
### Fixed
- Merge/repair family (H38). `repair` treats hashless events (`comment`) as pass-through at a fork tip, so two branches that
  each `implement` and `comment` merge and repair cleanly (was `hash_mismatch` plus a "changed by hand" refusal). A third
  or later branch merged after repairing the first two no longer yields `merge_unjustified`: a `merge` event may build on an
  earlier justified merge, and the driver's note tracks N-way merges (also merging all branches before one repair). The merge
  driver unions approvals of two branches that each approved one proposal (accepted when the union reaches
  `required_approvals`; a withdrawn approval or an agent accept still conflicts). A change dropped by a repaired merge stays
  visible: the `relink` note lists it and `verify`/`review` report `merge_dropped_change_recorded` (info).

### Changed
- `decigraph status` is linear (H39): it compared Decision objects with list membership (about 13.5M model
  equality calls at 5,000 proposals, 15-40 s) and now works on ids (about 1.2 s at 5,000 proposals). "Waiting for
  your approval" lists only proposals you could approve now: never your own, and none that `approvers`,
  `path_approvers`, the agent rules or an earlier sign-off of yours rule out. When a proposal's scope is broad,
  the "already covering the same scope" list (capped at 8, then "and N more") ranks decisions that govern the same
  scope before ones merely nested inside it.
- Wave 10 AA4/AA5 (H41, H42, H43): a person's `related_to` waiver now replaces a non-counting edge (proposer's or agent's)
  on the same pair instead of printing "Nothing to change." (journaled; the event note says what it replaced). ADR/RFC
  number prefixes and the Status/Context/Decision/Consequences template headings no longer count as shared words, so a
  bulk ADR import stops flooding `triage_required`. New `decigraph triage waive (--from-import BATCH | --all-pairs-in FILE |
  --query TEXT) -m reason`: one journaled, human-only bulk waiver event for the candidate pairs among the chosen decisions,
  shown by review as one `bulk_triage_waiver` info finding with a count (`bulk_triage_waiver_not_counted` warning if an agent
  wrote it); it binds those pairs only. `decigraph import` now truly ignores `status`/approvals (a legacy `status: accepted`
  imports as proposed, original author/date kept in a `legacy:` line of `context`), accepts readable ids (`ADR-007`, a stable
  `dec_` id is generated), documents the schema in `--help` and the README, and its errors list the valid fields.
  `decigraph correct` treats case, punctuation/ellipsis, whitespace and article/stopword-only edits as typo-class;
  numbers, negations, replaced words and added or removed content words still send the decision back to `proposed`, and
  the message names the signal and the way on (second approver or supersede).
- `decigraph correct` is sized (H24). A pure typo fix keeps the one-approver flow. A larger change (over 10% of a
  field and more than 3 characters) or a meaning signal (changed number, negation, `sync`/`async`-style prefix flip,
  a different word, more than two words added or removed) sends the decision back to `proposed` so a second person
  must approve it, even with `required_approvals: 1`; rewriting over 50% of a field is refused with advice to
  `supersede`. `review` shows old and new text of every correction (`decision_corrected`, a "Corrected text" section,
  `corrections` in JSON), warns `correction_meaning_may_change` (part of `--fail-on tamper`) and errors with
  `correction_needs_second_approver` / `correction_too_large` when a journaled correction skipped those rules.
- Triage waivers (H25, breaking for repositories that waived their own pairs): with `required_triage` every link other
  than `conflicts_with` and `supersedes` (`related_to` with a note, `depends_on`) counts only when the creating journal
  event records a human who proposed neither decision (nor acts for either proposer). `decigraph link` and the MCP
  `link_decisions` tool report `waiver_not_counted`, and the CLI prints "Link recorded, but it does NOT count as a
  triage waiver" instead of "Linked.".
- Edge files are journaled records (H26): review (new or changed edge files), `verify` and `validate` (all edges)
  report `unjournaled_edge`, `edge_hash_mismatch` and `edge_actor_mismatch` as errors, and such an edge never settles
  triage.

### Fixed
- Silent surfaces (H44, H45): `review` reports `decision_meta_file_changed` (error) when `.decisions/.gitignore` or
  `.gitattributes` no longer holds the rules `decigraph init` writes; `verify` and `doctor` report ignore rules that
  would hide journal, decision or edge files. A key written twice in `config.yaml` is a config error
  (`policy_invalid`, "cannot be used"), no longer last-wins; `verify` now reports an unusable config instead of
  silently using defaults. Editing the newest journal event of a decision in place is caught by `verify` on the clone
  that wrote it (`journal_event_edited`, a local witness of event hashes; a fresh clone relies on review and
  `anchor`). `path_approvers`, `component_paths` and component names match regardless of letter case, and `propose`
  / `amend` refuse a scope path that differs only in case from a tracked path.
- Review judged an old approve event against the decision's final scope, so widening the scope after a valid
  approval turned the pull request permanently red (H46). An approval is now judged by the scope it saw; the widening
  itself is a `rescope` judged against the wider scope, and approvals dropped by amending a proposal are not replayed.
- Two commits of `config.yaml` in the same second no longer resolve to the older `required_approvals`.
- `correct` refusals (not accepted, agent, not an approver, self-approval, missing reason) name the fix.
- The local review comment starts with "Not checked here" when `verify_approvals` could not be checked.
- docs/security-model.md says what real-key signing is tested (GnuPG) and what is not (SSH, web-flow); docs/pm-guide.md
  corrected on CODEOWNER need under `verify_approvals`, the agent-accept default without `config.yaml`, batch accept
  and the same-second `required_approvals` raise.

### Added
- Born-accepted forgery (H23): `review` and `verify` now run the quorum cross-check that only `validate` used to run. A
  decision file written already `accepted` with forged approvals and a hand-edited propose event (correct hashes) is
  `accepted_without_quorum` (approvals not backed by journalled approve/accept events by listed approvers, a proposer
  approving themselves when `allow_self_approval` is false, an agent accept the policy bans) and
  `decision_born_accepted` (a decision's creating event already leaves it accepted; only a `supersede` replacing
  another decision may do that).
- Grandfathering (H32): raising `required_approvals` no longer fails old accepted decisions in `validate`/`verify`/`review`;
  they are judged by the number in force when accepted, read from the committed history of `config.yaml`
  (`grandfathered` in the `validate` quorum summary). Decisions accepted by the change under review use the current number.
- Clock skew (H31): new `clock_skew_tolerance_minutes` policy setting (default 5). An event dated up to that many
  minutes before the event it follows is info (`event_clock_skew`); beyond it `event_out_of_order` / `chain_broken` remain errors.
- Signed commits on CI (Z4, H27/H28/H36): `decigraph doctor` inspects `require_signed_commits`, `signing_keys`,
  approvers without a key, `trusted_committers` (warned as only an e-mail string unless signing is required) and
  what git reports for the signature of `HEAD` with the fix for `E`/`U`/`N`. New Action input `signing-keys-dir` and
  `scripts/import-signing-keys.sh` import and trust the public keys of the base branch on a stock runner; tested end to
  end with real GnuPG. `signer_mismatch` now gives next steps. New `docs/ci-signing.md`: CI recipe, honest rebase and
  GitHub web-flow re-sign remedy, `merge_group`, squash and noreply-author recipes.
- Messages and docs (Z9, H37): `unlink` of a conflict between accepted decisions prints what review will say;
  `repair --acknowledge` says that `chain_forked` stays (and why) or that every fork is settled; hand-edit errors name
  `decigraph correct`, `supersede`, `amend` and say `repair` is for merges only; a path plus an unmapped component under
  `path_approvers` gets an accurate refusal; the review "By" column lists every actor (or says no event explains the
  change); `actor_unchecked` for an actor with no person no longer tells you to fetch history; pm-guide covers
  CODEOWNERS teams (token) and who may `correct`. MCP deliberately has no `correct_decision` tool (a person's action).
- Contradiction recall (H29): a new proposal that picks something an accepted decision recorded under `alternatives` is
  a candidate ("it proposes 'neural net', which accepted '...' recorded as a rejected alternative (reason)"); retry
  immediately vs backoff, never-retry vs retry, in-memory vs persisted, daily/weekly/hourly schedules, decimal vs integer
  cents, full refresh vs incremental, SWR vs plain fetch, hand-written vs library validation, ML model families, table
  formats (Parquet/Delta/Iceberg), vector stores, experiment trackers, password hashing, blue-green vs canary, UTC vs local
  time; two titles that restate each other are reported as such. New `cross_path_candidate` warning (never
  `triage_required`) for accepted decisions on NON-overlapping paths whose titles share two topic words and take opposite
  choices. Measured on `tests/fixtures/contradiction_corpus.json` (75 contradicting, 300 consistent pairs, written by the
  detector's author): held-out recall 33/37, dev 35/38, 0 false positives in 300 consistent pairs; real-world recall is lower.
- Fixed false positives: a negation inside a condition or relative clause ("a lease that is not renewed"), `NOT NULL`,
  "never store money as floats" next to "money stored as integer cents", sentences that share a verb but have other objects
  ("do not cache checkout pages" / "cache product pages"), a different quantity of a different thing ("heartbeat every 10
  seconds" vs "leases expire after 30 seconds", cache TTL for pages vs assets). Cost: "never log personal data" vs "log full
  request bodies" (a lucky catch before) is no longer reported; `tests/test_contradiction_h9.py` lists it in KNOWN_MISSES.
- `decigraph import FILE_OR_DIR`: bulk importer (a list of decisions, or a folder of JSON files), proposed only, one
  journal event each, one lock acquisition, all or nothing, `--skip-existing`; `propose --from-json` accepts a list.
  Review of a change adding thousands of decisions groups the `awaiting_decision` and `actor_unchecked` info findings
  into one finding with a count (`count` in `--json`), and `validate`/`status` print at most 10 lines per code.
  5,000 added decisions: review about 5s (was over 100s), `repair --dry-run` about 2s (was 55s), import about 8s.
- Fair write lock: writers queue by ticket (`.decisions/graph/index/queue/`, git-ignored) and are served in arrival
  order; dead or stale tickets are ignored. Documented retry contract: `RepositoryBusy` message starts with
  `repository_busy:`, CLI exit code 75, `--json` has `code` and `retryable`; nothing is written, so a retry is safe.
- `decigraph merge-driver` (Git merge driver) installed by `init` and `doctor --fix`: identical-id edge files and
  decision files that differ only in `implementation` merge without conflict (union of implement records);
  `decigraph repair` then records two `merge` journal events and `verify` is clean. New `merge_unjustified` error.
- Authorship (breaking for squash/pair workflows): `review` judges every new journal event on its own. An event by a
  person other than the commit author is an `actor_commit_mismatch` error, even when all people are mapped, unless the
  commit is by a `trusted_committers` entry, `verify_approvals` confirmed that person's GitHub approval, or the commit is
  signed by that person's key. New `signing_keys` policy setting and `signer_mismatch` error; `Co-authored-by:` trailers
  vouch only for people named in `author_aliases`; a new schema-1.0 event that is the newest of its decision is an error;
  `review --base X` without `--head` also attributes the commits base..HEAD; info `actor_unchecked` is shown in the PR comment.
- `decigraph correct ID --field summary|title|rationale|context --value ... --reason ...`: a journaled typo and
  wording fix of an accepted decision by a person who may decide on it; approvals are re-collected. `review`
  accepts such a text change only when `correct` events by permitted people lead from the base text to the head text.
- `quorum_unreachable` warning (`doctor`, `validate`, `review`) when the policy can never gather its approvals;
  plain-text path_approvers refusals that name the rule and the fix; the `validate` summary counts integrity errors.
- `review --local` (implied off CI without `--github-repo`): `verification_skipped_local` (info) instead of the
  CI-only `verification_skipped` error. `unlink --reason`: a reasoned unlink of a conflict by a permitted person is
  info (`conflict_link_unlinked`). A late commit of honest work is info (`event_recorded_earlier`), not
  `event_timestamp_skew`. `doctor` warns when a merge-queue repository's DeciGraph workflow lacks `merge_group`.
  New `docs/pm-guide.md`.
- Write path at scale: propose/accept/amend/comment/link read only the decisions they touch (journal head index and
  decision metadata index beside the parse cache, each verified against the files before use; the parse cache is
  saved incrementally). 5,000 decisions: a write takes about 0.5s instead of 1.3-2s (CLI, warm indexes).
- Review comment is capped (50 rows per table, a count per code, `--show-all` for everything; `--json` is complete);
  "same code" pairs collapse to a count. A merge fork joined by a `relink` is no longer reported as `chain_forked`;
  `decigraph repair --acknowledge` settles a fork that needed no repair.
- `show`, `why`, `status`, `list`, `search`, the hook and the MCP read tools warn (stderr line, `warnings` field,
  hook note) when a decision file does not match its newest journal event. `review`/`verify` no longer use the
  parse cache at all, so a poisoned cache cannot hide a hand edit.
- `decigraph migrate` appends a journaled `migrate` event per rewritten file; `review` reports a pure schema migration
  as info (`schema_migrated`) and a migrate event over changed content as `migrate_not_pure`. MCP `search_decisions`
  returns `total` and `truncated` and accepts `limit` up to 1000.
- README and `docs/security-model.md` carry a "What is and is not detected" table, each row checked by
  `tests/test_docs_claims.py`, plus a configuration reference.
- Stronger deterministic contradiction detection (`decigraph.contradiction`): polarity, antonym pairs, same-category
  technology choices and near-duplicate wording feed `candidate_conflict`. New `required_triage` setting
  (`triage_required` error), `superseded_repeat` warning, and a ranked, capped (8) same-scope list on `propose`.
- `decigraph anchor [--verify ANCHOR] [--ref REF]` prints or checks a journal head to pin outside the repository.
- `list`/`search` print "Showing N of M" when cut and accept `--all`.
- `lock_timeout_seconds` / `DECIGRAPH_LOCK_TIMEOUT`; the write lock now backs off with jitter (default wait 60s).
- Review warns about `scope_path_renamed` and `supersede_scope_mismatch`; pre-existing problems are folded in the
  Markdown report (`--show-existing` lists them). `decigraph-mcp --root`. `validate(check_integrity=True)`.

### Security
- A decision file with no journal event is an error (`unjournaled_record`) in `verify` and `validate`, so deleting the
  only event of a decision no longer passes. Superseding an accepted decision may change its status only; rewriting
  its text in the same change is `accepted_content_changed`. A base with decisions but no `config.yaml` is judged by
  the defaults, not by the head's config.
- Hook output quotes decision text as data, strips control characters and caps its length.

### Changed
- `decigraph review` now replays every deciding event (and the re-scoping of accepted decisions) against the base
  `path_approvers`, with normalised paths, glob overlap, and new `component_paths` / `lead_approvers` settings.
  With `verify_approvals` on and no pull-request information it fails with `verification_skipped`; a deleted
  `.decisions/` is a `decisions_removed` error; `@org/team` CODEOWNERS owners are resolved (fail closed) and a
  path owner's verified approval replaces the folder-wide CODEOWNERS check. `doctor`, `validate` and `review`
  warn about CODEOWNERS gaps for `.github/`, unbounded or unpinned workflows, and `approvers: []` with
  `required_approvals` above 1. The Action no longer passes early when `.decisions` is missing.
- Decision schema is now 1.4. Version 1.3 added the optional `proposed_for` field without a version bump, so
  older tools rejected such records with an unhelpful error. Files are now always written as 1.4; 1.1, 1.2 and
  1.3 files are still read and upgraded in memory, and `decigraph migrate` rewrites them to 1.4 (only
  `schema_version` changes; `proposed_for` is never invented). A tool that only knows 1.3 refuses 1.4 files with
  the "upgrade decigraph" message and writes nothing.

## [1.0.0] - 2026-11-22

First stable release.

### Added
- Decision files with schema versions 1.1 to 1.3 (1.3 is written; older files are upgraded in memory),
  including the `approval` field.
- Decision Service Layer: checked proposals, accept, reject, deprecate, confirm, link, unlink and an
  atomic supersede, all-or-nothing file writes, and an append-only journal (journal schema 1.0).
- Approval policy: required approvals per decision, agents may only propose when configured, and only
  humans may reject or deprecate.
- Discussion notes, comments, implementation records, people and identity (`whoami`, `--as-agent`).
- Tracing from code to decisions (`why PATH[:LINE]`), validation (`validate`, `status`), and export.
- Review of decision changes between two commits (`review`) with Markdown, GitHub and JSON output.
- Command line interface (`decigraph`) with `--json` output and the exit codes 0 (success),
  1 (failure) and 2 (usage error).
- MCP server (`decigraph-mcp`) with the tools `decisions_for_path`, `search_decisions`, `get_decision`,
  `decision_overview`, `review_changes`, `propose_decision`, `accept_decision`, `supersede_decision`,
  `amend_decision`, `link_decisions`, `unlink_decisions`, `record_implementation` and
  `comment_on_decision`.
- Graph viewer, demo repositories and the Claude Code plugin (hooks and skills).
- VS Code extension.
- GitHub Action (`action.yml`) with the inputs `base`, `fail-on`, `comment`, `python-version` and
  `github-token`, the output `result`, and an in-place pull request comment.
- Continuous integration, README and this project's own recorded decisions.

### Fixed
- Safer rollback, index failure handling and clock skew in the service layer.
- Defects found by an independent review of the first build.

[Unreleased]: https://github.com/decigraph/decigraph/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/decigraph/decigraph/releases/tag/v1.0.0
