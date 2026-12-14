# Phase 1.1 remediation and final verification

The previous revision passed the combined performance gate but push CI lost its native macOS job before checkout. Commit `8ee74c4` changes only `.github/workflows/ci.yml`. The final head and its run links are recorded in the [PR #1 description](https://github.com/divyamanand/decigraph-starter/pull/1) after checks complete. Keep the PR in draft pending independent review.

### macOS capacity correction

The two native macOS jobs at 0cd709c both passed after approximately ten minutes in the queue. At 59a041b [push job 152004611923](https://github.com/divyamanand/decigraph-starter/actions/runs/49388117174/job/152004611923) waited from 20:43:03 to 20:58:03 UTC on Dec 14 without a runner (ID zero, empty steps). GitHub again explicitly flagged ARM64 capacity and failure to acquire a runner. PR macOS passed, completing 15 of 15 PR checks. This third push cancellation prompted a change. Push uses the [standard Intel macOS 26 pool](https://github.com/actions/runner-images#available-images) with four cores and 14 GB RAM, free on this public repository. PRs retain macOS ARM64. Both require the same native Python 3.12 installation and complete pytest invocation. This distributes simultaneous jobs across two pools. It cannot guarantee future availability. No larger paid runner or alternative latency gate was adopted.

## Same-VM verification at 59a041b

Commit `59a041bbb91813afe64364f394a0f715d47302fd` adds this report at `docs/reviews/phase-1-remediation-final-verification.md`. Synthetic PR merge `adf8c9532fdba2beea6190acfabe6055d726f68d` used the original target. GitHub reported no conflicts.

[Push CI](https://github.com/divyamanand/decigraph-starter/actions/runs/49388117174) and [PR CI](https://github.com/divyamanand/decigraph-starter/actions/runs/49388132201) passed all Linux Python versions (3.11, 3.12, 3.13), eight Windows shards and aggregate, viewer (eight tests) and editor (11 units, 10 integration). [Decision review](https://github.com/divyamanand/decigraph-starter/actions/runs/49388132343) passed. [Resolver and locked suite](https://github.com/divyamanand/decigraph-starter/actions/runs/49388117183) passed on the first attempt, unchanged lock digest as below. Locked tests including CLI, MCP, governance and integrity gave **2,460 passed, nine skipped, six deselected and six expected failures** in 283.18 s. The same exceptions as the checkpoint apply. Local locked focused selection on this SHA gave **288 passed, one native octopus skip** in 80.71 s.

### Final benchmark environment and results at 59a041b

[Combined scale job](https://github.com/divyamanand/decigraph-starter/actions/runs/49388117183/job/152004763834) passed 12/12 primary tests over three alternating pairs, 96/96 fixture-specific reads and 8/8 supplementary tests, all at the original thresholds. Baseline and candidate each qualified. Both the `phase1-scale` and `phase1-supplemental-scale` artifacts contain raw per-invocation logs, JUnit XML, RSS, host snapshots and qualification results. The primary artifact includes the summary JSON. The table below uses the logged samples, in seconds except RSS. Warm reads have no prefix.

One Ubuntu 26.04 VM, image 20261129.15.1, kernel 7.0.0-1020-azure, AMD EPYC 9V74, four available x64 cores, normal scheduling, observed 2,596–3,732 MHz. One-minute load 1.05–1.44 before invocations. About 14.6 GiB available RAM, no observed 10-second memory pressure. The initial CPU quota was unavailable, throttle counter zero. Both paths reported ext2/ext3 via statfs and 93 GB free initially. Initial I/O pressure was nonzero. Empty-process Python startup took 11.19–11.57 ms. Git 2.56.1, Python 3.12.16, NetworkX 3.5, same package digest as the checkpoint. Both began without package bytecode and retained it after first use. No cache override. Supplementary Git identity preflight passed.

| Operation | Baseline samples | Candidate samples | Baseline median / worst | Candidate median / worst | Median Δ |
|---|---|---|---:|---:|---:|
| validate | 5.0780, 5.1255, 5.0883 | 5.1742, 5.1123, 5.1081 | 5.0883 / 5.1255 | 5.1123 / 5.1742 | 0.47% |
| verify | 3.5001, 3.4879, 3.4647 | 3.5468, 3.6143, 3.5465 | 3.4879 / 3.5001 | 3.5468 / 3.6143 | 1.69% |
| review | 5.9305, 5.9483, 5.9505 | 5.9811, 5.9862, 6.0007 | 5.9483 / 5.9505 | 5.9862 / 6.0007 | 0.64% |
| status | 1.5951, 1.5766, 1.5923 | 1.5650, 1.5893, 1.5567 | 1.5923 / 1.5951 | 1.5650 / 1.5893 | -1.72% |
| list | 0.8950, 0.8894, 0.9003 | 0.8060, 0.8242, 0.8138 | 0.8950 / 0.9003 | 0.8138 / 0.8242 | -9.07% |
| search | 0.9834, 0.9575, 0.9840 | 0.8658, 0.8620, 0.8671 | 0.9834 / 0.9840 | 0.8658 / 0.8671 | -11.96% |
| why | 0.9244, 0.9438, 0.9311 | 0.8289, 0.8168, 0.8167 | 0.9311 / 0.9438 | 0.8168 / 0.8289 | -12.28% |
| hook | 0.4770, 0.4852, 0.4858 | 0.3950, 0.4012, 0.3906 | 0.4852 / 0.4858 | 0.3950 / 0.4012 | -18.60% |
| accept | 1.0985, 1.1156, 1.1023 | 1.0662, 1.0682, 1.0665 | 1.1023 / 1.1156 | 1.0665 / 1.0682 | -3.25% |
| comment | 0.5425, 0.5367, 0.5306 | 0.4417, 0.4486, 0.4456 | 0.5367 / 0.5425 | 0.4456 / 0.4486 | -16.97% |
| first (cold indexes) | 0.7640, 0.7368, 0.7428 | 0.6929, 0.7010, 0.7090 | 0.7428 / 0.7640 | 0.7010 / 0.7090 | -5.62% |
| propose | 0.7497, 0.7493, 0.7414 | 0.7015, 0.7064, 0.6929 | 0.7493 / 0.7497 | 0.7015 / 0.7064 | -6.37% |
| cold validate | 6.3729, 6.3847, 6.4843 | 6.4013, 6.4826, 6.4366 | 6.3847 / 6.4843 | 6.4366 / 6.4826 | 0.81% |
| cold verify | 3.5680, 3.5393, 3.5534 | 3.7987, 3.6481, 3.7194 | 3.5534 / 3.5680 | 3.7194 / 3.7987 | 4.67% |
| cold review | 5.8746, 5.9270, 5.9471 | 5.9948, 5.9375, 5.9544 | 5.9270 / 5.9471 | 5.9544 / 5.9948 | 0.46% |
| cold status | 2.8267, 2.8409, 2.8269 | 2.8651, 2.7993, 2.8530 | 2.8269 / 2.8409 | 2.8530 / 2.8651 | 0.92% |
| cold list | 0.9020, 0.8974, 0.9036 | 0.8091, 0.7972, 0.8172 | 0.9020 / 0.9036 | 0.8091 / 0.8172 | -10.30% |
| cold search | 0.9648, 0.9505, 0.9644 | 0.8916, 0.8622, 0.8667 | 0.9644 / 0.9648 | 0.8667 / 0.8916 | -10.13% |
| cold why | 0.9296, 0.9302, 0.9321 | 0.8216, 0.8129, 0.8221 | 0.9302 / 0.9321 | 0.8216 / 0.8221 | -11.67% |
| cold hook | 0.9623, 0.9689, 0.9276 | 0.8521, 0.8412, 0.8408 | 0.9623 / 0.9689 | 0.8412 / 0.8521 | -12.59% |
| Peak RSS KiB | 191584, 191640, 191444 | 192404, 192136, 192500 | 191584 / 191640 | 192404 / 192500 | 0.43% |

| Supplementary test | Baseline seconds | Candidate seconds | Original limits in seconds |
|---|---|---|---|
| Proposed 5,000, status / list / search / why / validate | 1.44 / 0.82 / 0.84 / 0.82 / 3.93 | 1.42 / 0.71 / 0.76 / 0.72 / 3.98 | 8 / 8 / 8 / 8 / 20 |
| Bulk acceptance 4,000 | 27.9 | 28.4 | 45 |
| Review 3,800 accepted | 28.9 | 29.5 | 30 |
| Import 5,000 / review / repair | 8.0 / 5.7 / 2.6 | 7.8 / 6.0 / 2.3 | 30 / 15 / 15 |
| Peak RSS KiB over the four tests | 336848 | 339988 | Observed only |

Write medians improved across both instrumented primary runs relative to their own baselines. Warm verify and review were 1.69% and 0.64% slower here. The bound content and merge provenance checks remain enabled. Small differences cannot be assigned to individual functions from these wall times. The accepted-review margin was only 0.5 s. This passes the required sample on this host and leaves exposure to slower hosted hardware. No retry, budget adjustment or CPU-based sample exclusion was used.

## Scope and delivery

This execution covers [PR #1](https://github.com/divyamanand/decigraph-starter/pull/1), `feat/networkx-graph-engine` into `claude/happy-mccarthy-blv1kb`. It is technical verification before the second independent review. No independent closure or merge authorization is implied.

| Revision | Commit |
|---|---|
| Original baseline and target | `c8220208af057fa4218d3c2dce4acf9be910216e` |
| Independently rejected | `2ac075e6c3bc920553b4eae10a94539b08228206` |
| Starting feature head | `55a4bcdbbbc86297e207fb855ae6580e989e7c36` |
| Instrumented checkpoint | `0cd709c683b3c002fd9eb477d2290aa49c5c5155` |
| Checkpoint synthetic PR merge | `d5c2d97099f09beadd12b6e69e7f2304b7e10e6a` |

GitHub and remote branch checks agreed before implementation. The original report was available in the workspace at `docs/reviews/phase-1-independent-review.md`. We examined the PR history and comments, architecture notes, security model, frozen objective, ten remediation commits, CI definitions, evidence scripts and scale assertions. Implementation, platform diagnosis, profiling and targeted remediation checks used separate worktrees. No original baseline commit, canonical record or latency assertion was changed. No Phase 2 dependencies were added.

### Changes pushed

| Commit | Files and purpose |
|---|---|
| `8a5453d` | `src/decigraph/graph/builder.py`, `tests/test_graph.py`. Group canonical IDs while serializing the index. The differential test checks all relation types, both directions, a duplicate, an isolated node and a missing endpoint against NetworkX. An import guard failed before the change. |
| `69f9276` | `.github/workflows/networkx-verification.yml`, `scripts/benchmark_host.py`, `tests/test_benchmark_host.py`. Record each environment, command outcome, memory and JUnit results. Fail on incomplete or skipped cases and differing package fingerprints. |
| `7262a56` | `src/decigraph/meta_index.py`, `src/decigraph/journal_index.py`, `tests/test_index_encoding.py`. Encode temporary advisory JSON in one write. Test Unicode, reload, format parity, failed replacement and cleanup. |
| `5110846` | `scripts/scale_evidence.py`, `scripts/summarize_scale.py`, `tests/test_scale_evidence.py`. Persist every healthy read duration before the budget assertion. Reject inconsistent or invalid samples. |
| `0cd709c` | Verification workflow, scale plugin and tests, `docs/networkx-phase1.md`. Check both supplemental warm-up and measured reads, including the historical baseline, without editing baseline tests. |

### Why the hosted runs differed

The earlier [successful primary run](https://github.com/divyamanand/decigraph-starter/actions/runs/49273068247/job/151596579426), [first attempt](https://github.com/divyamanand/decigraph-starter/actions/runs/49345280607/job/151851470409) and [second attempt](https://github.com/divyamanand/decigraph-starter/actions/runs/49345280607/job/151937634870) all logged Ubuntu 26.04 image 20261129.15.1, Python 3.12.16 and NetworkX 3.5. Each used a single locked installation per pair series, original limits and B-C / C-B / B-C order. Each recorded 96 successful read health checks. The only change from the earlier successful primary head to 55a4bcd configured Git for a separate supplementary job.

| Primary job | Per-pytest wall time | Passed / 12 | First write median B / C | Propose median B / C | Accept median B / C |
|---|---:|---:|---:|---:|---:|
| 151596579426 | 63–67 s | 12 | 0.682 / 0.764 | 0.683 / 0.758 | 0.995 / 1.099 |
| 151851470409 | 75–80 s | 11 | 0.796 / 0.957 | 0.873 / 0.901 | 1.216 / 1.322 |
| 151937634870 | about 105 s | 0 | 1.095 / 1.219 | 1.090 / 1.221 | 1.648 / 1.829 |

B means baseline, C means candidate. Times are seconds. In the first attempt baseline why took 1.000487937 s, over the strict one-second limit. In the second, the same immutable baseline slowed substantially across reads and writes. Changes in both revisions moved together across the six executions, including when order reversed. Separate supplemental jobs were much steadier. The [corrected supplemental run](https://github.com/divyamanand/decigraph-starter/actions/runs/49345280607/job/151937637382) passed all eight executions. The earlier missing Git identity is separate from latency.

**The hosted pool has not consistently met baseline budgets.** This is evidence of variation between executions on different hosts. Prior logs lack CPU model, delivered CPU time, pressure and I/O data to isolate throttling, storage, frequency or neighboring load. No specific hardware cause is proven. A run that misses the baseline remains failed even when the candidate is faster. This verification does not normalize away an absolute miss.

No dedicated benchmark runner is configured in the repository workflows. The repository runner inventory API returned HTTP 403, so private capacity is unknown. We kept the existing standard hosted class and acquired no paid capacity. If a dedicated runner becomes necessary, the owner must confirm its availability, isolation, cost and comparability before changing the measurement environment.

### macOS diagnosis

Both previous [push](https://github.com/divyamanand/decigraph-starter/actions/runs/49345280650) jobs 151851294341 and 151937644289 waited exactly 901 seconds (17:15:11–17:30:12 and 19:11:04–19:26:05 UTC on Dec 14). Neither had a runner name, a nonzero runner ID or any steps. The GitHub check annotations said “The job was not acquired by Runner of type hosted even after multiple attempts” and cited macOS arm64 capacity constraints. Log downloads returned 404. This establishes an infrastructure acquisition failure before checkout. The [PR job](https://github.com/divyamanand/decigraph-starter/actions/runs/49345299465/job/151851358745) did acquire a runner and passed 2,452 tests.

The matrix disables fail-fast, has no concurrency group, predecessor job or explicit macOS timeout. Windows has its own timeout. Verification cancellation is scoped to a separate workflow. Actions administration settings were unavailable with this token. Changing concurrency or treating cancellation as success would not address acquisition. We preserved both native macOS gates and did not rerun either workflow for luck.

## Profiling and optimization

### Original 5,000-decision write profile

Linux, two shared cores, Python 3.12.14, same 55a4bcd locked dev environment (NetworkX 3.5), detached c8220208 and 55a4bcd checkouts. Generated one seed with tests/scale_repo.py, 5,000 decisions and 500 related_to edges. Used independent fixture copies, isolated cache directories and per-revision setup proposals matching tests/test_scale.py:297–307. The benchmark labels the first measured write cold, although the setup proposal has already populated advisory indexes. Each measured command used a fresh Python process with its own revision's src first on PYTHONPATH, cProfile and the arguments and actors in tests/test_scale.py:335–346. Candidate sequence first, then baseline. All eight processes exited 0. The table measures one profiled run per revision in seconds. Wall time includes startup and saving profiles, CPU sums child user and system time. Host contention and profiler overhead preclude latency comparisons or budget verdicts here.

|Write|c8220208 wall / CPU|55a4bcd wall / CPU|55a4bcd graph rebuild|Of which NetworkX import|55a4bcd metadata refresh|55a4bcd journal refresh|
|---|---:|---:|---:|---:|---:|---:|
|First propose|4.264 / 4.212|7.061 / 5.147|1.556|0.301|0.792|0.435|
|Propose|11.615 / 4.856|8.847 / 6.324|1.917|0.347|1.279|0.782|
|Comment|7.847 / 3.258|2.713 / 2.290|0.988|0.396|0.128|0.308|
|Accept|14.847 / 8.323|8.716 / 7.907|1.507|0.294|1.366|0.319|

Times by function are cumulative wall seconds. Calls overlap, especially metadata refresh inside graph regeneration. Both revisions regenerated graph.json once per action. On 55a4bcd the four record_projections calls took 0.335, 0.353, 0.400 and 0.298 s, almost entirely importing NetworkX. Baseline never imported it. Generated adjacency can be serialized directly from canonical edge records without changing computational graph operations. GraphIndex.to_json took 0.590, 0.536, 0.387 and 0.480 s. Preserve deterministic ordering, atomic replacement and content.

Both revisions made 3/3/2/7 metadata refreshes and 500/500/500/1,500 edge reads, with 23,839/23,843/18,842/43,858 directory-entry stats. The candidate parsed only 1/3/1/5 Markdown records. Its journal index save took 0.299/0.531/0.201/0.216 s and metadata index save 0.476/0.654/0/0.377 s. In a separate three-pair StringIO probe on actual seed caches, serializing with json.dumps then writing yielded identical bytes and reduced median CPU from 43 to 28 ms (journal) and 56 to 39 ms (metadata). This trades temporary memory for speed. Retain all invalidation checks and avoid sharing mutable state across lock boundaries. On accept, the single-decision conflict screen and read-before-signing coverage cost 2.187 and 2.360 s. Preserve both checks.

Candidate lock entry totaled at most 9 ms per command. The index cache fingerprint took at most 1 ms and SHA-256 construction at most 4 ms. Git subprocess wrappers took 10–137 ms per command. No approval snapshot lookup or bound_approvals verification ran in this fixture. The candidate accept constructed a vote binding inline (service/service.py:1701–1710), used two text_digest calls versus baseline's one, together under 1 ms, and serialized one journal event in 3 ms. Inline vote creation was not independently timed. No conclusion about historical approval replay cost follows from this simple write fixture.

### After optimization

A third run with the same profiler, seed and Python executable used the final production sources. It completed all four writes. Wall / CPU seconds were 9.208 / 5.855, 7.129 / 4.565, 9.025 / 5.570 and 12.094 / 7.770. The graph serializer no longer loaded NetworkX on this fixture. Journal saves took 68, 36, 54 and 96 ms. Metadata saves took 150, 505, 0 and 38 ms. The same counts of entry stats, refreshes and edge reads remained. Host contention was severe enough that one profiled comment spent 5.3 seconds in JSON graph encoding alone. Absolute budget decisions use the original benchmark in hosted CI. The profiling evidence identifies eliminated work, without establishing an end-to-end speedup by itself.

**Safety decisions.** The export retains sorted adjacency, registry direction, duplicate-ID collapse and both buckets for dangling endpoints. It never supplies input to authorization. Traversals still use NetworkX. Advisory cache encoding temporarily allocates the encoded string, about 2.1 MiB for journal heads and 1.2 MiB for metadata on this fixture. Signatures, cache invalidation, canonical reads, locking, replacement, vote binding, policy lookup and merge replay are unchanged. Sharing mutable snapshots across the pre-accept screen, locked write and subsequent coverage report could hide a concurrent change. We rejected that approach, skipping graph regeneration and trusting advisory hashes. Full validation and export consistency take priority over timing.

### Reproduction

Use separate clean worktrees at the indicated commits and the candidate environment from `uv sync --locked --extra dev`. For call attribution, generate a 5,000-decision fixture with `tests/scale_repo.py` and initialize the feature proposal and per-repository cache as in `tests/test_scale.py:297–307`. For each write at lines 335–346, launch the same fresh interpreter with `PYTHONPATH=<revision>/src`, its fixture actor, and `-m cProfile -o <operation>.prof -m decigraph` in front of its CLI arguments. Use the new proposal ID for comment and accept. Compare cumulative times in pstats and count imports. For the actual gates, follow `.github/workflows/networkx-verification.yml` without cProfile. The setup proposal runs before the first timed write in both revisions.

The primary benchmark checks cold validate, verify and review under 15 s, warm validate, verify and review under 15 s, status, list and search under 2 s, why and hook under 1 s and propose, comment and accept at most 1.5 s each. The first write has no separate threshold. Each primary iteration runs both original tests and checks all 16 read invocations. The summary rejects missing or duplicate measurements, invalid timings, invalid RSS and incomplete health. The wrapper separately checks expected JUnit counts, process exit codes, matching dependency fingerprints and positive RSS. GNU time records maximum per-process resident KiB, not aggregate process-tree memory. Timing evidence cannot turn a failing pytest exit into success. The supplemental pairing retains the original four tests and limits, including the actual 45 s bulk-accept assertion despite the older test name.

### Local comparison against the remediation starting point

After the local test selection finished, three alternating unprofiled pairs compared 55a4bcd to 0cd709c on the same 5,000-decision seed with clean independent copies and per-run caches. All 24 write subprocesses exited zero. These are targeted measurements on the shared Linux host, separate from the absolute GitHub acceptance gate. Times are seconds.

| Write | 55a4bcd samples | 0cd709c samples | Median before / after | Worst before / after | Median change |
|---|---|---|---:|---:|---:|
| first | 2.681, 2.389, 1.832 | 1.745, 1.680, 1.616 | 2.389 / 1.680 | 2.681 / 1.745 | -29.7% |
| propose | 5.137, 2.236, 1.741 | 2.191, 2.942, 1.407 | 2.236 / 2.191 | 5.137 / 2.942 | -2.0% |
| comment | 2.031, 1.272, 0.974 | 1.459, 1.118, 1.021 | 1.272 / 1.118 | 2.031 / 1.459 | -12.2% |
| accept | 2.563, 3.470, 2.717 | 3.400, 2.798, 2.049 | 2.717 / 2.798 | 3.470 / 3.400 | +3.0% |

The local host missed several absolute budgets on both revisions. Those samples cannot qualify the release.

## Remediation evidence

### Focused remediation checks at `55a4bcdbbbc86297e207fb855ae6580e989e7c36`

This was targeted verification in a detached Linux worktree, separate from the original independent review. Locked CPython 3.12.14, NetworkX 3.5, Git 2.56.1 and Node 24.22.3. No production changes.

```bash
uv sync --locked --extra dev
.venv/bin/pytest -ra -q tests/test_{approval_provenance,merge_provenance,journal_topology,aa1_merge_repair,ab1_merge_dropped,ac3_merge_status,impact_engine,impact_lifecycle,review_impact,export,networkx_engine,z8_fair_lock,scale_evidence,aa5_correct_trivial,ac5_correct,y4_correct,z2_correct_guardrails,validate_quorum}.py
(cd vscode && npm ci --no-audit --no-fund && npm run test:unit)
```

Python results were 245 passed, 1 skipped in 249.70s. Editor units compiled and passed 11/11, including all three request-ordering tests. No local extension-host result because `xvfb-run` was absent. The integration test at `vscode/test/integration/extension.test.ts:83–94` asserts select, clear and missing-selection recovery through the receiver. Consult exact-head hosted execution for E3. F-03 unit coverage includes late successes, late failures, stale fallback, refresh and disposal.

- **C-01, A1, C-02**. In addition to the committed provenance tests, replayed the two original Git reproductions with genuine votes, unchanged predecessor hashes, PR review and fresh clones. Rebinding both signoff digests to “Forbid Redis” now raises `accepted_without_quorum`, `approval_provenance_missing` and `merge_unjustified`. Substituting one parent for a union raises `merge_unjustified` and retains `merge_dropped_change`. Both fail the tamper gate. Temporary controls confirmed that two successive punctuation corrections preserve quorum. Malformed correction prior text and a legacy vote missing its exact historical blob both fail closed. The first unpinned run expected an additional quorum code but got only the provenance error in those two cases. Pinning base and approval commit dates around the fixture events (Nov 18 and 20, 2026) gave both errors with unchanged assertions, 3/3 controls passed. The committed positive legacy test checks PR and clone when exact bytes exist. Four additional topology variants (missing predecessor, self-loop, duplicate file hash, duplicate event ID) each invalidated a previously admissible merge. Committed tests exercise circular claims, mutually dependent merges, ambiguous writes, forged local notes, nested and dropped changes.
- **Native octopus**. The skip at `tests/test_aa1_merge_repair.py:295–302` catches any nonzero merge exit. In this run a separate `GIT_TRACE` probe recorded exit 2 and a same-file content conflict from `git merge-index -o git-merge-one-file -a` without invoking the configured DeciGraph driver. The probe passed its failure-diagnosis assertions. Sequential three-branch tests at lines 153–212 cover staged repair, a single repair with three inputs and forged ancestry. An additional temporary test used the real driver's sequential union tree and `git commit-tree` with the three original tips, then checked three real Git parents, three repair inputs, all three implementation hashes, no verification errors or warnings in a fresh clone, and an empty second repair plan. It passed. This covers downstream three-parent semantics. Native strategy success remains unverified.
- **B1, B2, F-01, F-02, F-04**. Assertions check both conflict orientations, no onward conflict propagation, blocked replacement, retired prerequisites at acceptance and in a simulation, writer exclusion and one snapshot across history/status, and exact mismatch ID. A separate rendered Markdown check with an unchanged conflict and edited endpoint returned two “Revalidate conflict endpoint” lines and zero claims that the relationship changed.
- **D1, D2, A2, C-03**. A 4,000-event converging fixture forbids per-tip traversal. Seeded nearest-write comparisons cover malformed graphs. The cycle test requires 1,999 blockers, full witness expansion and JSON under 1 MB. SCC tests now consume the production witness. The lock failure regression checks ticket cleanup and retry.
- **E1, E2**. Tests reject crashed and empty results across eight commands, a direct crashing CLI, missing metrics, duplicate operations and NaN. Additional summary controls rejected zero RSS and a missing command after first accepting complete evidence. These checks test measurement integrity. Actual latency and memory require separate benchmark runs.

### Instrumented checkpoint rerun

At `0cd709c6`, the complete focused Python selection above plus `tests/test_{graph,benchmark_host,index_encoding,cli,mcp_server}.py` gave **288 passed, one skipped in 130.41 s**. The sole skip was the native octopus case. The committed graph, provenance, lifecycle, correction, lock, export, command health, cache and summary assertions ran together. An earlier selection covering invalidation, hand edits, deletion, failed cache replacement and byte parity passed nine tests. Earlier selections overlap with the exact candidate and are not added to its total.

| Finding | Direct verification target |
|---|---|
| C-01 | `test_approval_provenance.py`, `test_validate_quorum.py`. Content/actor/time, linear and merged approvals, exact historical bytes and correction controls. |
| A1 | `test_journal_topology.py`, `test_merge_provenance.py`. Descendant, ambiguous, cyclic and malformed inputs rejected. |
| C-02 | `test_merge_provenance.py`, `test_ab1_merge_dropped.py`, `test_ac3_merge_status.py`. Replay, one-parent substitution, arbitrary output, dropped contributions and forged notes. |
| B1 | `test_impact_lifecycle.py`, `test_impact_engine.py`. Replacement conflicts revalidated without conflict propagation. |
| F-01 | `test_export.py`. Writer interleaving and snapshot consistency across status, history and impact. |
| D1 | `test_journal_topology.py`. Shared nearest-write resolution and seeded malformed-history comparisons. |
| E1 | `test_scale_evidence.py`. Crash control with and without plugin, empty output and supplemental warm-up failures. |
| B2 | `test_review_impact.py`, `test_impact_engine.py`. Unavailable targets at acceptance and hypothetical additions. |
| C-03 | `test_z8_fair_lock.py`. Open failure releases ticket, immediate retry succeeds. |
| D2 | `test_impact_engine.py`. Compact shared cycle map and on-demand witness expansion. |
| E2 | `test_scale_evidence.py`, `test_benchmark_host.py`. Incomplete and malformed evidence, failed children and skipped cases rejected. |
| E3 | `vscode/test/integration/extension.test.ts`. Real message receiver, selection, clear and recovery. |
| F-02 | `test_export.py`. Edited record reports its journal mismatch. |
| F-03 | `vscode/test/unit/graphRequests.test.ts`. Stale responses, fallback, clear and disposal. |
| F-04 | Rendered Markdown control plus `test_review_impact.py`. An unchanged conflict link calls for revalidation. |
| A2 | `test_networkx_engine.py`. Production SCC diagnostics and witness tests. |

## Hosted checkpoint at 0cd709c

[Verification](https://github.com/divyamanand/decigraph-starter/actions/runs/49385067789) used Python 3.12.16 and NetworkX 3.5. Resolver and locked install passed with no drift, lock SHA-256 `99659c43beb37e4d4714f9850dde37a3e9c49336f8beda2471389f970c35c92f`. Locked regression passed 2,460 tests, skipped nine (eight agent-policy cases and the native octopus strategy), deselected six scale cases and reported six expected failures for contradiction language. [Decision review](https://github.com/divyamanand/decigraph-starter/actions/runs/49385081900) passed. [Push](https://github.com/divyamanand/decigraph-starter/actions/runs/49385067673) and [PR](https://github.com/divyamanand/decigraph-starter/actions/runs/49385081921) each passed Linux Python 3.11, 3.12 and 3.13, all eight Windows shards, Windows aggregate, viewer and editor checks. Viewer had eight passes, VS Code had 11 unit and 10 integration passes.

### Primary checkpoint

[Primary job](https://github.com/divyamanand/decigraph-starter/actions/runs/49385067789/job/151994079761) passed all 12 tests and all 96 checks. The table gives seconds in revision order except for the RSS row. Unqualified read labels are warm. Δ compares candidate median with baseline median. This sample removed the earlier double-digit write overhead. Verification and review still do additional provenance and snapshot work. These differences are within budget and the sample cannot isolate each contribution.

| Operation | Baseline samples | Candidate samples | Baseline median / worst | Candidate median / worst | Median Δ |
|---|---|---|---:|---:|---:|
| hook | 0.3890, 0.3981, 0.3891 | 0.3150, 0.3183, 0.3343 | 0.3891 / 0.3981 | 0.3183 / 0.3343 | -18.18% |
| list | 0.6629, 0.7548, 0.6914 | 0.5888, 0.5905, 0.6677 | 0.6914 / 0.7548 | 0.5905 / 0.6677 | -14.59% |
| review | 4.3185, 4.4538, 4.4732 | 4.5480, 4.6439, 4.6361 | 4.4538 / 4.4732 | 4.6361 / 4.6439 | 4.09% |
| search | 0.7123, 0.7519, 0.8291 | 0.6375, 0.7681, 0.6787 | 0.7519 / 0.8291 | 0.6787 / 0.7681 | -9.74% |
| status | 1.1343, 1.1869, 1.1546 | 1.1157, 1.1001, 1.1770 | 1.1546 / 1.1869 | 1.1157 / 1.1770 | -3.37% |
| validate | 3.7998, 3.7803, 3.8860 | 3.6649, 3.6993, 3.9075 | 3.7998 / 3.8860 | 3.6993 / 3.9075 | -2.64% |
| verify | 2.5296, 2.6575, 2.6236 | 2.6988, 2.6468, 2.7170 | 2.6236 / 2.6575 | 2.6988 / 2.7170 | 2.87% |
| why | 0.6992, 0.7110, 0.7007 | 0.6646, 0.6119, 0.6534 | 0.7007 / 0.7110 | 0.6534 / 0.6646 | -6.76% |
| accept | 0.9852, 0.8917, 0.8975 | 0.8867, 0.8537, 0.8895 | 0.8975 / 0.9852 | 0.8867 / 0.8895 | -1.21% |
| comment | 0.4890, 0.4352, 0.4335 | 0.3610, 0.3688, 0.3689 | 0.4352 / 0.4890 | 0.3688 / 0.3689 | -15.26% |
| first (cold indexes) | 0.6744, 0.6119, 0.6104 | 0.5598, 0.5787, 0.5747 | 0.6119 / 0.6744 | 0.5747 / 0.5787 | -6.09% |
| propose | 0.6682, 0.6044, 0.6023 | 0.5647, 0.5694, 0.5757 | 0.6044 / 0.6682 | 0.5694 / 0.5757 | -5.79% |
| cold validate | 5.0275, 4.7529, 4.8143 | 4.7720, 4.7125, 4.8419 | 4.8143 / 5.0275 | 4.7720 / 4.8419 | -0.88% |
| cold verify | 2.6250, 2.6126, 2.6218 | 2.7426, 2.7941, 3.0084 | 2.6218 / 2.6250 | 2.7941 / 3.0084 | 6.57% |
| cold review | 4.4673, 4.4795, 4.5108 | 4.5974, 4.4285, 4.5742 | 4.4795 / 4.5108 | 4.5742 / 4.5974 | 2.12% |
| cold status | 2.1365, 2.2021, 2.1451 | 2.0480, 2.0402, 2.1124 | 2.1451 / 2.2021 | 2.0480 / 2.1124 | -4.52% |
| cold list | 0.6611, 0.7286, 0.6775 | 0.6033, 0.5865, 0.6351 | 0.6775 / 0.7286 | 0.6033 / 0.6351 | -10.96% |
| cold search | 0.7159, 0.8139, 0.7411 | 0.6545, 0.6418, 0.7579 | 0.7411 / 0.8139 | 0.6545 / 0.7579 | -11.68% |
| cold why | 0.6848, 0.7205, 0.7256 | 0.5968, 0.6731, 0.6413 | 0.7205 / 0.7256 | 0.6413 / 0.6731 | -11.00% |
| cold hook | 0.7003, 0.7095, 0.7704 | 0.6308, 0.6299, 0.6889 | 0.7095 / 0.7704 | 0.6308 / 0.6889 | -11.10% |
| Peak RSS KiB | 191820, 191760, 191776 | 192788, 192680, 192844 | 191776 / 191820 | 192788 / 192844 | 0.53% |

### Supplementary checkpoint

[Supplementary job](https://github.com/divyamanand/decigraph-starter/actions/runs/49385067789/job/151994079654) passed six of eight. These are single samples in seconds.

| Original workload | Baseline | Candidate | Result |
|---|---|---|---|
| 5,000 proposed, status / list / search / why / validate | 2.04 / 1.17 / 1.20 / 1.18 / 5.78 | 2.00 / 1.03 / 1.08 / 1.04 / 5.76 | Both passed |
| 4,000 bulk acceptance | 36.6 | 37.1 | Both under 45 |
| 3,800 accepted review | 38.7397 | 39.7058 | Both failed strict 30 |
| 5,000 import / review / repair | 11.4 / 8.4 / 3.5 | 11.2 / 8.7 / 3.6 | Both passed |
| Peak RSS KiB by revision | 334708 | 343244 | Maximum over four tests |

Both jobs used Ubuntu 26.04 image 20261129.15.1, x64, four available CPUs, about 14.6 GiB available memory, no reported memory pressure and package fingerprint `ccc27c838da19c52f2b256b48b10a049db6c1157fed8dc5c490c60de65395569`. CPU quota was unavailable. Primary ran on an Intel Xeon 6973P-C at observed 3,600–4,200 MHz with empty Python startup of 8.91–10.48 ms. Supplementary ran on an AMD EPYC 7763 at 2,445–2,645 MHz and 12.84–13.34 ms. Different workloads prevent isolating CPU effects. A shared image label does allow distinct hardware. Both suites now share one VM and installation, eliminating that difference within a run. Variation between runs remains possible.

The checkpoint failed acceptance. Commit `11cb2fd` changes `.github/workflows/networkx-verification.yml` and `docs/networkx-phase1.md`. It keeps separate artifacts and both sets of absolute assertions. The supplementary step runs even on primary budget failure after successful setup. A local shell simulation injected a first baseline failure, recorded all six invocations in order and retained exit 1 for primary and 0 for supplemental. YAML parsing and bash syntax checks passed. This simulation only verifies orchestration.

Both native ARM64 macOS jobs at this checkpoint acquired runners after roughly ten minutes in the queue and reached pytest. This supports keeping the existing architecture and complete platform matrix. The correction targets benchmark comparability. There is no platform exemption or cancellation override.
