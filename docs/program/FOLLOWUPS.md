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
