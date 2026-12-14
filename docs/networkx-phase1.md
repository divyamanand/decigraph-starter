# Phase 1: NetworkX migration — initial slice

Status: partial; not a release or completion sign-off. Base: c8220208af057fa4218d3c2dce4acf9be910216e (development branch, 213 commits ahead of main).

## Decision and rationale

Keep Git-tracked Markdown decisions and canonical JSON edges authoritative; generated graph.json is an export, not an input to security-sensitive decisions. Supersede the historical two-core-dependencies preference (docs/decisions.md, 2026-11-22) for this narrowly scoped graph dependency. Do not change identity, canonical edge digests, journal, approval quorum, locks, or transaction semantics in this slice.

Use one transient simple directed or undirected projection per relationship. Canonical edge identity permits at most one edge of a given relation between a pair, so independent DiGraphs and Graphs preserve all relationship types without mixed-direction MultiDiGraph complexity. Never union depends_on and supersedes for DAG checks. Keep relationship registry as the domain authority. For validation only, preserve dangling endpoints as diagnostic nodes: structural errors are still reported independently before cycle checks. Future impact analysis must not silently treat missing decision records as valid decisions.

## Audit (initial, not exhaustive)

- graph/models.py and graph/relationships.py: retain canonical edge ID, schema and relationship rules.
- graph/repository.py and repositories/filesystem.py: retain Git-native persistence and atomic writes.
- graph/builder.py: currently creates outgoing/incoming/relation indexes. Redesign derived adjacency generation after confirming CLI, viewer and cache consumers; do not trust graph.json as input.
- graph/validation.py: replace iterative DFS and candidate reachability stack with NetworkX find_cycle and shortest_path; retain structural and lifecycle checks and issue codes.
- graph/merge.py: retain indexed component/path overlap and explicit conflict warnings; these are domain predicates, not graph connectivity.
- overlap.py and contradiction.py: retain scope and language semantics; graph reachability is not proof of contradiction.
- reachability.py: retain approval quorum set intersections; despite its name this is not graph traversal.
- service/lazy_graph.py: retain lazy record loading and strict read behavior; preserve separate candidate cycle check even if another cycle already exists.
- review.py, cli.py, mcp_server.py, action.yml, viewer: existing validator integration flows through unchanged API; full integration and impact entry points are still outstanding.
- trace.py: Git blame and trailer attribution are domain logic.
- tests/test_scale.py: 5,000-decision end-to-end benchmark must be run in a full checkout.

## Initial implementation

engine.py builds sorted per-relation projections and provides closed cycle witnesses and nonmutating candidate checks. Candidate witness is now a shortest path, not the previous DFS-selected path. Cycle witness is rotated to its smallest ID. One cycle witness per relationship is still the existing validator contract; multiple-cycle merge differencing needs a separate review. Canonical storage is unchanged. NetworkX 3.5–3.6.x supports the existing Python 3.11 CI floor; lock entry is manually derived from PyPI 3.5 artifact metadata, not resolver-generated in this environment. Verify with uv lock --check and regenerate using uv as needed.

## Verification

Isolated new engine tests: 8 passed in 1.48s, Python 3.13.5, NetworkX 3.6.1. No full checkout was available (container DNS denied GitHub). Tests were run on the new module in a minimal package, not against the repository's existing imports or governance suite. The locked 3.5 release has not been tested here. Three-run median synthetic chain timings (ms), excluding record parsing and storage:

| nodes | projection | acyclic check | candidate cycle path |
| --- | ---: | ---: | ---: |
| 5000 | 7.68 | 38.46 | 2.62 |
| 25000 | 52.36 | 498.32 | 20.06 |
| 100000 | 299.43 | 2260.42 | 96.63 |

No before/after speedup claimed. Independent reviewer agents were not available.

## Remaining

Complete review of current tracked decisions, all traversal consumers, and governance-sensitive merge behavior. Build a relationship-aware read-only impact engine with dependency paths, active/historical status rules, scope candidates, explicit requirement evidence and safe before/after simulation. Add service, CLI, MCP, CI and viewer integration, benchmark and test the full checkout, run independent reviews, and document findings. Do not implement future phases.

## Impact analysis slice

