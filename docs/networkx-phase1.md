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
