# Phase 03 independent review

## Scope and revisions

- Reviewed PR head: `d0ff92c3ccbaef05836105a16b2640d80a56b7bd`.
- Development base: `bc2caaa43b37ec275e79e972f12aa4f89bdb0dbb`.
- Fix: `99826ad75c921cd05c0791956e9ea2d2aa7100b8`.
- Final implementation and test commit: `cb41b9337c8004c65720a314aa53adb5f89dfdf7`. The subsequent report-only commit does not change the implementation. A Git commit cannot contain its own hash.
- Review was performed in a separate worktree; no lifecycle, journal, transaction, approval digest, or Phase 02.1 code was changed. PR #3 was not merged.

## Findings

### Low: malformed Python string escapes formal input error contract — fixed

At the reviewed head, `parse_snapshot('\ud800')` raised `UnicodeEncodeError` while encoding the string, before its JSON error handler. This is invalid Unicode input and should be reported as `CompileError`, like invalid UTF-8 bytes. Reproduced directly on the reference implementation. The CLI and MCP guards catch `ValueError` (the parent of `UnicodeEncodeError`), so this reproduction does **not** establish a CLI or MCP crash. Commit `99826ad` handles encoding errors and adds a regression in `tests/property/test_formal_constraints.py`. The targeted test passed after the fix.

### High, external blocker: authoritative integration is not ready

The handoff identifies the Phase 02.1 F1 causal-journal defect as unresolved. This review did not reproduce or repair it. The snapshots here are caller supplied, their provenance and coverage are assertions, and they are not bound to approvals. Do not use SAT, coverage, or simulation results as authorization or proof about repository state. Lifecycle integration remains blocked on resolving and independently verifying that dependency and approving an integration design.

### Medium, residual: resource isolation is insufficient for untrusted callers

The 4 MiB JSON cap, structural limits, and Z3 cooperative timeout are useful but do not impose a process memory limit or a hard end-to-end deadline. Parsing, model construction, symbol creation, compilation and explanation occur outside the solver timeout; repeated conflict enumeration can multiply cost. The 10,000 symbol limit and enum domains of up to 128 choices can expand significantly. No adversarial peak-memory or denial-of-service benchmark was performed. Hard worker isolation and end-to-end budgets are needed before exposure to untrusted inputs.

### Medium, residual: dependency and platform coverage

Z3 is an unconditional pinned native dependency, affecting installation of all users, including those not invoking formal features. `uv.lock` records hashes and the local locked install and lock check passed. This does not prove artifact provenance or installation on every supported platform; this review ran Linux x86-64 only. Published wheel platform and glibc requirements, and availability of source-build prerequisites where no wheel applies, remain deployment constraints. The handoff's earlier Windows/macOS evidence applies to its stated tested revision, not this review's final commits.

No other correctness defect was confirmed in the exercised cases. This is not a proof of correctness for all expressions or snapshots.

## Independent checks and limits

The added `tests/property/test_formal_independent_review.py` enumerates all combinations of two Boolean values, two enum labels and four integer representatives. For seven assertions it independently checks all 127 nonempty subsets and identifies exactly two minimal cores: `c0,c1,c2` and `c3,c4,c5,c6`. The representatives include both integer tails and the only exceptional integers, so they cover this particular formula family. The returned Z3 core was independently unsatisfiable; the simulation enumerated exactly both cores; every pair of the three-constraint core was independently satisfiable and verified SAT. Existing properties also exercise bounded integer witnesses and cores, Boolean truth tables, and small minimal subsets. These are finite cases, not general proofs.

A mutation control replaced implication with conjunction at runtime, without changing the checkout. With seed `20260303`, the existing Boolean truth-table property failed as expected: rules `[(eq, False, False), (eq, False, True)]` are satisfiable but the mutation returned UNSAT. Exit 1 was expected for this mutation run. Other proposed mutations (UNKNOWN, dropped assertions, name conflation, misattribution and truncation) were not independently mutation-tested; the existing suite does contain direct forced-UNKNOWN and bounded-enumeration checks. The original property run used the local `dev` Hypothesis profile (40, 40, and 30 examples), not the 80-example CI profile claimed for a different environment. Its random seed was not captured; the later affected suite used seed `20260303`.

Review of the full diff covered compiler type and dimensional checks, rational conversion, generated internal symbol names, assertion tracking, simulation core enumeration and identity, CLI/MCP paths, dependency lock and workflow. Existing tests exercise already-inconsistent baselines, new and resolved cores, incomplete search, enum isolation, read-only paths, duplicate keys and actual in-memory MCP invocation. They do not exhaust all combinations of removed constraints, revision/declaration changes, solver UNKNOWN at every enumeration step, invalid UTF-8, deeply nested inputs, oversized literals, MCP schemas or repository byte preservation across every error path. No semantic equivalence is established by syntactic conflict identity. Unconstrained model-completed witnesses can be arbitrary. Multi-platform native behavior was not independently retested.

## Execution evidence

Linux x86-64, Python 3.12.14, uv 0.13.9, Z3 5.5.0. The handoff specified uv 0.10.0; this review used the available newer uv, so it does not replicate that exact toolchain.

- `uv lock --check`: exit 0; `uv sync --locked --extra dev`: exit 0.
- `uv run --locked --extra dev python -m pytest tests/property/test_formal_constraints.py -q --hypothesis-show-statistics`: exit 0, 11 passed on the reference code.
- `uv run --locked --extra dev python -m pytest tests/property/test_formal_constraints.py tests/property/test_formal_independent_review.py tests/test_mcp_server.py -q --hypothesis-seed=20260303`: exit 0, 22 passed after the fix.
- `uv run --locked --extra dev python scripts/benchmark_formal.py`: exit 0, all nine expected SAT/UNSAT statuses. For 5,000 decisions, sparse/dense/conflict totals were approximately 2016/1046/931 ms and peak RSS 117844/109520/93604 KiB. Concurrent tests affected these single observations; they are not performance guarantees or worst-case bounds.
- The initial new-oracle collection failed because of an incorrect test-module import; corrected to a package-relative import before the passing run. The intentional implication mutation failed as described above and did not modify repository files.

- `uv run --locked --extra dev python -m pytest -q`: exit 0, 2525 passed, 9 skipped, 6 deselected, 6 xfailed in 648.03 s. This run started on the reference checkout before the fix and new test were committed; files changed while it was running, so it is not a clean single-revision run and did not collect the new oracle. The separate affected-suite run above verifies the final implementation and oracle. A redundant non-property run was interrupted after 149 passed and 1 skipped; it is not a completed suite.

## Readiness

The isolated engine is suitable for further experimental review of caller-supplied snapshots, with explicit incomplete/UNKNOWN handling and no claim of authority. The finite oracle and regression results support only the exercised cases. It is **not ready for lifecycle or approval integration**: resolve the external journal blocker, establish a trusted snapshot/provenance adapter and binding design, implement appropriate resource isolation for the intended trust boundary, and obtain broader independent platform and adversarial coverage before making authoritative claims.