The pure impact engine uses sorted NetworkX BFS predecessor trees for deterministic shortest witnesses and linear-size explanation storage. It distinguishes upstream context from downstream impact. Only depends_on propagates transitively; conflicts_with triggers direct revalidation, related_to and supersedes supply context. Active means proposed or accepted; historical nodes remain traversable but are not revalidation targets. Scope overlap is a conservative candidate, not a contradiction. Only an explicit active dependency on a hypothetically removed record is marked invalidated. Supersession checks the candidate lifecycle edge and eligibility but does not redirect dependencies or persist a status change. Formal semantic verification is out of scope.

Interfaces: DecisionService.impact, CLI `decigraph impact ID --json`, and read-only MCP `decision_impact`. Use `--operation remove`, `--operation supersede --replacement ID`, or `--dependency ID`/ `--clear-dependencies` for a hypothetical change; `--scope-path` and `--scope-component` replace the corresponding scope lists. `--explain ID` reconstructs before/after dependency paths. No journal or decision write is performed. Service uses the action lock and strict source-record loading. Existing CLI/MCP tamper warnings remain active.

Verification: 15 isolated tests passed (1.78 s, Python 3.13.5, NetworkX 3.6.1); impact tests use lightweight record fixtures. Three-run median synthetic chain impact: 5,000 nodes 63.36 ms, 25,000 499.41 ms, 100,000 2,022.70 ms; excludes persistence and scope matching. Integration tests added for CLI, service and MCP, but not executed in this environment. Full repository clone blocked by DNS. No independent reviewers. Merge review impact reporting, viewer, generated adjacency migration, full governance suite, lock resolution and end-to-end scale benchmark remain outstanding.


## Continuation — PR #1 (not approved for merge)

### Repository-wide audit additions

- Decision relationship traversal: per-relation NetworkX projections; derived adjacency and incident edges use NetworkX edge views. Isolated nodes remain in the authoritative node map. Sparse record projections only materialize endpoints.
- Structural validation: strongly connected components per acyclic relation; one deterministic witness and every cyclic edge ID per component. Compare cyclic edge identities rather than witness paths or component membership. This catches a second disjoint cycle, a new chord inside an existing SCC, or a formerly acyclic bridge that becomes cyclic, and does not flag merely splitting an old SCC. No exponential enumeration of simple cycles in production.
- Impact: reverse dependency BFS, before/after predecessor maps, dependency-first lexicographical topological sort of the upstream subgraph; a cycle returns null instead of a fabricated order. Separate supersession plan projects lifecycle status and the supersedes edge, explicitly conditions proposal acceptance on governance, preserves original dependencies, identifies stale explicit dependencies and checks whether a candidate rewire would introduce a cycle. Blocked supersessions do not project lifecycle transitions.
- PR impact: one multi-source BFS forest per Git snapshot. Do not combine edges from the two snapshots to construct a path. Explicit dependency removal/change, scope/text/lifecycle changes and supersession mark roots. Conflict link changes request direct revalidation, not transitive propagation. Results appear in JSON and Markdown as advisory information, not a new fail-on rule. Existing structural, conflict and integrity findings retain their severity.
- Candidate clustering: NetworkX connected components replace custom union-find, while retaining domain-specific pair-count and waiver policy.
- Graph viewer: `decigraph graph --impact ID`, `decigraph export json --impact ID`, HTML export, and read-only VS Code impact requests render the same backend result. Only one subject is computed per request; avoid quadratic all-subject export size. JavaScript renders the engine's witness map and never traverses the graph independently for impact.
- Other graph-like code: keep path/glob matching, Git blame, semantic contradiction heuristics, approval quorum, metadata/cache indexing and journal hash validation as domain responsibilities. The UI force layout is presentation-specific. Remaining journal predecessor walks in verify.py (_reaches, _descends, _hashed_ancestor and dropped_changes) are an integrity boundary distinct from decision relationships; do not replace without differential security tests and evidence of semantic parity for duplicate/malformed events. This is a deliberate outstanding audit disposition, not a claim that every generic traversal has been eliminated.
- Demo fixture fixed: a proposal sponsored by Chen under no-self-approval policy is approved by Ben, in a separate commit. The policy itself was not weakened.

### Verification status

