# Phase 03 worker independent review

## Scope and provenance

Reviewed PR #3 candidate `aae632fc36165969907d05a3027e61e0cddafedc`, compared with the prior reviewed head `d0ff92c3ccbaef05836105a16b2640d80a56b7bd`. The fixed implementation and tests verified in a clean detached worktree are `8dc12ba886281474c6e641e3fbab79e23d671fba`; this report-only commit follows it. A commit cannot include its own hash. Fixes are `e42823dbd979c20b0a2cd3ebd99d85abcbc7b10a` and `8dc12ba886281474c6e641e3fbab79e23d671fba`. No journal, transaction, lifecycle or approval internals were changed. This is not authorization to merge or integrate.

The previous report's local commits were unavailable on GitHub. The candidate reconstructs the Unicode fix and mixed-domain oracle from that report; it is not the original unpublished test source. The prior report's full-suite result was not from an immutable revision. The clean run below addresses that limitation for this candidate's fixes.

## Findings and reproductions

### High: partial worker response accepted as successful — fixed

On the candidate, substituting a child that returns `{"memory_limit_bytes":805306368,"result":{"status":"SAT","coverage":"declared_complete","authoritative":false}}` caused `run_isolated("verify", "{}")` to return SAT despite missing the witness and other normal fields. A similarly incomplete `base`/`proposed` response with `comparison_complete:true` was accepted as a complete simulation. This is a malformed transport response, not evidence that Z3 itself returned a false SAT. It could mislead consumers if a defective child emitted such a response.

`e42823d` validates required status-specific report fields and the comparison structure, and forbids a complete comparison containing UNKNOWN. Missing fields fail closed to UNKNOWN/incomplete. Regression tests use a real substituted child for both minimal reproductions. This is structural validation of the local child protocol, not verification of a malicious child's assertions or a security boundary.

### High: parent output cap checked only after disk write — fixed

With `MAX_OUTPUT_BYTES=128`, replacing the child with one writing 1,048,576 bytes caused the candidate's parent to return `output limit exceeded` only after its temporary output file had grown to 1,048,576 bytes. The normal Linux worker sets `RLIMIT_FSIZE` and its encoder bounds output, but the parent did not enforce its cap against a defective child, and the portable paths lack that OS cap.

`e42823d` reads at most the cap plus one byte from a pipe, terminates and reaps an overproducing child, and returns UNKNOWN. The regression repeatedly sends a megabyte with a 128-byte cap and verifies the child cannot reach its post-write marker and slots remain available. Request spooling uses a bounded input temporary file; stdout no longer grows a temporary file. The reader and process are still subject to OS scheduling, and this does not limit arbitrary files opened by a child or descendants.

### Low: malformed error envelope mistaken for input error — fixed

A substituted child returning `{"memory_limit_bytes":805306368,"error":{"bogus":1}}` raised `CompileError` with the stringified object. It was not an actual input validation error and should have failed closed as a malformed response. `8dc12ba` requires a string error without a simultaneous result; the regression confirms UNKNOWN. Genuine worker-reported validation errors remain `CompileError`.

### Residual: deployment isolation and packaging

Linux uses `RLIMIT_AS` in the child and a per-child file-size cap; neither is a security sandbox nor a global memory/CPU budget. Input reading, request encoding/spooling, process creation, and response handling in the parent are not all covered by the worker wait deadline. The two-slot semaphore is per interpreter, not per host. The timeout kills and waits for the direct child, not an arbitrary process tree; descendants retaining inherited pipes can outlive it. Native crashes, resource pressure, process-launch delays, inherited descriptors, and concurrent callers need further host-level control before an untrusted service deployment. The deadline tests cover a child stalled in injected stages, not arbitrary kernel or filesystem hangs.

On non-Linux platforms the implementation reports no enforced hard memory limit and strict policy refuses the request. This review simulated the platform branch on Linux; it did not execute native Windows or macOS jobs or validate their process APIs. Linux limit setup failure and inherited stricter caps were tested with actual subprocesses. RLIMIT_AS is virtual address space, not RSS. The 768 MiB value is not a worst-case capacity determination.

