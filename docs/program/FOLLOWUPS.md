# Follow-ups (not required by a goal yet)
- CHANGELOG.md compare links use a placeholder GitHub URL; fix when the real repo URL is confirmed (G3).
- README install snippet `git+https://github.com/Hemlata009/decigraph-starter` is unpinned; pin to a tag after v1 is cut (G3, owner creates the tag).
- semver-policy.md numbers (deprecation: 2 minors and 90 days; 6 months security fixes for previous major) were chosen by a builder; owner to confirm.
- tests/test_lock_and_identity.py::test_parallel_processes_all_succeed failed once under heavy CPU load (6 concurrent suites) and passed alone; re-check on a quiet machine (G4).
- OWNER DECISION (F20): should widening scope on an accepted decision require approval? Currently one person can do it.
- C4 (release workflow with TestPyPI install test) is withheld: CampX rules forbid creating GitHub Actions workflows to run tests. Owner may allow it, or run the release checks locally via a script (R1 proposal: scripts/release_check.sh, no workflow).
- Round-1 reviewer working dirs are under the session scratchpad and are not committed.
- W3 added optional `proposed_for` to decision schema 1.3 without a version bump; older clients reject unknown keys and so cannot read new records. Needs a unit: bump to 1.4, teach `migrate` the 1.3->1.4 step, keep 1.3 readable (G3). Do this after wave 2 merges to avoid schema.py conflicts.
- W3 note: identity.py detects only CLAUDECODE, CURSOR_AGENT and DECIGRAPH_AGENT; AI_AGENT (named by reviewers) is not detected. Decide whether to add (G1).
- A7 limits: a squash commit adding events by several people is only a warning (actor_unchecked), so a forger can hide an event in a commit that also holds a real event by someone else; this relies on PR approval of the squash. Merge commits and shallow clones are unchecked. Identity is the commit e-mail, which a committer can set freely: this raises the bar, it is not a signature (signed commits would be the next step).
- B7 gaps: review does not yet flag path_approvers violations found in the journal; rescope via `amend` is not governed (links to owner decision F20) (G1).
- B4: CODEOWNERS team entries (@org/team) cannot be expanded and fail closed; document (G1).
- Builders sharing one editable install can pollute subprocess tests; run `pip install -e .` from the main checkout before each integration run (verified each time).
- doctor.py coverage 85% (target 90% on new modules): add tests for the CODEOWNERS-absent and shallow-clone branches (G6).
- README/action pins use owner Hemlata009 (pre-existing placeholder); confirm real repo owner (git remote is divyamanand/decigraph-starter) before release. Action pins are tags not SHAs.
- tests/test_scale.py 5,000-decision budgets are timing-sensitive: failed once under load, passed on rerun (read-path budgets list/status near 2s). Consider widening margins or measuring CPU time.

