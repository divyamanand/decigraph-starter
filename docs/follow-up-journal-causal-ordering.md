# F1 — Causal journal ordering under tied or backwards timestamps

**Status: OPEN — high priority. Severity: high (inherited production correctness defect).**

Discovered in Phase 02, independently reproduced by Codex on 3b3029a336120895eb89433013db5657961de226. Track separately from test-only PR #2. GitHub Issues is disabled (issue creation returned HTTP 410); this version-controlled record is the outstanding work item until an issue tracker is available. No production fix or waiver is implied.

## Evidence and impact
Affected: `src/decigraph/service/journal.py` (path_for, previous_hash, scan_previous_hash), `src/decigraph/journal_index.py`, and `src/decigraph/verify.py`. Timestamp-plus-random-ID filename sorting can select the wrong causal predecessor even for serialized writes.

Deterministic independent reproduction: in a temporary repo, fix the clock and decision ID, control event UUIDs to 3, 1, 2 in write order, then propose, accept, comment. Observed sort order: accept 1, comment 2, propose 3. Accept and comment both point to propose; comment should point to accept. Worktree verification returned ok=False with event_clock_skew informational findings and hash_mismatch / accepted_without_quorum errors. The implementation session also reproduced three-branch repair refusal when the accepted snapshot was not the causal baseline. The reviewer did not independently replay the entire merge scenario. Default-clock incidence is unknown; no silent approval bypass was demonstrated.

## Required follow-up
- Establish actual causal head selection for sequential writes despite equal/backwards clocks; account for legitimate forks, ambiguity and malformed history.
- Ensure index and scan parity, existing history readability, correct approval semantics, and continued fail-closed merge evidence.
- Add deterministic regressions for equal timestamps, backwards clocks, index/scan parity, worktree verification and real Git merge/repair.
- Independently review the separate production fix and execute locked regression/property suites across supported platforms.

Do not treat forcing test clocks forward or UUID ordering as a production fix. Keep Phase 02's legitimate merge fixture causal preconditions. Prioritize this item before further journal-dependent feature work. Source: independent report `phase-2-independent-review.md`, sections 7 and 9, F1; [PR #2](https://github.com/divyamanand/decigraph-starter/pull/2).