This continuation ran 36 isolated tests in 0.74s (Python 3.13.5 / NetworkX 3.6.1). The tests exercised SCC edge membership against simple-cycle enumeration on 20 random small graphs, disjoint cycles, same-component chords, component splits, bridge cycles, self-loops, lifecycle blockers/conditional acceptance, rewire risk, before/after witness forests, dangling edges, and a 10,000-node chain. These were isolated copies with lightweight records and adapted imports, not the full repository suite. Integration and browser tests are committed but their latest results are pending. No independent reviewer agent is available; randomized differential tests and self-review are not independent agent sign-off.

Direct GitHub/PyPI DNS access from the local execution container remains blocked; offline uv resolution also failed due to missing registry cache. The actual GitHub Actions full checkouts and resolver succeeded on intermediate revisions (e.g. run 49147991940, job 151188067546, Resolve dependencies with uv), including `uv lock --check` and locked install. The resolved file is not yet committed. The verification workflow now separates resolver/lock artifact, full regression, and same-runner baseline/candidate end-to-end scale evidence. It also exports a Git bundle for offline checkout. Results must be recorded against the exact tested commit, not inferred from earlier runs. Intermediate decision review checks passed, but those are not the full governance suite. Earlier viewer/VS Code jobs failed in demo setup due to forbidden sponsor self-approval (logs: run 49147508774); the fixture correction must be verified in CI.

Phase 1 remains draft and is not release-ready. No end-to-end benchmark numbers or full test verdict are available at this checkpoint. No future-phase functionality was introduced.

## Verified continuation evidence (2026-12-13)

This section supersedes the earlier verification-status notes. The local direct GitHub/PyPI DNS restriction persists, but GitHub Actions exported a full Git bundle (run 49148460779, artifact 16690557654). A complete checkout at 062f20c and baseline worktree at c8220208 were reconstructed locally. The resolver artifact 16690677515 was downloaded and compared with the committed lock: the actual uv 0.10.0 resolver succeeded, the diff was empty, and SHA-256 of the identical uv.lock was 99659c43beb37e4d4714f9850dde37a3e9c49336f8beda2471389f970c35c92f. Locked dependency installation succeeded in CI. No additional lock edit was necessary.

### Full Python regression runs

| Tested commit | Run | Passed | Skipped | Deselected | Expected failures | Unexpected failures |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 33c54252 | 49147379943 | 2350 | 9 | 6 | 6 | 0 |
| 4adb7f54 | 49147503475 | 2358 | 9 | 6 | 6 | 0 |
| e3a8b0a4 | 49147762168 | 2359 | 9 | 6 | 6 | 0 |
| 12784b17 | 49147871501 | 2365 | 9 | 6 | 6 | 0 |
| 07b22bc1 | 49147991940 | 2366 | 9 | 6 | 6 | 0 |

These runs include governance, integrity, security, CLI and MCP tests; scale tests are selected separately. At 07b22bc1 the Ubuntu Python 3.11/3.12/3.13 jobs and graph-viewer job also succeeded (run 49147998362). Local focused repository tests: 108 passed in 9.10s on the lazy-import code at 4f6c9563 (the six edited file blob hashes were compared with the remote commit). Command: python -m pytest -q tests/test_networkx_engine.py tests/test_impact_engine.py tests/test_impact_lifecycle.py tests/test_review_impact.py tests/test_graph.py tests/test_service_relationships.py tests/test_review.py tests/test_export.py tests/test_cli.py. Local Python 3.13.5, NetworkX 3.6.1; FastMCP not installed locally, so no claim of a local full suite.

### Original end-to-end 5,000-decision benchmark

Same-runner, sequential baseline c8220208 vs candidate 12784b17, locked runtime, unmodified tests/test_scale.py, run 49147871501 job 151187680582. Both revisions passed both scale tests. Measurements are seconds, one paired run (not medians):

| Operation | Baseline | Candidate |
| --- | ---: | ---: |
| validate | 4.062 | 4.237 |
| verify | 2.669 | 2.870 |
| review | 4.861 | 5.409 |
| status | 1.457 | 1.563 |
| list | 0.780 | 1.001 |
| search | 0.768 | 0.950 |
| why | 0.778 | 0.961 |
| hook | 0.430 | 0.488 |
| first write (cold indexes) | 0.623 | 0.871 |
| propose | 0.642 | 0.916 |
| comment | 0.449 | 0.685 |
| accept | 0.922 | 1.260 |

