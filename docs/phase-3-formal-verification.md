# Phase 03 — Formal verification design and isolation boundary

Base: bc2caaa43b37ec275e79e972f12aa4f89bdb0dbb. Experimental, not authoritative.
Do not merge or bind formal assertions to approvals until F1 is resolved and owner authorizes the boundary.

## Audit

- schema.py: Decision schema 1.4, revisions, status, Scope, text_fields/text_digest and Signoff.content_hash. Preserve until approved integration.
- service/service.py: lifecycle, policy, locks and unit of work; no changes in isolated phase.
- graph/impact.py and graph/lifecycle.py: retain existing NetworkX impact and supersession; later use effective snapshot adapter.
- graph/merge.py, candidates.py and overlap.py: retain heuristic and structural findings, don't use them to select the solver input.
- review.py: worktree/ref states, journal replay and review policy. Formal contradictions will be an independent advisory finding, not a waiver or a replacement for integrity.
- serialize.py: add formal result serialization after interfaces are reviewed.
- verify.py, journal_index.py, service/journal.py: F1 isolation boundary; unchanged.
- cli.py: separate verify-constraints and simulate-constraints from existing verify command.
- mcp_server.py: follow existing READ_ONLY annotation and guard.
- pyproject.toml: Python >=3.11, Pydantic 2, NetworkX 3.5+, Hypothesis in dev extra. Existing uv.lock remains authoritative for base dependencies.
- .github/workflows/ci.yml: existing Python and native Windows shards, graph UI and VS Code; Phase 03 has separate experimental solver check.

## Technology

Z3 Python API (MIT): https://github.com/Z3Prover/z3
Documentation: https://microsoft.github.io/z3guide/programming/Z3%20Python/Introduction/
Candidate wheel release: https://pypi.org/project/z3-solver/5.5.0.0/ (Dec 5, 2026).
Published Linux x64 wheel requires glibc 2.27+, ARM64 glibc 2.38+, macOS 13+, Windows x64/ARM64/32-bit wheels.
The core dependency is pinned in pyproject.toml and uv.lock using actual resolver output. Locked native formal CI passed on Linux, Windows and macOS for the tested candidate; see the verification evidence below.

Default fragment: quantifier-free Boolean and linear mixed integer/rational arithmetic. Fresh Z3 context per request, tracked assertions, bounded timeout and expression depth/node counts. Exact Fraction conversion; no floats, executable strings, SMT-LIB input, division operators or arbitrary nonlinear terms. Finite enums and membership are implemented; bounded cardinality remains follow-up work. Solver timeout is not a hard process memory or wall clock sandbox: add input byte caps, worker isolation and resource budgets before exposing to untrusted callers. Incremental solving and caching are deferred.

## IR and semantics

formal_model.py owns an experimental version 1 input. Fully qualified symbol names are case sensitive, with no implicit aliases or scope resolution. Symbol declarations are globally unique per supplied snapshot; intentionally shared symbols express cross-scope dependencies. Numeric quantities normalize to bytes or seconds, dimensionless counts are integers; rationals are exact. Mixed numeric sorts promote to rationals; incompatible dimensions and Boolean/numeric mixing are rejected. Multiplication permits a literal coefficient only, one operand dimensionless. No arbitrary two-variable multiplication.

Each constraint has a unique stable ID, source decision ID/revision, scope, description, source statement, kind and draft/reviewed metadata. Each declared decision has a coverage state. The caller owns the supplied snapshot; neither reviewed nor complete means approved or authentic. An eventual authoritative adapter must derive provenance and coverage from verified Git-tracked records, not caller assertions. An empty or partially encoded snapshot can be SAT while coverage is incomplete.

All kinds are hard conjunctive assertions in this increment. A capability is not inferred from a label; a conditional requirement must contain explicit implication. Missing information remains unconstrained. The compiler sorts assertions and symbols by ID and returns one core, not all minimal cores. Solver witness values are canonical units, and model completion may assign arbitrary values to unconstrained variables.

Example: declare app.replicas (int, scalar) and app.total_memory (rational, GiB).
- D1: replicas >= 3.
- D2: total_memory >= replicas * 2 GiB. This is a linear lower-bound formalization of a fixed minimum per replica, not a general variable-times-variable resource model.
- D3: total_memory <= 4096 MiB.
Every pair is SAT; the triple is UNSAT. Changing the last limit to 6 GiB yields SAT. The dedicated native formal tests exercise this example.

## Next gates

1. Resolve and test candidate dependency. Complete schema coverage for enums, canonical serialization, invalid input boundaries and independent oracle tests.
2. Add pure hypothetical snapshot comparison. A single core does not characterize all conflicts; use bounded conflict enumeration or explicitly report incomplete comparison, including when baseline is UNSAT.
3. Add read-only CLI/MCP for supplied snapshots, then derive effective snapshots from repository records after F1 and planning approval.
4. Bind formal representation to approval digest; ensure accepted revisions cannot silently change and agent authority is unchanged.
5. Advisory PR reporting, full locked regression, benchmarks for 100/1000/5000 decisions and independent review.
Independent review remains pending; initial benchmark evidence is recorded separately.


