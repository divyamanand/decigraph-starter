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
