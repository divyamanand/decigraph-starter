# Phase 02 — initial execution checkpoint

Pinned Phase 01: a2ddab9ef1f6e076af47e8c8421def1d437f69fb (newer than requested reference). 150 existing Python test modules, 72 production Python modules. Full Git bundle obtained from Actions run 49240447511. Focused pre-change baseline: 131 passed, 8 skipped, 3.13s on Python 3.13 (local runtime not locked). Previous Phase 01 locked run at 6d2f5f49: 2396 passed, 9 skipped, 6 xfailed, 6 deselected, as recorded in PR #1. Exact pinned full regression pending at audit time.

## Audit and classification
- Retain named graph/cycle, lifecycle, journal, signing, CLI/MCP, correction, rollback and review regressions, long-chain/scale benchmarks and compatibility cases.
- Supplement test_networkx_engine, test_impact_engine, test_impact_lifecycle, test_graph, test_edges, test_schema with independent reachability and record roundtrips.
- Existing seeded random tests in networkx_engine (same-library cycle oracle), journal_topology, overlap and impact_engine are retained pending verified parity. No randomized coverage removed yet.
- Stateful model initially restricts to two-person quorum, self-approval denial, proposal amendment/rejection and unauthorized agent acceptance. Expand to other lifecycle transitions after execution.
- Integrity includes pointer-walk lineage, missing predecessors, record mismatch/deletion, and injected partial writes. Explicit signing, forged events, merge repair, policy history, duplicate identities, correction and sponsorship regressions remain authoritative until generated coverage is expanded.
- Merge has actual isolated Git branch union and independent fixed-point cycle attribution. Further tampering/deletion/conflict and repair generators pending.
- No production algorithms changed. No security guarantee weakened.

## Profiles and commands
Install via uv sync --locked --extra dev after committing the resolver-generated lock. Until then the dedicated workflow resolves the candidate lock, uploads it and runs focused tests. HYPOTHESIS_PROFILE=dev (40 examples/15 stateful steps), ci (80/20, deterministic), deep (500/50, non-deterministic with example database). Deadlines disabled because filesystem and Git IO varies; CI job timeout bounds total execution. No global health check suppression. Run python -m pytest tests/property -q --hypothesis-show-statistics. Persist minimized counterexamples as ordinary regression tests; use printed reproduction blobs with the matching Hypothesis version. These are budgets, not measured counts.

## Open gates
Actual resolver output and tests, independent review, remaining model operations, adversarial cases and final Phase 01 rebase. Do not merge. No independent reviewers available in this session yet.

## First verified CI checkpoint
Head f1c74b3752e6086c3b84641748803dd4b14a58a3, Actions run 49241645844, job 151489356321. uv 0.10.0 lock resolution, check and locked dev install succeeded; resolved Hypothesis 6.173.3. 13 property test items passed in 15.14s, 926 passing generated cases/sequences (80 state-machine sequences, 10 actual Git merge cases, 36 exhaustive rollback cases); 115 invalid generator draws, no failures. State-machine operation count not instrumented yet. State-machine call 8.48s, real Git cycle property 4.04s. Local independent exhaustive 3-node graph smoke: 512 graphs, 4,608 candidate edge checks; actual Git union and quorum smoke passed. No production counterexample from this initial run. Resolver lock artifact SHA256 174924c726b7bfc131e989dc7e621528073efe400cea07865ed4a980995caecc; pending exact transfer to branch.
 
Second checkpoint expands the state machine to confirmation, deprecation, correction, implementation, link/unlink and supersession; tests independent hypothetical supersession, policy sponsorship, approval binding, rollback reporting, malformed records, duplicate events, journal forks and actual Git tampering/old-vs-new cycle attribution. New cases require execution before claiming coverage established. Existing regressions retained. Deep run opt-in via workflow dispatch or a branch push with [deep] in its commit message; normal CI remains the fast profile.

## Second verified CI checkpoint and locked dependency
Head c745209fd822eab7f62bbc0bd60424f0feb9f0c7, Actions run 49242362739, job 151491730858: 22 property items passed in 24.29 seconds, 1,459 passing examples/sequences, 123 invalid draws, zero failing examples. Includes 160 state-machine sequences, 48 real Git cases and 51 rollback fault-injection cases. Actual state-machine operation totals were not instrumented; example counts must not be interpreted as operation counts. Resolver-generated uv.lock transferred exactly: Git blob bbede99a6d29298610ebeaa2621bc3efa04becee, verified against CI's git hash-object output before updating the branch. The dedicated workflow now requires the committed lock to pass uv lock --check and uv sync --locked --extra dev, with no automatic re-resolution. No production counterexamples observed; this is bounded evidence, not a proof. No independent reviewer or final Phase 01 revision available yet. Existing randomized tests retained. Deep profile and complete regression matrix remain gates.