## Second implementation increment

- Z3 pin is declared in the core project dependencies. Dedicated CI runs uv lock, uv lock --check, emits the actual diff and uploads the resolved lock. The generated lock was retrieved through the actual CI diff, committed, and verified by a later locked CI run.
- Finite enumeration declarations use sort enum and a nonempty distinct choices list. An enum literal uses op enum, name equal to its declared symbol, and value equal to one choice. Domains are per symbol, not implicitly shared by identical labels. Membership uses op in and at least two operands. Witness values use the original labels.
- Compare two fully supplied hypothetical snapshots with bounded inclusion-minimal conflict enumeration. A baseline UNSAT does not suppress independent new conflicts. Conflict identity includes stable constraint ID, decision ID, expression and referenced symbol declarations (choices sorted). A changed expression/domain is a distinct core identity, not a proof of semantic difference or global consistency. Resolved means an old exact core identity is absent, not necessarily that the affected decisions have become consistent.
- The comparison checks at most max_checks per snapshot and uses a cooperative time budget per snapshot; compilation and process memory are not hard-bounded by this timeout. UNKNOWN, incomplete search or budget exhaustion never establishes absence of conflicts. Reports include direct changes, conflict scopes and source constraints; repository-derived NetworkX impact and code paths await snapshot integration.

### Read-only usage

    decigraph verify-constraints --snapshot current.json --json
    decigraph verify-constraints --snapshot current.json --decision d1 --json
    decigraph simulate-constraints --base-snapshot current.json --proposal proposed.json --json

A focused verification still checks the complete supplied snapshot. CLI code 0 is SAT with declared complete coverage (and complete comparison for simulation); code 1 is UNSAT or an input error; code 2 is UNKNOWN or incomplete. None grants approval. MCP verify_formal_constraints and simulate_formal_constraints accept JSON strings, not repository paths, and return structured results. Input limit is 4 MiB; duplicate JSON keys are rejected. Files and authoritative journals are not written.

The expanded tests include exhaustive truth tables, independent enumeration of minimal cores, finite enum domains, malformed JSON, exact arithmetic and forced UNKNOWN. CI execution evidence for the tested candidate, exact benchmark results and the MCP registry regression remediation are recorded in [Phase 03 verification evidence](phase-3-verification-evidence.md). Fresh CI for the remediation is still required.


## Independent review remediation and resource boundary

The supplied [independent review](phase-3-independent-review.md) is preserved as received. GitHub could not locate the review's local fix and final implementation SHAs 99826ad and cb41b933; they are not claimed to have been cherry-picked. Instead, the Unicode error contract fix was reproduced (e6dff6a), regression tests added (82a0923), and a separate mixed Boolean/enum/integer oracle reconstructed from the documented 127-subset experiment (893944b). The reconstructed test is not the original Codex source. A clean native and full regression run is required on the updated branch.

The CLI and MCP now dispatch raw bounded snapshot bytes to a fresh Python worker process. Parsing, model validation, compilation, solver checks, minimal-core enumeration, and result serialization take place inside that process. Direct in-process library calls to verify_constraints and compare_snapshots are trusted low-level primitives, not the isolation boundary.

- At most two active child workers per parent process; saturation returns UNKNOWN without spawning.
- Per input: 4 MiB raw limit. Transport request cap: 12 MiB. Serialized output cap: 16 MiB. CLI accepts regular files rather than arbitrary stream paths.
- Verification wall deadline: requested timeout plus 3 seconds; comparison: twice the per-snapshot timeout plus 3 seconds. The timeout bounds the child communication/execution, including parsing and explanation, with OS-dependent process creation/termination overhead. The parent input transport and its own parsing overhead are not covered by a hard global deadline.
- Linux: 768 MiB per-worker hard virtual address-space cap (or a stricter inherited cap), core dumps disabled, file-size limit applied. Windows/macOS: hard wall deadline and bounded transport, but no hard memory cap in this implementation. Successful reports explicitly disclose the enforced limit or its absence. Failure reports only claim a limit if confirmed.
- Set DECIGRAPH_FORMAL_REQUIRE_MEMORY_LIMIT=1 in the operator-controlled environment to refuse execution on unsupported platforms with UNKNOWN. A Linux worker that does not establish its cap also fails closed. The direct isolated API can require the cap explicitly.
- Timeout, worker crash, saturation, output overflow, malformed response and missing memory enforcement never produce SAT. Known malformed input remains a CompileError. A timed-out simulation reports incomplete enumeration, not absence of contradictions.
- This is resource containment, not a security sandbox. No public untrusted service exposure is authorized. Host-level request admission, aggregate CPU/memory controls, platform-specific hard limits and further adversarial validation remain relevant for such a deployment. The Linux memory cap is virtual address space, not RSS, and the 768 MiB starting value is not derived from worst-case data.

The added worker tests exercise actual child process deadlines, failure responses, input/output bounds, concurrency, strict memory policy and Linux allocation rejection. The locked native CI selects all formal property modules and actual MCP client contract tests. Results for this remediation are pending. Journal, lifecycle, transaction and approval digest code remains untouched; the Phase 02.1 and owner-approval gates are unchanged.
