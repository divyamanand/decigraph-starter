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
