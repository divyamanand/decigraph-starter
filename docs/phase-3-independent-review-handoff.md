# Phase 03 independent review handoff (isolated foundation)

Status: request for independent review; not a review report or a merge authorization.
PR: https://github.com/divyamanand/decigraph-starter/pull/3
Base: bc2caaa43b37ec275e79e972f12aa4f89bdb0dbb
Review the exact current PR head and record its full SHA. Phase 02.1 is not integrated; do not modify journal ancestry, lifecycle writes, approval digests, transaction mechanisms or merge the PR.

## Reproduce

On a clean checkout of the PR head, use Python 3.12 and uv 0.10.0:
```sh
uv lock --check
uv sync --locked --extra dev
uv run --locked --extra dev python -m pytest tests/property/test_formal_constraints.py -q --hypothesis-show-statistics
uv run --locked --extra dev python -m pytest -q
```
On Linux also run `uv run --locked --extra dev python scripts/benchmark_formal.py`.
Record exact commands, versions, exit codes, test counts, seeds and minimized reproductions.
Resolver evidence: Actions run 49858259107 job 153635730629, old blob bbede99, generated blob fadeb0a, committed in fea30d8d0bbfa50deef30bbaf29b0caabb623b09.
Earlier four formal tests passed on Linux and Windows; do not confuse that evidence with the expanded suite.

## Adversarial objectives

- Find malformed or ambiguous IR accepted by the compiler, numeric rounding, dimensional coercion, namespace collision, enum domain leakage, unconstrained witness misinterpretation, or invalid expressions causing unhandled errors.
- Use an independent enumerator for small bounded Boolean, enum and integer domains; validate witness values and each returned UNSAT core without treating Z3 as sole oracle. Check all pairs SAT but a triple UNSAT.
- Exhaustively enumerate minimal UNSAT subsets for small snapshots. Compare against simulation with independent existing/new/resolved conflict sets; include removed constraints, replaced revisions, symbol declaration changes, shared variables without graph edges, budget exhaustion, solver UNKNOWN and already inconsistent baselines.
- Attempt mutation controls: misclassify UNKNOWN, drop constraints, conflate symbols, change conditional semantics, misattribute cores, claim complete enumeration after truncation. Demonstrate which tests detect mutations, never falsify results.
- Test CLI exit codes, duplicate JSON keys, bounded input, invalid UTF-8, deep expressions, oversized literals, MCP registered schemas and actual invocation through an MCP client. Confirm repository bytes are unchanged on all read-only paths.
- Review timeout and memory limitations, compile/solve/explain timing measurements, platform packaging and locked dependency consistency.
- Identify any changes that could affect existing CLI/MCP clients, default tests, Git-native guarantees or governance even before integration.

## Known boundaries (not waivers)

The snapshot is supplied by the caller and is not authoritative. Coverage is declared, not proven. A complete search concerns only encoded constraints. Conflict identity is syntactic; changed formulas are not semantic equivalence proofs. Solver timeout is cooperative, not hard process isolation. No repository-derived impact, approval digest binding, PR enforcement or visualization integration yet. F1 causal journal defect remains an external high-severity dependency.

## Deliverables

A review report with exact SHA, environment, commands, test results, independent oracle results, findings by severity with minimal reproduction and file references, risk assessment, and recommended fixes. Distinguish verified behavior from hypotheses. Fix only isolated formal-engine defects in independently reviewable commits if authorized; preserve reproduction tests. Re-run affected tests and report residual risks. Do not claim full Phase 03 readiness or merge without owner approval.