Z3 remains an unconditional native dependency for all installations. The locked hashes and Linux installation were checked, not artifact provenance or every platform's wheel/source build. A minimal future packaging option is a separately documented formal extra with a clear error when absent; it changes install and CI contracts and needs owner approval. No dependency strategy change was made here.

The previously reported F1 causal journal issue and Phase 02.1 remain external, unverified integration blockers. Coverage and snapshots remain caller assertions, with no approval binding. Owner approval and a trusted adapter remain prerequisites to authoritative integration.

## Independent oracle and boundary checks

The reconstructed oracle enumerates 32 combinations of two Booleans, two enum choices and four integer representatives, and all 127 nonempty subsets of seven formulas. Independent predicates identify exactly `c0,c1,c2` and `c3,c4,c5,c6` as the minimal cores; the solver's returned core is checked independently, simulation finds both, and each pair of the first core is satisfiable. The earlier report's original unpublished test used a different formula construction and 16 assignments; the matching core IDs do not make the sources identical. This finite oracle does not prove arbitrary formulas correct.

Actual child tests exercise ordinary verification, repeated deadline/crash/oversized output, slot release, malformed and incomplete results, invalid Unicode and oversized input, transport failure, policy refusal, and Linux allocation beyond the cap. Instrumented real worker children mark entry into parse, solver dispatch, simulation dispatch and output before being stalled, then return UNKNOWN on timeout; Linux checks that each direct PID no longer exists. These tests do not prove the deadline interrupts every possible internal parsing, compilation or encoding operation. Setting RLIMIT failure was injected in a child and yielded UNKNOWN without claiming enforcement; a real inherited 256 MiB cap remained in force. The isolated direct library APIs and both oracle paths were exercised by the formal suite.

A separate installed CLI check ran SAT, UNSAT, and incomplete-coverage snapshots and observed exit codes 0, 1, and 2 respectively. It hashed 476 existing files under `.decisions` before and after all three calls; bytes matched. The MCP suite uses an in-memory client, checks actual registered calls, and compares existing decision and journal bytes. Those checks do not cover every error or filesystem race. The package was installed in a fresh venv and child invocation used Python `-I`; no source edits occurred during the fixed-revision tests.

## Execution

Linux x86-64, Python 3.12.14, uv 0.10.0 via `uvx --from uv==0.10.0 uv`, Z3 5.5.0. Commands below use that uv executable in a clean detached checkout at `8dc12ba886281474c6e641e3fbab79e23d671fba`:

- `uv lock --check`: exit 0; `uv sync --locked --extra dev`: exit 0.
- `uv run --locked --extra dev python -m pytest tests/property -k formal -q --hypothesis-seed=20260303`: exit 0, 29 passed, 34 deselected.
- `uv run --locked --extra dev python -m pytest tests/test_mcp_server.py -q`: exit 0, 10 passed.
- `uv run --locked --extra dev python -m pytest -q`: exit 0, 2543 passed, 9 skipped, 6 deselected, 6 xfailed in 785.59 s. The checkout remained clean and unchanged at the tested commit.
- An earlier full run on `e42823d` was intentionally interrupted after 51 passes when the additional malformed-envelope defect was fixed; it is not claimed as a completed suite.

Single end-to-end observations on the fixed commit, including child launch, parse, transport and result handling, while other tests were running: 100-constraint verify SAT 1407 ms; 1,000-constraint verify SAT 1239 ms; 100-constraint same-snapshot simulation SAT 1003 ms; 1,000-constraint verification with 1 ms solver timeout UNKNOWN 995 ms; duplicate-key input error 602 ms. The worker deadline includes a 3-second startup allowance; the solver UNKNOWN is not evidence that the wall deadline fired. These values are illustrative only and do not establish latency distributions or worst-case limits.

## Assessment

The verified fixes close the reproduced response-validation and parent-output failures for the exercised direct-child paths. Experimental read-only use on Linux has stronger resource containment, but authoritative lifecycle integration remains blocked by Phase 02.1, trusted provenance and owner approval. Native Windows/macOS behavior and broader adversarial resource controls remain unverified. Do not treat this review as a security sandbox certification or merge approval.