## Wave 9 follow-ups
- Merged edge files (two branches made the same link; merge driver joins them) are accepted by edge integrity when the edge has more than one journaled link event and created_by matches one of them; the file hash is not checked in that case. Needs a forgery test (hand-edit a merged edge's note) and a tighter binding.
- Legacy edge files with no journal event now give `unjournaled_edge`; a `decigraph migrate` path to journal them is not built.
- SSH-signed commits untested (no ssh-keygen here); web-flow key id in docs/ci-signing.md is from memory.
- Backdating an accept before a policy raise can claim quorum grandfathering (only backdating checks flag it).
- `clock_skew_tolerance_minutes` missing from the `init` config template comments.
- Bulk import skips the overlap check that `propose` does; cross-path candidates only run in review.

## Wave 10 follow-ups
- Contradiction recall on the one never-tuned batch is 75%; reviewers measured 40-60% before; expect 50-75% real. Still structural: lexicon + rules, not semantic.
- `triage waive --query/--all-pairs-in` untested; bulk waiver writes one edge file per pair (19,000-pair case not benchmarked).
- Octopus `git merge a b c` is refused by git when drivers are needed; docs say merge one at a time. Driver notes are per-clone.
- Case-insensitive matching covers path_approvers/component_paths only; `paths.covers`/`best_match` remain case-sensitive.
- Journal witness for newest-event edits is local cache only (fresh clone: only review/anchor catch it).
- `decigraph commit` is exactly as strong as setting user.email; fails signer_mismatch under require_signed_commits.
- `.gitignore`/`.gitattributes` differing from canonical in old repos only flagged when changed in a PR.
- `validate --overlaps` super-linear (16s at 10,000).
- Meta-file change (`decision_meta_file_changed`) has no CODEOWNER-approval path.

## Wave 11 follow-ups
- Contradiction (AB2): pooled FP 0.7% of 868 consistent pairs, but the one never-tuned batch (fresh) has 3.1% FP and 89% recall; expect 50-75% recall and a few percent FP on real decisions. 7 of 64 fresh misses and 4 FPs listed in tests/fixtures/contradiction_h49_sealed.json. Incidental-tool guard untested at 5,000 decisions.
- Merge (AB1): re-applied heuristic is by event kind, not content; two `merge` journal events per decision (log/show collapse them); dropped `accept` still unreported; review of a committed unrepaired keep-ours merge reports hash_mismatch (driver note is local).
- Bulk waiver still one edge file per pair (AB4); a single bulk-waiver record would need honouring in candidates/review/verify/repair/driver.
- `link supersedes` from a proposal: the old decision is retired by an explicit `supersede` step (accept cannot change another decision's status without breaking review replay).
- `--local` does not override CI (existing test); off CI the preflight is implicit.
- `decigraph commit` is refused under require_signed_commits + signing_keys; `--as-me` covers the single-signer case.
- verify replay (AB6): repos that tightened allow_self_approval without committed config history fail `verify` on old self-approvals; rescope events not replayed in whole-tree mode.
- Wave 11 builders R3 and (partly) others wrote code before tests for some units.
- Round-6 reviewers hit a one-off pip wheel-build failure when building the shared source dir concurrently: round 7 brief tells them to clone first.

## Wave 12 (AC1-AC8), found at merge or flagged by builders
Design choices that change or weaken a documented guarantee (a human should confirm):
- S4/H60: grandfathering reads COMMITTED config history. An event dated before the first committed config.yaml is judged by built-in defaults, so a self-approval there is a warning, not an error. Residual risk: a hand-forged self-approval backdated before the first config commit (backdating checks and base-policy review of new events still apply).
- S4/H63: under `merge_group` the approval check is skipped as info (`verification_skipped_merge_group`); a repo whose ONLY decigraph trigger is merge_group gets no approval verification (doctor warns). The stricter option (verify the PR approvals recorded for the queue head) is not built.
- S4/H63: the foreign-event excuse is STRICTER: a platform-confirmed approval excuses a foreign-authored event only if the commit author is in author_aliases or trusted_committers. This breaks the previously documented squash flow where an author mapped only under `identities` carried others' events.
- S4/H63: `codeowner_teams` is a trust list read from the base config only; it goes stale when team membership changes without a config PR, and is used only when the API cannot read the team. Real GitHub team expansion untested (local stub only).
- R4/H61: a wording-only `correct` at required_approvals>=2 keeps the decision accepted and RE-BINDS other people's earlier approvals to the new text hash (visible note on each). Confirm this is acceptable.
- R4/H59: a rejection that only competed with another branch's accept of the same proposal is not a status_regression (contested exception); superseded/deprecated always count.
- T4/H62: review compares each new decision in full with only the 12 most alike overlapping accepted decisions (info `candidate_compare_capped` counts the rest) and summarises overlap per component above 300 changed decisions: a real recall trade-off in very dense folders. Bulk-accept conflict checking runs only up to 1,000 chosen decisions (`not_checked_for_conflicts`); an existing edge between a pair counts as settled there, not the stricter review waiver rules.
Known limits after wave 12:
- Q4/H58: recall generalises poorly: held-out (never-tuned) 11/37 = 30% (unmodified 24%), tuned-on 87%. The lexicon fixes the classes it names; a paraphrase class nobody added is mostly missed. 13 tuned-on pairs still missed (listed in tests/test_contradiction_h58.py).
- P4/H57: contradictions on UNRELATED folders with only one shared title word stay undetected (documented claim row); bare names ("the orders service") are not inferred as scope at import.
- Review of 3,800 added accepted decisions: 27.5 s against a 30 s test budget (T4 measured 24.6 s before the merge; a quadratic `_statuses` call in R4's status_regression review check cost ~8 s and was fixed at merge). Thin margin on slower hosts; find_overlaps + heuristic_checker dominate (profile: ~20 s of ~60 s profiled).
- T4 and Q4 wrote some code before the failing test (T4: profile-first for speed; tests not seen failing against old code). Noted per the process rule.
- Wave-12 builders' proposed decisions (about 15) sit in .decisions/ awaiting a human.
- r5: per-clone merge driver is still not installed by anything in a fresh clone/sandbox; r6: signed-commit recipes for multi-author rebases and agent swarms in one checkout are not solved; r6: the Action has still never run end to end (CampX rule).

## Wave 13 (AD1-AD6), found at merge or flagged by builders
Design choices that change or weaken a documented guarantee (a human should confirm):
- AD2 (Q5): an accept in the SAME SECOND as the commit that tightens the rules is now grandfathered (it used to fail closed). Commit dates are author-controlled and one-second resolution makes the case ambiguous, but a forger who controls the date can now pick the earlier rules for an accept made at the boundary.
- AD2 (Q5): an old relink written by an earlier version with a note like "kept accepted over rejected" counts as the explicit override for a dropped rejection (backward compatibility); a hand-written one would too (any event can be forged by whoever can forge identity).
- AD2 (Q5): a `correct` event that stays accepted starts a new accepted run, so it is held to the CURRENT required_approvals.
- AD3 (Q5): plain `repair` after a visible hash_mismatch still needs only an approver; the new `--keep-over-rejection` refusal applies to the already-consistent paths (acknowledge/pending). A relink that decides a status needs an approver (bot, agent and merge queue refused): documented, not changed.
- AD4 (R5): review does not emit `approver_without_identity` (it broke the clean-tightening recipe); it appears in doctor, validate and `doctor --strict`. "In flight" means proposed decisions only. A weakening PR never passes on approval alone: route is policy-only PR, CODEOWNER approval, administrator merge with the check overridden.
- AD1 (P5): the "Read these before signing" list prints AFTER the accept is recorded, so it cannot gate anything; it is a nudge for the next sign-off. Scope scans stop at 300 candidates (count shown as N+). Revival paraphrases with fewer than two shared strong title words are not found.
- AD1 (P5): held-out recall 69.6% -> 76.1% (35/46) only; the held-out FP figure is no longer fully clean (6 of 40 held-out negatives were seen and guarded after the first pass). Unlisted wording is still missed one time in four or worse.
- AD6 (S5): bulk accept now checks conflicts for up to 10,000 chosen decisions, which costs time: 4,000 accepts about 24-27 s (was about 12 s); templated numbered titles are mostly held as candidate conflicts (`--include-conflicts` bypasses). Review clusters near-duplicate pairs (at least 5 decisions and as many pairs as decisions) into ONE item per cluster with one `triage waive --ids` command; a lone pair, small flood or star stays as pairs; for more than 8 ids the waive command names `--from-import <file>` as a placeholder.
Merge-time fixes: pm-guide had `triage_required` in two rows (merged into one); a single `accept` at 5,000 decisions took 2.06 s (budget 1.5 s) because the new coverage listing loaded every accepted record and built two indexes: it now reads light rows from the metadata index (`service.accepted_rows`), 0.61 s.
Known limits / not done:
- Merge driver does not combine disjoint fields (implement/comment vs scope amend): one side is still a conflict resolved by hand (dropped change reported).
- The false "approved their own proposal" line in `repair --acknowledge` (r6) could not be reproduced; only a weak regression guard exists.
- New CLI behaviour (`reject --from-import`, `status --mine`) has no docs-claims row.
- 3,800-decision review is 26-28 s against a 30 s test budget: find_overlaps + heuristic_checker dominate; any added per-decision work will break it. Worth a real speed-up (not another cap) before more checks are added.
- Wave 13 builders' proposed decisions (about 15) sit in .decisions/ awaiting a human.

## Wave 14 (B1-B5), found at merge or flagged by builders
Design choices that change or weaken a documented guarantee (a human should confirm):
- B2: a single human `accept` of a proposal flagged by the conflict screen now FAILS unless the pair is linked or `--include-conflicts` is given (it used to record and let review fail later). CLI only; the service and MCP are unchanged. At a terminal `accept` shows the covering list first and asks y/N; `--yes`, `--json` or no terminal keep the print-after behaviour under a heading that says the accept is already recorded.
- B2: review carries the propose-time contradiction hint across paths as a `cross_path_candidate` WARNING; it does not apply the other path's `path_approvers` rule, so who may decide is still judged by the declared scope. Scope laundering is warned about, not blocked.
- B3: `repair` without `--keep-over-rejection` no longer settles an accept-over-reject contest (one existing test changed to expect the flag). A later relink by a non-approver is not checked by `verify` (no policy there); review and repair still judge it.
- B3: a backdated self-approval is an error in verify/validate only when its journal file reached Git AFTER a committed config that forbids self-approval; old self-approvals committed before any config remain warnings (a backdated forgery cannot be told from them).
- B4: bulk accept/approve now marks each event `[bulk: true n=N]` in the note (no schema field); `bulk_action` is info in verify and a warning in review (fails `--fail-on warnings` only, not `tamper`). Bulk reject/deprecate are not marked.
- B4: signature-time and parent-date checks catch a chain backdated below its parent; a forger who keeps every date after the parent commit is still not caught. SSH signatures carry no time, so only GnuPG is checked. Rollback and truncation are documented, not detected, by verify alone.
- B4: `doctor --strict` fails permanently after a legitimate admin-merged weakening until the next reviewed config change.
- B1: the decision-level value signal exempts two safeguard pairs (3-D Secure, RLS) from the "limited to different things" skip; it will flag some genuinely independent scoped exceptions.
- B1: held-out recall 75.0% -> 81.3% (36 -> 39 of 48), mostly classes B1 added; 9 held-out pairs are still missed (quarterly vs monthly invoicing, sync vs background export, ORM vs raw SQL, nearest vs central warehouse, flush before ack vs ack before flush, ...). Reviewers' own-wording recall is 28-64%; the covering list a person reads remains the control.
- B5: legacy Superseded ADRs are retired as `deprecated` (superseded needs an accepted replacement); `deprecate --tag/--from-import` now also takes proposed and rejected decisions; no special import-as-retired event.
Merge-time fixes: B5's docs test forbade a phrase B1's honest recall sentence uses (test updated to require "covering list is the control" instead); at the merged tree two scale budgets broke and were fixed: a single `accept` at 5,000 decisions took 1.93 s (budget 1.5 s) because B2's conflict screen called `service.get`, which loads every record (now `get_light`, 0.7-0.9 s); the 3,800-decision review took 35.7 s on a host where the pre-wave-14 commit took 30.3 s (covering scan now capped at 300 in review like at accept, and each decision's antonym stance is cached across pairs: 24.1 s).
Known limits / not done:
- The 30 s review budget is host-dependent (27.6 s at wave 13, 30.3 s for the same code on a slower host). Real speed-up still pending: find_overlaps scans about 540 overlapping decisions per decision (2 M scopes_overlap calls at 3,800) and is the largest remaining cost.
- Revival ignores rationale/context text; revival false positives were not measured beyond existing negative corpora.
- Hand-forged sibling accept covered through the real merge repro, not a byte-forged event.
- Wave 14 builders' proposed decisions (about 15) sit in .decisions/ awaiting a human.
