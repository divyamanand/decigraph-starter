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