Other runners show actual failures: 33c54252 and 07b22bc1 both exceeded read budgets on the baseline, and the candidate exceeded those plus the accept budget. At 4adb7f54 and e3a8b0a4 the baseline passed but the candidate missed the why budget (1.212s and 1.108s respectively). In the 07b22bc1 run baseline/candidate: status 2.271/2.489, why 1.315/1.519, accept 1.421/1.686. Baseline also failed both scale tests in the local container (status 3.294s, why 2.481s, accept 2.539s). Do not weaken the original budgets or interpret host variation as proof of parity.

The 4f6c9563 optimization defers importing NetworkX until an actual graph operation, skips empty projections, and avoids constructing all isolated records for review propagation. Local check confirmed importing decigraph.cli does not import networkx. Full post-optimization benchmark remains pending; CI run 49148766765 resolved and installed the lock and started regression and scale jobs. The revised workflow fixes the split-job resolver artifact path (the prior 062f20c workflow failed because the archive layout did not match the consumer path).

### Adversarial and integration disposition

SCC differential tests enumerate simple cycles in test-only random graphs, including newly cyclic bridges, chords and separate SCCs. Lifecycle tests cover blocked transitions and candidate rewires. Snapshot tests prevent invented paths across base/head. The browser graph-viewer job passed after the demo approval fixture correction. VS Code integration run 49147998362 job 151188087305 exposed three stale assertions: the sponsoring user is deliberately excluded from the awaiting-your-approval queue; wrong group indexes then select incorrect decisions for confirmation/rejection. Commit 430937c4 corrects the assertions and selects by group label without weakening governance. Re-run required. Independent adversarial reviewer agents were not available; these tests and self-review are not an independent sign-off.

Remaining acceptance blockers: final-head regression, scale and VS Code matrix results; journal hash-chain walker disposition (retained rather than silently changing integrity semantics); independent review if supported. No Z3 or other future phases, no merge, and no Phase 1 completion approval.


## Continuation 2 — journal migration, portability and CLI performance

This section supersedes the earlier deferred-journal disposition and intermediate CI status.

### Journal topology and integrity boundary

Commit 35f5c4f4 removes the custom predecessor and merge-ancestry walks in verify.py. The new graph/journal.py module is a derived projection, separate from decision relationships:
- ChainTopology projects event indices to their resolved predecessor indices. It preserves the existing first-occurrence hash resolution for check_chain and uses SCC membership for cycle detection. If every predecessor index is strictly earlier, acyclicity follows directly and no NetworkX graph is materialized. Clock-skew ancestry queries use NetworkX when necessary.
- HashLineage uses the verifier's exact last-occurrence hash mapping and visits the supplied starting record before following predecessors. It stops at missing links or cycles, including a previously unbounded hashless fork-tip traversal.
- Kept merge ancestry is a NetworkX reachability query over event identities, including the existing resolved merge-note parents. Duplicate event identities are not trusted as ancestry evidence; the existing independent duplicate-event integrity finding still applies.
- The content hashes, hash-to-record mapping, merge proof rules, clock skew, approval and signer policy, terminal status rules, and conflict severity are not delegated to NetworkX. The existing merge-proof fixed-point is intentionally retained because its inputs must all be independently justified, not merely reachable.

Validation: 25 new journal-specific tests passed. A real-checkout run of journal, chain, integrity and merge-repair tests returned 66 passed and one skip (octopus merge strategy). Two additional existing merge/status suites passed 9 tests each. A local differential harness loaded verify.py from 6c0dc5af and compared six operations (check_chain, check_merges, terminal_event, dropped_rejection, dropped_changes with recorded false/true) on 1,000 seeded randomized histories containing missing, cyclic and duplicate hash links; 6,000 exact comparisons matched. The deliberate duplicate-event-identity fail-closed rule and hashless-cycle termination are tested separately. This is differential testing and self-review, not independent agent review.

### Verification after the first continuation

