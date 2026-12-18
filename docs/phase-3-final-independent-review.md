# Phase 03 — independent integration review

## Scope and readiness

Reviewed reference `a614e336816b0f202f6826688e81b0f9c7e21640`, against Phase 02.1 base `60beedf2d02e7409516cd0d1e6bff02569938d9d`. Implementation and test revision: `b8628ad1d9c3df70f7a20b1b9034f3f324258c20`. This report is a subsequent documentation-only commit; a commit cannot embed its own hash. The final branch SHA is available from `git rev-parse HEAD` and PR #3. The original assessment and its limits are retained below; the later final governance verification and current merge conditions are recorded at the end of this report.

## Findings and fixes

### High — shallow clones misstate provenance (fixed)

A depth-one clone containing current decisions and journal files could return a formal committed snapshot with historical policy replay marked checked even though earlier policy and approval history was absent. Reproduction: create and accept a formal decision, commit it, make a later empty commit, clone with `git clone --depth 1 file://…`, and call `read_committed_snapshot` on the clone. At the reference this returned a snapshot rather than failing; the new regression failed with “DID NOT RAISE”. `71398d6f1324e1cdcb507dc10e3d879bde80fbd8` refuses committed formal provenance in shallow repositories. Fetch complete history before retrying. This conservative rule also refuses refs whose own reachable ancestry might be complete in a repository shallow elsewhere.

### Medium — shallow PR formal comparison presented as available (fixed)

A shallow repository can still have a merge base. Comparing `HEAD` with itself in the depth-one clone above produced a formal comparison even though the older history was truncated (`report.shallow` only reflected a missing merge base). The regression failed because the comparison had no top-level UNKNOWN status. `b8628ad1d9c3df70f7a20b1b9034f3f324258c20` makes the formal comparison UNKNOWN with incomplete coverage when the repository is shallow, without changing the governance verdict.

### Medium — schema 1.5 integration CI fixtures stale (fixed)

CI run 50125476913, Linux job 154558536799, reported 28 failures: 26 migration/schema fixture failures from assuming freshly written records use schema 1.4, plus two CLI argument ordering failures corrected earlier in `f850cba73a08489706d593493e2cfdc752e2f8b0`. `82f8fa5` updates the current schema fixtures to 1.5, preserves an explicit 1.4 old-client case, checks rejection of 1.6, and adds a 1.4-to-1.5 migration/digest check. This repairs tests; it does not establish general governance correctness.

### Medium — missing browser coverage (test added, execution blocked locally)

The existing Playwright suite had no formal-result browser test. `7c72cea` adds a browser test using a synthetic three-decision UNSAT payload: highlights, unchanged edge count, incomplete coverage, literal hostile source text, selection attribution, and stale clearing. It exercises rendering and message refresh, not production solver-to-browser end-to-end provenance. Local browser execution did not pass: the installed Chromium 156 returned `ERR_BLOCKED_BY_ADMINISTRATOR` for the suite's `file://` pages on all nine tests; Playwright's Chromium download returned HTTP 403 from the environment's network policy. The PR graph-viewer job must run this test successfully before merge.

## Review observations and limits

The legacy digest test reconstructs the prior JSON bytes independently for an unformalized decision; the migration regression additionally checks digest equality across 1.4-to-1.5 migration. These examples do not prove all legacy records. Existing integration tests cover global cross-decision constraints, four hypothetical operations, existing/new/resolved cores, pinned refs, unchanged repository bytes, actual CLI/MCP calls and advisory review/graph results. The focused tests are not exhaustive independent verification of all amendment, correction, repair, merge, supersession, import, bulk and agent paths, or every malformed/duplicate/legacy record, backdated policy, ref and lifecycle combination. Further independent adversarial review of those paths is required.

Local replay is not GitHub review authentication. Timestamps and incomplete or unavailable historical evidence limit policy replay. Conflict enumeration may be incomplete; UNKNOWN and incomplete coverage cannot establish consistency or approval. A graph core is one set, not all contradictions. Worker isolation remains limited: native Z3 is mandatory; macOS and Windows do not enforce the Linux hard memory cap; the worker is not a security sandbox and is not a public untrusted-service boundary. Prior worker and engine reviews cover their stated revisions only.

## Execution evidence


