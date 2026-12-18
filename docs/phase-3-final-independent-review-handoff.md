# Phase 03 — Final independent integration review

Repository: https://github.com/divyamanand/decigraph-starter
Branch: feat/z3-formal-verification
PR: https://github.com/divyamanand/decigraph-starter/pull/3
Phase 02.1 base: 60beedf2d02e7409516cd0d1e6bff02569938d9d
Last independently reviewed isolated engine: e9a789bce465df79084bdae3f302f2f30e00f944
Integration candidate before this handoff: 475df9def02e67efa75a72ea11ab50084b8ff62e

## Scope
Read docs/phase-3-authoritative-integration.md, docs/phase-3-independent-review.md and docs/phase-3-worker-independent-review.md. Review actual branch HEAD and record exact reviewed/final commit hashes. The review is about correctness of the integrated product, not another solver optimization cycle.

1. Check schema 1.5 across Python, stored records, CLI, JSON, graph viewer and VS Code. Search all hardcoded schema versions, migration rules and old fixtures. Prove old unformalized approval digests remain byte-for-byte unchanged. Verify deterministic formalization canonicalization and no acceptance of non-canonical or forged content through amendment, correction, repair, merge, supersession or import. Audit every approval path, including bulk operations and agent decisions.
2. Validate commit-pinned snapshot provenance, exact journal hashes, duplicate/malformed/legacy records, shared symbols and actual effective lifecycle. Adversarially test historical policy changes, backdating, different HEAD/ref and shallow history. Verify failures and warnings are honestly surfaced. Do not treat local replay as platform authentication.
3. Independently verify hypothetical accept/change/remove/supersede scenarios. Prove no writes or fabricated votes, global conflict enumeration independent of graph connectivity, correct revisions, no stale assumptions, correct existing/new/resolved cores, and incomplete result handling. Compare actual CLI and MCP calls.
4. Review PR reporting and graph visualization. A formal report must never alter existing governance thresholds or appear authoritative. Check captured snapshots, unknown and incomplete coverage, source attribution, multi-decision contradictions, safe rendering, stale results, no synthetic edges, and no new write paths. Add actual browser tests for highlighting and source rendering if absent.
5. Inspect the reviewed worker integration for regressions only. Keep native dependency and resource isolation limitations explicit. No public untrusted service claims. Avoid new optimizations unless required to correct a defect.
6. Run clean compilation and all tests after fixes on a fixed revision. Investigate all remaining CI failures, including macOS; never silently skip a failing job. Record exact platform/toolchain, commands, exit codes and test counts.

## Reproduction
```sh
uv lock --check
uv sync --locked --extra dev
uv run --locked --extra dev python -m compileall -q src tests scripts
uv run --locked --extra dev python -m pytest tests/property -k formal -q --hypothesis-seed=20260303
uv run --locked --extra dev python -m pytest tests/test_schema.py tests/test_mcp_server.py tests/test_review.py tests/test_export.py -q
uv run --locked --extra dev python -m pytest -q
```
Run graph viewer and VS Code CI or reproduce the corresponding .github/workflows/ci.yml jobs. Inspect combined Phase 02.1 + Phase 03 verification. Avoid editing files during tests. Latest observed intermediate evidence is in the integration document.

## Deliverable
Fix confirmed defects and add regression tests, with distinct commits. Write docs/phase-3-final-independent-review.md with severity, minimal reproductions, fixes, exact reviewed/final SHAs, test evidence, residual limitations, and explicit merge readiness. Push all changes to this existing branch. No merge, no unrelated governance redesign. If runtime/platform verification cannot be executed, record that limitation instead of declaring green. Owner approves merge only after reviewing the final evidence.
