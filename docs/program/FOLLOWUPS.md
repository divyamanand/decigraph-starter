# Follow-ups (not required by a goal yet)
- CHANGELOG.md compare links use a placeholder GitHub URL; fix when the real repo URL is confirmed (G3).
- README install snippet `git+https://github.com/Hemlata009/decigraph-starter` is unpinned; pin to a tag after v1 is cut (G3, owner creates the tag).
- semver-policy.md numbers (deprecation: 2 minors and 90 days; 6 months security fixes for previous major) were chosen by a builder; owner to confirm.
- tests/test_lock_and_identity.py::test_parallel_processes_all_succeed failed once under heavy CPU load (6 concurrent suites) and passed alone; re-check on a quiet machine (G4).