- Linux x86-64, kernel 6.18.64, Python 3.12.14, uv 0.13.9, Z3 5.5.0.0; locked dependencies. The handoff's workflow uses uv 0.10.0, so this is not identical toolchain evidence.
- On `b8628ad1d9c3df70f7a20b1b9034f3f324258c20`, `uv lock --check`, `uv sync --locked --extra dev`, and `uv run --locked --extra dev python -m compileall -q src tests scripts` exited 0. `uv run --locked --extra dev python -m pytest tests/property -k formal -q --hypothesis-seed=20260303` exited 0: 42 passed, 51 deselected. `uv run --locked --extra dev python -m pytest tests/test_schema.py tests/test_mcp_server.py tests/test_review.py tests/test_export.py tests/test_migrate.py tests/test_x20_migrate.py tests/test_service_core.py -q` exited 0: 81 passed.
- The depth-one snapshot and comparison regressions each failed on the unfixed code as described above; after fixes `tests/property/test_formal_repository.py tests/test_review.py -q` exited 0 with 24 passed during development.
- On `7c72cea3cad97c2e61f3acb1c61a50b7fe79ce2b`, VS Code `npm ci`, `npm run typecheck`, `npm run test:unit`, and `npm run package` exited 0 (11 unit tests passed). `xvfb-run -a npm run test:integration` exited 127 because xvfb-run is not installed. The intervening production changes concern repository provenance and review, so these are not a full final-revision extension integration run.
- On the same revision, `npx playwright test` with installed system Chromium and local configuration exited 1: 9 failures at `file://` navigation, blocked by the machine administrator. `npx playwright install chromium` exited 1 after HTTP 403. No browser test is claimed passing locally.
- Previous macOS Intel push job 153679860284, on candidate `ffaeda625e560b770dc9c5c1b183df9603eb1db0`, failed only `test_tools_are_listed_with_read_only_hints` (2522 passed, 1 failed, 9 skipped, 6 deselected, 6 xfailed); `bfc753e9cc16dcfa05078ce91177bccf1cfbdfc1` subsequently updated that registry expectation. This does not explain every later macOS job. At inspection, current PR runs 50128266707 (CI), 50128266796 (formal) and 50128266917 (decision review) on `b8628ad` were queued, including macOS and Windows. The handoff's later macOS failure remains unverified; do not infer it was fixed from this older log.
- Two initial full Python runs on `a614e33` and `7c72cea` were interrupted when subsequent fixes became necessary and are not passing evidence. The final full-suite result is recorded below.
- On the clean fixed revision `b8628ad1d9c3df70f7a20b1b9034f3f324258c20`, `uv run --locked --extra dev python -m pytest -q` exited 0: 2606 passed, 9 skipped, 6 deselected, 6 xfailed in 814.50 seconds. No tracked files were edited while it ran. The skips and xfails are part of that result, not passes.

## Original required next steps

At the time of the original review, the independent adversarial checks and current-revision platform results were outstanding. The subsequent verification and workflow results are recorded below. PR #3 remains open; the monitoring session must verify final-head CI and review state before merging.

## Final governance verification (reference 4e8f037)

The adversarial review inspected the decision service, digest and approval evidence replay, merge driver, committed snapshot adapter, and existing governance and lifecycle tests. Formalization is included in the content digest when present; proposal amendments clear approvals, accepted formal content cannot be amended or corrected, and replay will not carry a wording-only approval across a formalization change. Merge compares decision content before combining approvals. Import and bulk creation reset supplied approval and status metadata; bulk signoff applies the individual policy rules. Agent acceptance remains possible where explicitly allowed by policy and is flagged, with formal coverage reported as partial; it is not a human approval. Local replay does not authenticate external platform reviews.

Test commit `2dbeee6e805870fc30e4473d64b06f6107f0db74` adds adversarial checks for imported formal decisions with supplied approval metadata, agent bulk signoff, digest-bound bulk acceptance, divergent formal constraints at merge, replacement quorum and projection after supersession, duplicate identities and journal events, and corrupt journal data with a pinned earlier ref. Existing tests exercise stale vote replay and merge repair, correction, retirement, historical and backdated policy, shallow history, pinned refs, and the legacy digest and migration contract. No production defect was confirmed and no production code was changed. These tests are bounded examples, not proof against a malicious repository owner or unavailable external authorization.

On `2dbeee6`, `uv run --locked --extra dev python -m pytest tests/property/test_formal_repository.py -q` passed: 18 passed in 10.93s. The governance selection `tests/test_approval_provenance.py tests/test_aa1_merge_repair.py tests/test_ab3_bulk_accept.py tests/test_z6_bulk_import.py tests/test_service_approvals.py tests/test_service_lifecycle.py tests/property/test_governance_properties.py tests/property/test_lifecycle_operations.py` passed: 95 passed, 9 skipped, 1 deselected in 44.26s. One octopus merge test skipped because Git's octopus strategy did not invoke the merge driver; eight agent-approval cases skipped because agents cannot approve. The deselected case is a scale test excluded by project configuration.

GitHub workflow runs on `4e8f037209f17c863e3670ab158a9b7e2cabdd92`: Decision review 50131143913, Phase 03 isolated formal verification 50131144705, and CI 50131143956 all completed successfully. These results predate the test and report commits; the monitoring session must check CI on the final PR head. PR #3 was still a draft when inspected. A report commit cannot contain its own hash; the final head is available in the PR and Git history.

On `2dbeee6`, the historical-policy, correction, platform-approval and migration selection (`tests/test_ac4_policy_grandfathering.py tests/test_af4_audit_policy_time.py tests/test_review_policy.py tests/test_ac5_correct.py tests/test_y4_correct.py tests/test_approvals_check.py tests/test_migrate.py tests/test_x20_migrate.py`) passed: 116 passed in 43.20s. The complete configured Python regression, `uv run --locked --extra dev python -m pytest -q`, exited 0: **2611 passed, 9 skipped, 6 deselected, 6 xfailed in 752.23s**. The nine skips are described above; the six deselections are the configured scale exclusion, and the six expected failures concern existing contradiction-detection limitations. The only subsequent tracked change is this report.

**Governance verification gate: passed**, within the stated local replay and test coverage limits. No production fix was needed. **Merge readiness: conditional, not yet ready to merge**: CI must pass on the final pushed head, and the PR was still a draft at inspection; the monitoring session must verify the latest CI and applicable review/approval state. Do not merge as part of this verification.
