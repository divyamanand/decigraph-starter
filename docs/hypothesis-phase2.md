# Phase 02 — Hypothesis verification and acceptance record

## Current status (2026-12-16)

The test-only candidate `3b3029a336120895eb89433013db5657961de226` completed automated verification and independent Codex review against merged Phase 01 baseline `65492705ae23128cc65b1eddae3d704c8031041e` on `claude/happy-mccarthy-blv1kb`. PR #2 is conditionally approved; the two review conditions are addressed by this documentation update. The owner authorized final closure. The final merge status is authoritative on [PR #2](https://github.com/divyamanand/decigraph-starter/pull/2).

- F1 (high, inherited production defect): explicitly tracked as [open causal journal ordering follow-up](follow-up-journal-causal-ordering.md). GitHub Issues is disabled, so this is a durable repository work item, not a closed or waived defect.
- F2 (low): current guidance supersedes all historical checkpoint instructions below.
- No production code or existing regression tests changed. No new scope or optimization is required for Phase 02.

### Current commands and profiles

Run `uv lock --check` then `uv sync --locked --extra dev`. The committed lock pins Hypothesis 6.173.3; CI checks the lock rather than regenerating it.

```bash
HYPOTHESIS_PROFILE=ci uv run --locked --extra dev pytest tests/property -q --hypothesis-show-statistics
HYPOTHESIS_PROFILE=deep uv run --locked --extra dev pytest tests/property -q --hypothesis-show-statistics
HYPOTHESIS_PROFILE=ci uv run --locked --extra dev pytest -q
uv run --locked --extra dev python scripts/check_hypothesis_reproduction.py
```

Profiles: dev 40/15, ci 80/20 deterministic, deep 500/50. These are example/step budgets, not measured counts. Dedicated workflow collects and runs fast tests before deep; deep and paired benchmark are opt-in by push message or dispatch. Preserve minimized cases and version-matched replay blobs.

### Acceptance evidence (reviewed code revision)

| Check | Hosted CI | Independent Linux review |
|---|---|---|
| Fast property tests | 34 passed, 58.17s | 34 passed, 212.49s |
| Deep property tests | 34 passed, 565.57s | 34 passed, 1346.68s |
| Deep rule invocations (including replay) | 94,436 | 93,615 |
| Full regression (includes property tests) | 2,512 passed, 9 skipped, 6 deselected, 6 xfailed | same, 707.71s |
| Reproduction control | passed | passed |
| Native Windows focused | 5 passed | not independently executed |
| Cross-platform push and PR | 15/15 each | Linux only |

Hosted deep generated cases: 12,177 passing, 1,174 invalid draws, zero failing; fast 2,097 passing. Same-runner locked regression baseline 2,478 passes in 244.41s; candidate 2,512 in 315.84s (+29.2% test runtime, one pair; no product performance claim).

