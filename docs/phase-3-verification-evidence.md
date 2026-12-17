# Phase 03 — Verification evidence (2026-12-17)

## Tested candidate

- PR: https://github.com/divyamanand/decigraph-starter/pull/3
- Tested head: ffaeda625e560b770dc9c5c1b183df9603eb1db0
- Development base: bc2caaa43b37ec275e79e972f12aa4f89bdb0dbb
- Formal workflow: https://github.com/divyamanand/decigraph-starter/actions/runs/49870731210
- PR regression: https://github.com/divyamanand/decigraph-starter/actions/runs/49870731222
- Push regression: https://github.com/divyamanand/decigraph-starter/actions/runs/49870713938
- Decision review: https://github.com/divyamanand/decigraph-starter/actions/runs/49870731308

This is implementation-session evidence, not independent review. Results below apply to the tested head only.

## Dependencies and native formal tests

uv 0.10.0 resolved 75 packages including z3-solver 5.5.0.0 in run 49858259107 (job 153635730629). The generated lock blob fadeb0a617e7118662d952a0092b23ac3cd91e4f was committed in fea30d8d0bbfa50deef30bbaf29b0caabb623b09, matching the resolver's diff. The latest lock verification job 153679918923 passed; all three formal jobs installed from the committed lock.

| Platform (Python 3.12) | Job ID | Tests | Time |
|---|---|---|---|
| Linux | 153679918384 | 11 passed, 34 deselected | 4.03 s |
| Windows | 153679918168 | 11 passed, 34 deselected | 3.54 s |
| macOS | 153679917980 | 11 passed, 34 deselected | 3.83 s |

Three Hypothesis properties reached max_examples of 80, 40 and 30 respectively, 150 per platform. Independent bounded integer, Boolean and minimal-subset enumeration oracles are used by these properties. The dedicated suite includes the three-decision resource conflict and pairwise SAT checks, enum and unit handling, read-only CLI, existing/new/resolved conflict sets, and forced UNKNOWN. These tests are not a proof of correctness of every input.

## Benchmark (Linux job 153679918276)

Command: `uv run --locked --extra dev python scripts/benchmark_formal.py`. Each workload ran in a fresh process. The nine rows below are rounded from the workflow JSON output; the raw artifact is available in the formal workflow above.

| Decisions | Workload | Result | Build ms | Compile ms | Solve ms | Explain ms | Total ms | Peak RSS KiB | Core size |
|---:|---|---|---:|---:|---:|---:|---:|---:|---:|
| 100 | Sparse | SAT | 1.706 | 9.274 | 1.272 | 2.512 | 135.292 | 87204 | 0 |
| 100 | Dense | SAT | 1.503 | 9.074 | 1.210 | 0.295 | 27.155 | 78824 | 0 |
| 100 | Conflict | UNSAT | 1.567 | 8.920 | 0.960 | 0.281 | 27.078 | 78296 | 2 |
| 1000 | Sparse | SAT | 9.344 | 35.051 | 4.657 | 13.386 | 78.962 | 85936 | 0 |
| 1000 | Dense | SAT | 8.431 | 29.860 | 4.149 | 0.806 | 59.783 | 84172 | 0 |
| 1000 | Conflict | UNSAT | 8.893 | 28.253 | 2.151 | 0.296 | 55.757 | 82496 | 2 |
| 5000 | Sparse | SAT | 62.078 | 187.786 | 19.879 | 67.204 | 360.520 | 126236 | 0 |
| 5000 | Dense | SAT | 53.535 | 132.468 | 16.860 | 3.010 | 225.741 | 117832 | 0 |
| 5000 | Conflict | UNSAT | 55.440 | 113.009 | 7.040 | 0.332 | 192.235 | 101852 | 2 |

These are single observations, not percentiles. Total includes snapshot construction and initialization overhead, so it need not equal the displayed phase sum. Peak RSS measures the whole process. Simple synthetic linear workloads do not establish production latency, worst-case resource bounds, or repeated-simulation performance. No caching or solver partitioning is justified by this evidence alone.

## General regression finding

The PR Linux 3.11, 3.12 and 3.13 jobs each reported 2522 passed, 1 failed, 9 skipped, 6 deselected and 6 xfailed. Windows shard 8 reported 313 passed, 1 failed, 1 skipped, 2227 deselected and 2 xfailed; the other seven shards passed. The PR macOS job was cancelled; the push macOS Intel job reported the same counts and failure as Linux.

The sole observed failing test in those inspected logs was `tests/test_mcp_server.py::test_tools_are_listed_with_read_only_hints`: the exact expected registry still listed 14 tools rather than the expanded 16. Graph viewer, VS Code extension and decision review passed. No solver regression was observed in these logs. General CI is not green.

## Remediation under review

- bfc753e9cc16dcfa05078ce91177bccf1cfbdfc1 updates the exact MCP registry and checks read-only, idempotent and closed-world annotations, adding actual client verification and simulation tests.
- 734b9d60c2161ba027068db176cfa5eb17015e96 adds the MCP registry and formal client tests to locked native CI.
- b10ce6166d9fa47fbb28d20fccf879777d7a4455 strengthens immutability tests with a real existing decision and journal.
- New tests check SAT, UNSAT, focused full-snapshot search, incomplete coverage, invalid JSON, existing/new conflicts, truncated enumeration and unchanged authoritative bytes.

Fresh regression and locked native CI must pass before closing this remediation. No results for those changes are claimed in this evidence record. Phase 02.1 and independent review remain outstanding; do not merge or bind constraints to approval digests without owner approval.
