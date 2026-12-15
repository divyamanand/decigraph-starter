# Phase 1 final independent review

Verdict: **MERGE BLOCKED**. The corrections below require final CI on the resulting commit. This report records evidence available at review time and does not claim complete end-to-end verification.

## Findings and fixes

- High: a transient journal read error could be cached as a missing head and a persistent error could start a new chain. Index failures now fall back to a scan, persistent I/O failures raise an error, and the cache format is invalidated. Malformed metadata no longer crashes lookup.
- High: Git policy history from a nested project searched the wrong path, potentially applying the wrong historical quorum. Git pathspecs now anchor the project configuration at the repository root.
- High: merge note deduplication treated substrings as identical, losing contributions such as `ready` alongside `not ready`. Whole entries are preserved. Malformed local merge notes are rejected.
- Medium: legacy wording corrections could lose proven approvals. Carry forward requires exact historical versions, a unique input, and the existing correction classifier. Missing or ambiguous evidence remains insufficient.
- Medium: hypothetical supersession omitted a retired prerequisite warning for a newly accepted replacement. The impact report now includes it.
- Low: a decision grandfathered under multiple policy changes could be counted twice. `--show-all` also truncated some review impact rows. Both are corrected.

## Regression and independent verification

Focused tests cover journal read failures and malformed metadata, policy history in nested projects, historical correction provenance, opposing merge notes, malformed merge notes, impact prerequisites, and complete review output. Independent reviewers examined the six requested areas. A second reviewer checked the journal changes with 33 passing tests and exercised 24 malformed merge notes. Independent merge replay accepted the full contribution union and rejected the truncated version. A domain reviewer checked replacement validation and graph direction. The graph reviewer checked valid and forged legacy correction evidence. These checks do not substitute for final CI.

## CI and performance evidence

The reviewed starting commit was `649077f57f099053efb2d021852c31dd8a966ff8`. Its push and PR functional matrices passed, and the locked regression reported 2,460 passed, 9 skipped, 6 deselected and 6 expected failures in [verification run 49421239766](https://github.com/divyamanand/decigraph-starter/actions/runs/49421239766). The x64 primary benchmark passed all 12 executions. ARM64 had three primary `why` latency failures, at 1.01, 1.03 and 1.04 seconds against a one-second limit. The supplemental 3,800-accepted review exceeded 30 seconds on both baseline and candidate on both machines, with x64 at 36.82 and 37.65 seconds and ARM64 at 41.87 and 41.70 seconds. These are reported as performance results under the phase policy. The original benchmarks and thresholds remain in place.

The first local full run overlapped active edits and reported 11 failures with 2,460 passes. It is not evidence for the final code. A clean rerun and final hosted checks are required.

## Remaining limitations

Native Git octopus merge remains unverified where Git does not invoke the custom driver. Historical merge records that previously lost a substring contribution can now fail closed during replay and need investigation. The graph is advisory for impact and does not prove semantic contradictions. Older approvals without recoverable historical evidence fail closed. Final platform, viewer, editor and GitHub integration results for the new commit remain pending. Mergeability must be checked again after pushing.

### Follow-up on implementation commit `29db5df`

The clean local full suite completed with 2,478 passed, nine skipped, six deselected and six expected failures in 489.43 seconds. The focused suite passed 76 tests. In [push CI](https://github.com/divyamanand/decigraph-starter/actions/runs/49542478320), the browser viewer, VS Code, all three Linux Python jobs and all eight Windows shards passed. Native macOS remained in progress. In [Phase 1 verification](https://github.com/divyamanand/decigraph-starter/actions/runs/49542478299), the resolver and locked regression passed and both benchmark lanes remained in progress. [Decision review](https://github.com/divyamanand/decigraph-starter/actions/runs/49542491425) passed. The PR matrix was queued. GitHub reported the branch mergeable. These results cover the implementation commit, not the subsequent report-only commit. Final CI on the report commit remains required.