Evidence: [property/native/paired](https://github.com/divyamanand/decigraph-starter/actions/runs/49587800207), [push CI](https://github.com/divyamanand/decigraph-starter/actions/runs/49587799820), [PR CI](https://github.com/divyamanand/decigraph-starter/actions/runs/49587811366), [Decision review](https://github.com/divyamanand/decigraph-starter/actions/runs/49587811546). Independent report: phase-2-independent-review.md (owner supplied); verdict CONDITIONALLY APPROVED — MINOR FINDINGS, no Phase 02 blockers. F1 remains high severity despite its inherited status. Bounded generated testing is not proof of general correctness.

---

## Historical checkpoints — archived chronology

The following entries preserve earlier evidence and interim status **as of their respective checkpoints**. Instructions, pending items, and merge restrictions in this historical section are superseded by the current status above.

### Historical: initial execution checkpoint

Pinned Phase 01: a2ddab9ef1f6e076af47e8c8421def1d437f69fb (newer than requested reference). 150 existing Python test modules, 72 production Python modules. Full Git bundle obtained from Actions run 49240447511. Focused pre-change baseline: 131 passed, 8 skipped, 3.13s on Python 3.13 (local runtime not locked). Previous Phase 01 locked run at 6d2f5f49: 2396 passed, 9 skipped, 6 xfailed, 6 deselected, as recorded in PR #1. Exact pinned full regression pending at audit time.

### Historical: Audit and classification
- Retain named graph/cycle, lifecycle, journal, signing, CLI/MCP, correction, rollback and review regressions, long-chain/scale benchmarks and compatibility cases.
- Supplement test_networkx_engine, test_impact_engine, test_impact_lifecycle, test_graph, test_edges, test_schema with independent reachability and record roundtrips.
- Existing seeded random tests in networkx_engine (same-library cycle oracle), journal_topology, overlap and impact_engine are retained pending verified parity. No randomized coverage removed yet.
- Stateful model initially restricts to two-person quorum, self-approval denial, proposal amendment/rejection and unauthorized agent acceptance. Expand to other lifecycle transitions after execution.
- Integrity includes pointer-walk lineage, missing predecessors, record mismatch/deletion, and injected partial writes. Explicit signing, forged events, merge repair, policy history, duplicate identities, correction and sponsorship regressions remain authoritative until generated coverage is expanded.
- Merge has actual isolated Git branch union and independent fixed-point cycle attribution. Further tampering/deletion/conflict and repair generators pending.
- No production algorithms changed. No security guarantee weakened.

### Historical: Profiles and commands
Install via uv sync --locked --extra dev after committing the resolver-generated lock. Until then the dedicated workflow resolves the candidate lock, uploads it and runs focused tests. HYPOTHESIS_PROFILE=dev (40 examples/15 stateful steps), ci (80/20, deterministic), deep (500/50, non-deterministic with example database). Deadlines disabled because filesystem and Git IO varies; CI job timeout bounds total execution. No global health check suppression. Run python -m pytest tests/property -q --hypothesis-show-statistics. Persist minimized counterexamples as ordinary regression tests; use printed reproduction blobs with the matching Hypothesis version. These are budgets, not measured counts.

### Historical: Open gates
Actual resolver output and tests, independent review, remaining model operations, adversarial cases and final Phase 01 rebase. Do not merge. No independent reviewers available in this session yet.

### Historical: First verified CI checkpoint
Head f1c74b3752e6086c3b84641748803dd4b14a58a3, Actions run 49241645844, job 151489356321. uv 0.10.0 lock resolution, check and locked dev install succeeded; resolved Hypothesis 6.173.3. 13 property test items passed in 15.14s, 926 passing generated cases/sequences (80 state-machine sequences, 10 actual Git merge cases, 36 exhaustive rollback cases); 115 invalid generator draws, no failures. State-machine operation count not instrumented yet. State-machine call 8.48s, real Git cycle property 4.04s. Local independent exhaustive 3-node graph smoke: 512 graphs, 4,608 candidate edge checks; actual Git union and quorum smoke passed. No production counterexample from this initial run. Resolver lock artifact SHA256 174924c726b7bfc131e989dc7e621528073efe400cea07865ed4a980995caecc; pending exact transfer to branch.
 
Second checkpoint expands the state machine to confirmation, deprecation, correction, implementation, link/unlink and supersession; tests independent hypothetical supersession, policy sponsorship, approval binding, rollback reporting, malformed records, duplicate events, journal forks and actual Git tampering/old-vs-new cycle attribution. New cases require execution before claiming coverage established. Existing regressions retained. Deep run opt-in via workflow dispatch or a branch push with [deep] in its commit message; normal CI remains the fast profile.

### Historical: Second verified CI checkpoint and locked dependency
Head c745209fd822eab7f62bbc0bd60424f0feb9f0c7, Actions run 49242362739, job 151491730858: 22 property items passed in 24.29 seconds, 1,459 passing examples/sequences, 123 invalid draws, zero failing examples. Includes 160 state-machine sequences, 48 real Git cases and 51 rollback fault-injection cases. Actual state-machine operation totals were not instrumented; example counts must not be interpreted as operation counts. Resolver-generated uv.lock transferred exactly: Git blob bbede99a6d29298610ebeaa2621bc3efa04becee, verified against CI's git hash-object output before updating the branch. The dedicated workflow now requires the committed lock to pass uv lock --check and uv sync --locked --extra dev, with no automatic re-resolution. No production counterexamples observed; this is bounded evidence, not a proof. No independent reviewer or final Phase 01 revision available yet. Existing randomized tests retained. Deep profile and complete regression matrix remain gates.

### Historical: Third checkpoint
Deep run on ca952a47c5278189fa93f630e5e415de557d4507 (49243045866): committed lock verification succeeded; 22 items, 8,599 passing examples/sequences, 1,000 state-machine sequences, 661 invalid draws, zero failures, 253.96s. Ubuntu 3.13 full suite 2,419 passed, 9 skipped, 6 xfailed, 6 deselected in 315.39s. Windows failures on older branch trace to Phase 01 native GPG path and process-liveness issues; final base integration still pending. This update adds real three-way repair, approval union and explicit rejection preservation, retirement quorum, path-based authorization, stale revision isolation and a four-node state machine. Rule counts measure actual invocations (including any replay), not maximum budgets. Paired regression job compares exact original pinned baseline with candidate on one Ubuntu runner, separate locked environments; one pair is not a repeatability claim. New tests pending verification. No production fixes made.

### Historical: Fourth checkpoint: scope and Windows counterexamples
On 9e4d5fb, expanded locked CI passed 29 items, 1,797 generated passing cases/sequences, 4,334 actual stateful rule invocations across 256 teardown executions (240 passing Hypothesis sequences), 66.78s. Paired regression passed 2,397 -> 2,426 tests, same runner wall time 290.03 -> 352.32s (+21.5%, one pair). All Ubuntu versions and macOS passed. Windows full matrix failed on inherited Phase 01 signing/liveness defects and two newly generated raw working-tree journal byte comparisons. Minimized cases: quorum=2/order=[0,1] (blob AEECQQA=), three-branch order=[0,1,2]/incremental=False (AEEAQQEA), Hypothesis 6.173.3. Reproduced checkout normalization locally on real Git with core.autocrlf=true: two raw files changed, all three committed journal blobs preserved, verify_worktree OK; false changed zero. New oracle compares exact committed blob IDs across checkout/merge and preserves raw bytes across repair itself, explicitly tests both autocrlf settings, and retains minimized semantic cases as @example. Added independent canonical hash oracle and native Windows focused verification; new suite also covers dynamic policy reload, growing proposal state, bulk duplicate handling and injected real service write failures/rollback. New tests pending CI. Phase 01 has passed technical acceptance at 2ac075e6 but independent review is in progress; user requested Phase 02 focus and final rebase is deferred. No production changes.

### Historical: Integrated Phase 01 baseline
PR #1 merged into claude/happy-mccarthy-blv1kb at 65492705ae23128cc65b1eddae3d704c8031041e (final feature head 4d4b6b51). Default main does not yet contain Phase 01 and is not the target for this stacked work. All 22 Phase 02 paths compared against the original a2ddab9 base and the merged tree: no overlapping blob changes, including pyproject.toml and uv.lock. Reapplied the entire Phase 02 delta onto the actual merge commit; no production changes. Old tip 6c885ee429c397ced2986800bd21338b4b65c27a is retained on an archive branch. Paired benchmark baseline now pins the merged Phase 01 commit, so observed overhead isolates Phase 02 rather than Phase 01 remediation. The previous deep/native runs (49255293699) passed: 34 items, 12,177 generated examples, 1,133 invalid draws, 94,436 rule invocations across 2,078 teardown executions, 1,170.67s; native Windows 5 passed (120 generated cases, 27 invalid draws, 120.01s). Added isolated shrinking/fixed-seed/blob replay negative control. New integrated CI evidence pending; no independent Phase 02 reviewer or merge authorization.

### Historical: Post-integration merge counterexample investigation
0f844bd collected all 34 items, 33 passed / 1 failed fast (73.70s), locked baseline 2478 passed and candidate 2511 passed / 1 failed. Native focused Windows 4/5, seven of eight Windows shards passed. Same three-branch implementation repair failed in Linux and Windows; one paired run reported flaky replay. Both historical newline variants are retained. Reproduction at exact Phase 01 feature head 4d4b6b51 (tree identical to merge 65492705; downloaded Actions checkout artifact 16881411567): fixture used identical timestamps for propose and accept. With UUID tie-break placing accept before propose, the subsequent branch implementations referenced the propose event, not accept; accepted snapshot was the only committed baseline, so the common proposed snapshot was missing from Git history and MergeEvidence correctly refused. Instrumented replay showed the missing base lookup, not mismatched union logic. With strictly increasing setup clock, first 13 of 24 local actual-Git combinations passed (all tested orders, repair modes and line-ending settings); local command timed out before remaining combinations. Add explicit ancestry assertions, preserve all original checks and two minimized examples, rerun full matrix. Separate finding: under identical injected event timestamps, random event-ID ordering may select the wrong journal predecessor (observed, possible production clock collision; not fixed or waived here). Requires separate production design/review authorization; retain failure-closed evidence. No product code changed. Native and complete CI still required.