On 6c0dc5af the locked regression job [49149201224](https://github.com/divyamanand/decigraph-starter/actions/runs/49149201224) passed 2,369 tests, nine skipped, six expected failures and six deselected. Linux Python 3.11/3.12/3.13, macOS 3.12, browser (8/8) and VS Code integration (9/9) succeeded in [49149206001](https://github.com/divyamanand/decigraph-starter/actions/runs/49149206001). Windows did not finish: 19 merge-driver fixture failures, two /tmp fixture errors, and a KeyboardInterrupt after 463 passing tests. The e06f3212 commit quotes the Python executable for Git's POSIX shell and normalizes separators, uses a platform-available GPG temporary directory, and removes a redundant path-index fingerprint scan when the records are already loaded. Six local merge-driver/trace tests passed. Windows retest remains required; this is not a claim of Windows success.

### Original 5,000-decision benchmarks

Run [49149201224](https://github.com/divyamanand/decigraph-starter/actions/runs/49149201224) compared c8220208 with 6c0dc5af. The baseline passed both tests; the candidate passed the write test and missed the why latency threshold by 0.0082 seconds (1.0082 vs 1.000). No threshold was changed.

Run [49158786565](https://github.com/divyamanand/decigraph-starter/actions/runs/49158786565), scale job 151222660670, compared c8220208 with 35f5c4f4 on the same runner and locked runtime. Both passed both original scale tests; the parent verification workflow was later cancelled by a new push, but the scale job had completed successfully. Warm CLI seconds:

| Operation | Original | Candidate |
| --- | ---: | ---: |
| validate | 3.671 | 3.750 |
| verify | 2.557 | 2.529 |
| review | 4.543 | 4.507 |
| status | 1.141 | 1.119 |
| list | 0.771 | 0.697 |
| search | 0.757 | 0.839 |
| why | 0.700 | 0.697 |
| hook | 0.393 | 0.395 |
| first write (cold indexes) | 0.608 | 0.685 |
| propose | 0.617 | 0.691 |
| comment | 0.455 | 0.532 |
| accept | 0.875 | 0.997 |

The 35f5c4f4 Ubuntu 3.13 matrix job passed 2,394 tests, nine skipped, six expected failures, six deselected; Ubuntu 3.11 and 3.12, graph-viewer and VS Code jobs also succeeded in [49158792786](https://github.com/divyamanand/decigraph-starter/actions/runs/49158792786). No claim of stable performance parity: write and search overhead remain in this paired run.

Profiling a real 5,000-decision local repository identified eager CLI imports of the review/candidate/contradiction modules on unrelated commands. Commit c4df64a5 moves those imports to the handlers that need them and shares the unchanged fail-on level mapping through review_policy.py. A fresh-process regression test asserts that why imports neither the review/candidates engine nor NetworkX. The targeted 5,000-decision why experiment used the same repository, alternating invocation order, separate warmed parse caches, seven timed samples per revision after warmup. Baseline median 1.6815s, candidate 1.5425s (8.3% lower), byte-identical JSON output. Both exceeded the absolute 1s target on this host. These are targeted local measurements, not an end-to-end CI pass.

The latest combined local focused suite at c4df64a5 passed 157 tests in 8.93s (graph, impact, lifecycle, service relationships, review, export, CLI, trace, journal, fail-on levels and tier table). All changed journal and CLI/test files were compared against their remote Git blob hashes. Actual locked CI for c4df64a5 started at [49159332550](https://github.com/divyamanand/decigraph-starter/actions/runs/49159332550); resolver succeeded, regression and scale were in progress at this checkpoint. This documentation-only commit does not change code or test thresholds.

### Acceptance gate

The remaining generic journal graph walks have been migrated. Domain-specific integrity and governance algorithms remain separate. Latest full regression and scale verification, a complete Windows matrix verdict, and independent adversarial review (if available) remain acceptance gates. No merge, no Z3, no subsequent phase. Direct network DNS in the local container remains unavailable, but full Git bundles and CI are operational.


## Final acceptance — deterministic quorum coverage and repeated benchmarks

The last completed locked verification on `a6cc88a9` passed 2,398 tests (9 skipped, 6 xfailed, 6 deselected) and both original 5,000-decision tests on both revisions ([verification](https://github.com/divyamanand/decigraph-starter/actions/runs/49241282442)). All 15 push matrix jobs passed, including macOS and all eight Windows shards ([push CI](https://github.com/divyamanand/decigraph-starter/actions/runs/49241282410)). The PR workflow's lone test failure was the AA7 same-second quorum assertion, with macOS still queued at the last check ([PR CI](https://github.com/divyamanand/decigraph-starter/actions/runs/49241290238)).

Root cause: AD2 deliberately superseded the old AA7 rule, as documented in `docs/pm-guide.md` and `docs/security-model.md`. `_known_at` selects the policy strictly preceding the event's second when such a policy exists, preserving historical accepts. The old test expected the raise to apply immediately and used wall-clock commit dates, so its outcome depended on whether the two initial commits shared a second. The replacement fixes timestamps explicitly, covers same-second and different-second policy commits, and checks both `required_history` and `policy_history` just before, during and after the raise. A real Git PR test verifies a newly accepted decision with insufficient quorum is still rejected under the base policy, even with an identical-second event and a temporarily weakened working-tree policy. No production governance rules changed. The focused quorum, grandfathering and policy-replay suite passed 48 tests in the real checkout.

For the final performance gate, the existing scale workflow now performs three paired repetitions in alternating order with the original baseline commit, same locked environment and unchanged tests/budgets. It preserves raw logs and JUnit results, GNU time maximum RSS in KiB (not an aggregate process-tree memory measurement), and a JSON summary of median/worst/sample timings. Missing measurements or any original budget failure make the scale job fail. The resolver also requires an empty tracked lockfile diff. Synthetic complete/incomplete summary checks passed locally; exact final-head CI evidence remains required.

Acceptance status: the owner explicitly excluded independent review from this technical readiness pass. Independent adversarial review remains a separate, outstanding activity, not a claimed approval. The PR must not be merged automatically. Final CI and repeated performance evidence must be checked against the exact head before declaring technical merge readiness.

## Phase 1.1 — independent-review remediation (open)

Independent review of `2ac075e6` returned **CHANGES REQUIRED**, with three P0 and four P1 findings. The earlier technical verdict is superseded: PR #1 is blocked pending remediation and independent re-review. No subsequent phase is included.

### C-01: initial approval-content provenance repair

New human approve/accept/correct/direct-supersede events carry only the event actor's vote binding (exact decision text digest and signoff timestamp). The final signoff list cannot supply or rewrite this evidence. The shared quorum checker requires matching event provenance in PR review, worktree verification and validate; historical policy exceptions do not bypass this check. For older 1.1 events lacking explicit evidence, the verifier must recover exact canonical record bytes matching the event's after_hash from the reviewed snapshots or reachable Git history. Missing evidence fails closed. This is not a new exemption for old events, nor a migration that invents votes. Existing schema-1.0/no-journal legacy reporting remains unchanged and is explicitly unverified.

Wording-only corrections retain the documented behavior only when exact before/after text in the correction event matches its digest binding and the verifier independently reruns the existing wording classifier. A correction only extends an already evidenced vote; it cannot create a vote for another actor. Journal chain integrity, identity attribution and policy enforcement remain separate checks. The current change does not establish cryptographic identity when the configured trust model does not require it, and does not yet validate merge parentage or retention. Those are A1/C-02, the next required work.

Local actual-checkout evidence: the three linear/merge digest-rebinding regression cases failed on the original candidate and passed with the new provenance verifier (including fresh clones). The exact historical-blob positive control, legitimate corrections and quorum/policy suites passed (36 focused tests). The repository's own canonical records verified without provenance errors. A longer combined local run was interrupted and is not counted as a full pass. Exact-head locked CI and independent review remain outstanding. In the next stage, test the provenance model against validated causal merge ancestry, and verify other approval modes and adversarial correction paths. Do not merge based solely on these focused tests.

### A1: structural merge-parent resolution

The verifier now resolves merge notes to explicit event identities before passing them to the journal graph. It requires a canonical multi-input claim, distinct output, resolvable predecessor write, causally independent inputs with a common ancestor, and acyclic, unambiguous provenance. An input cannot descend from the claimed merge or depend on an unresolved merge. Equivalent repair siblings may represent one output only when their resolved inputs agree. Malformed notes never add traversal edges, and invalid merge outputs are not treated as retained versions. This verifies structural ancestry only: the next C-02 stage must independently validate allowed output transformations and actual retained contributions, including unrepaired local driver notes.

Four negative topology assertions failed before the change (descendant claims, raw-note ancestry, mutually dependent claims, ambiguous inputs), then passed. The original report's real Git descendant-parent and one-parent-substitution fixtures now fail verification in fresh clones and PR review while retaining the dropped-approval diagnostic (2 passed). The journal topology, real multi-branch repair and approval-provenance selection passed 47 tests with one existing octopus-strategy skip. A broader combined repair run was interrupted; do not count it as completed. Rejecting a merge that records one parent unchanged covers the exact reported C-02 reproduction, not arbitrary modified output. Full content/retention verification and independent re-review remain merge blockers.


### Phase 1.1 implementation checkpoint — all audit findings addressed in code, independent closure pending

The following table traces the original independent review findings to remediation commits. This supersedes the earlier partial status, not the independent verdict. All listed changes need independent adversarial re-review; no finding is claimed independently closed.

| Finding | Remediation | Commit |
| --- | --- | --- |
| C-01 P0 | Actor/time/text vote binding, exact historical blob recovery, fail-closed missing evidence | 20bf9a92 |
| A1 P0 | Causal and unambiguous merge parent resolution | f454f38f |
| C-02 P0 | Verify output by replaying the permitted merge driver on verified ancestor and parent snapshots; reject local forged driver notes | 936d8edb |
| B1 P1 | Include conditionally accepted replacement's direct conflict endpoints without propagating conflicts | 523d859f |
| F-01 P1 | Capture records, journal and validation under cooperating-writer lock | 523d859f |
| D1 P1 | Resolve nearest writes in one reverse multi-source traversal, preserving malformed duplicate-hash fallback | 523d859f |
| E1 P1 | Both revisions' timed reads require healthy, fixture-specific outputs; candidate direct harness also rejects crashes | f7ed8b71 and final gate commit |
| B2 P2 | Revalidate existing retired prerequisites on acceptance, and hypothetical retired dependencies | 523d859f |
| C-03 P2 | Clean up issued ticket even when lock opening fails | 523d859f |
| D2 P2 | Compact cycle targets and on-demand witness expansion using shared reverse BFS tree | 885e221c |
| E2 P2 | Strict per-iteration metric sets, counts, finite values, positive RSS, command health | f7ed8b71 |
| E3 P2 | Editor integration exercises impact selection, clear and recovery; unit race tests | 1a2800fd |
| F-02 P2 | Export warning when decision does not match journal | 523d859f |
| F-03 P2 | Request generation guards, plain fallback and explicit stale state | 1a2800fd |
| F-04 P2 | Describe unchanged conflict endpoint as revalidation, not changed relationship | 523d859f |
| A2 P3 | Remove dead cycle helper; test production SCC witness | 885e221c |

Merge output evidence uses the deterministic existing merge transformation rather than merely trusting a reported result hash. It checks status/revision, independently recovers the exact input and common ancestor records from reachable history or captured snapshots, and compares the resulting canonical record. New PR merges use the trusted base quorum; historical merges use historical policy where available. Missing records and ambiguous common bases fail closed. Unrepaired local notes must also pass replay before repair can write merge evidence or dropped-change analysis can credit the union. Replay considers permutations up to five parents; larger ambiguous unions are accepted only if canonical-order replay matches, otherwise repair must proceed in smaller evidenced stages. This bounded choice intentionally favors refusal over inventing a proof. Independent review should challenge correction carry-forward, forked votes, nested merges, historical policy lookup, local-note and repair concurrency, duplicate hashes and provenance/retention boundaries.

Local evidence from actual checkout: 87 targeted impact/export/journal/lock tests passed; 21 merge-repair and provenance tests passed with the preexisting octopus strategy skip; 75 graph/impact/CLI and dropped-change/status tests passed; 10 benchmark negative-control tests passed, including the direct crashed-CLI reproduction. Counts overlap and are not added to CI totals. The command-health comparison also exercised all eight read commands on a 100-decision fixture in each revision, with valid output; the injected crashing command was rejected. The 2,000-node multi-cycle regression asserts compact JSON below 1 MB while retaining every blocker and expandable witness. Three editor request tests passed on Node 22 with isolated TypeScript checking; full hosted editor integration has not yet completed on this final revision.

Same-host fork_tips comparison (reviewed 2ac075e6 versus remediated candidate, median of three CPU-time samples each, identical single inherited output, warm imports): 400 events 0.082759s -> 0.000765s; 800 events 0.493954s -> 0.001732s; 1,600 events 3.063703s -> 0.003152s. Targeted measurement, not a substitute for full workflow timing.

Earlier locked regression on b5ab82cc passed 2,411 tests (9 skipped, 6 deselected, 6 xfailed); all eight PR Windows shards passed. Its original paired scale run failed one baseline read threshold (why 1.02306s versus 1.0s); candidate passed all three repetitions, but that run predated the strengthened health gate. Subsequent merge-output commit passed all three Linux PR matrix jobs and existing browser/editor jobs; later commits superseded those results. No latency budget has been relaxed. The new supplemental-scale job runs the four original status/bulk-accept/bulk-review/import cases on baseline and candidate in the same locked runtime, retaining logs, JUnit and maximum RSS. They must be evaluated on the final head, in addition to the three original paired 5,000-decision repetitions and locked regression.

Remaining acceptance gates: complete exact-head native CI, resolver, strengthened paired and supplemental scale, decision review, and independent re-review of the entire remediation range. The true octopus-strategy test remains an environment/driver skip; existing sequential multi-branch repair tests exercise multiple parents but are not evidence of that strategy. Local checkout uses Python 3.13.5, NetworkX 3.6.1; locked CI is authoritative for the locked runtime and full MCP/editor tests. Keep PR #1 in draft, no merge, no Phase 2.

### Phase 1.1 performance verification protocol

The exported index groups edge IDs during serialization using canonical edge metadata and the registry's directionality. This avoids building a throwaway NetworkX graph on every write. Graph queries, validation, impact and journal traversal continue to use NetworkX. No index supplies integrity evidence. The metadata and journal caches now encode a complete JSON string before writing it to the same atomic temporary file. This uses temporary memory proportional to the encoded index and preserves the format and invalidation rules.

The verification workflow runs the unmodified baseline and candidate workloads in a single locked installation on one Linux VM across both suites. Each benchmark invocation has its own host JSON, JUnit, log and maximum RSS. Host observations cover image, processor, quota, load, memory, pressure, storage, interpreter startup, Git settings and dependency fingerprint. Unavailable host counters are not estimates. The qualification reports distinguish a baseline that misses its budgets from a candidate that misses its own. Both are required. Missing evidence, unhealthy commands and failed assertions remain failures. No retries, machine selection by score or normalized substitute for absolute time are used.

For the primary comparison, run the workflow's three pairs in baseline-first, candidate-first, baseline-first order. The command log retains elapsed seconds for each successful read even when a later assertion fails. Compare warm medians and worst samples only alongside the sample counts, host data and absolute results. The supplementary step still runs after primary budget failures and checks the health of both invocations of each proposed-decision read on each revision. Native platform coverage is separate from these Linux performance checks.

### Free-host benchmark qualification — predeclared architecture lanes

The exact b81bfd0 candidate passed both native platform matrices (30/30), locked regression (2460 tests), resolver and Decision review, but both revisions missed the original primary read and supplemental accepted-review latency limits on an AMD EPYC 7763 host. Earlier 59a041b passed all performance gates on an AMD EPYC 9V74. The production source is unchanged between these two revisions. Do not discard the failed run or infer deterministic hardware from the hosted image label.

The owner authorized free infrastructure only. The public repository will use two predeclared standard GitHub-hosted lanes, ubuntu-24.04 (x64) and ubuntu-24.04-arm (arm64), with CPython 3.12.16 and the existing resolved lock. The pinned Ubuntu release reduces OS drift but does not guarantee identical CPU or storage across runs. ARM64 is an additional qualification lane, not an escape from the original x64 gate. Each lane must retain three alternating original primary pairs and the four supplementary tests per revision on the same VM; the original assertions and absolute limits are unchanged. Both lane results are required for this workflow, even when either fails. No favorable-run selection, retries based on observed timing, paid capacity, or persistent self-hosted public-repository runner. The x64 artifact names are unchanged and ARM64 artifacts have an -arm64 suffix. Host evidence now also records ARM CPU identification and lscpu output. If either baseline cannot qualify, preserve the failure and report that stable no-cost hosted capacity remains unresolved; do not change the thresholds or mark the PR accepted. The existing functional/platform checks remain unchanged. Independent review remains required.
