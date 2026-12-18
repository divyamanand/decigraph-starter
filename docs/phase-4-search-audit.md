# Phase 04 — Search audit and architecture gate

Base: 4e8f037209f17c863e3670ab158a9b7e2cabdd92 (Phase 03 PR #3 head at kickoff; Phase 02.1 merge 60beedf2d02e7409516cd0d1e6bff02569938d9d is an ancestor).

Status: initial source audit, architecture proposal, baseline harness. No production search implementation yet. The complete source inventory was enumerated at the pinned commit; the principal modules were inspected. Remaining call-site and extension inspection is a gate, not presumed complete.

## Audit

| Component | Disposition | Evidence and constraints |
|---|---|---|
| service/service.py search, _text_score, _words | Replace retrieval scoring with FTS5 after baseline | Current full _load, ASCII tokenization, stop-word removal, any-term prefix match, weighted fields, newest tie break; list delegates to search. Separate nontext listing before enabling index. |
| service/service.py _matches_query | Relational metadata plus domain scope check | Preserve status, all-tag, component, path semantics; apply scope predicate before pagination. |
| index_cache.py | Retain parse cache initially | JSONL parsed records keyed by text SHA and schema fingerprint, not a text index. Existing cache disable and outside-repository storage contracts matter. Never source authoritative records from it in new index. |
| meta_index.py | Candidate for later ordinary SQLite migration; retain initially | Stat-signature metadata supports ID resolution, status queries, proposal overlap, strict write preflight, graph rebuild. Do not substitute FTS recall for write checks. |
| path_index.py | Retain domain candidate logic; consider relational storage only after parity | Literal prefix candidates and glob/whole-repository candidates, canonical path matcher and accepted-only fast path; metadata fingerprint is advisory. |
| journal_index.py | Retain | refresh_causal reconstructs authority from event bytes; previous_hash uses unique causal head; recorded hashes and mismatch notices must not depend on FTS. |
| overlap.py, candidates.py, contradiction.py | Retain domain logic | Jaccard, scope rules, topic channels, rejected alternatives, conflict and revival findings are not equivalent to BM25. No FTS-only pruning. |
| formal_repository.py | Retain authoritative full snapshot | All effective accepted decisions (including unlinked and unformalized decisions) contribute constraints or coverage. Committed snapshot pins ref and validates provenance. |
| repositories/filesystem.py | Retain canonical parser/read path | read_uncached reads source, records hash, validates filename ID. Repository list filtering is another call-site to audit. |
| CLI cmd_list and MCP search_decisions | Integrate after parity | CLI filters by author after matching; MCP fetches all matches to report exact total/truncation. CLI also uses search to select bulk mutations: semantic changes require explicit tests, no accidental expansion. |
| tests/test_scale.py, test_y5_cache_trust.py, test_x20_mcp_search.py | Retain and extend | Cache on/off equivalence, external edits, corrupt indexes, cache location, integrity verdicts, exact totals and truncation. |

## Architecture decisions (proposed)

- Standard-library sqlite3; probe FTS5 with actual CREATE VIRTUAL TABLE, not Python version or compile flags alone. No new package or service. Test Linux 3.11–3.13, macOS 3.12, Windows 3.12 using existing CI conventions. Missing FTS5: explicit diagnostic, non-search commands unaffected; evaluate in-memory fallback only with identical semantics.
- Separate search adapter under decigraph; projection, snapshot/sync and query compiler independently testable. Search-only cache outside tracked tree, scoped by canonical worktree root and decision storage directory, with schema/parser version and source identity. No journal/approval/solver authority stored. Use regular content-bearing FTS5 table initially (simpler update/delete); relational decisions table keyed by stable ID, integer rowid, source path, revision, source digest, status, UTC updated timestamp; normalized components/tags/paths with foreign keys and indexes; same transaction for all projections. Never store full approvals, identity evidence or raw journal.
- Text fields: title, summary, context, rationale, alternatives names/descriptions/rejection reasons, consequences, components, tags, paths, safe source labels and formal constraint IDs/descriptions if present. Do not index raw credentials, source URL query strings or approval data. Decide exact field projection after schema review.
- unicode61, candidate prefix indexes 2/3/4, weighted BM25 ascending (negative is better), stable updated timestamp then ID. Phrase = token sequence, not byte substring. Technical punctuation and multilingual segmentation limitations need fixtures; no implied CJK word segmentation. Explicit bounded literal terms/phrase/prefix API, quote and escape literals, bind MATCH expression and filters; no raw user FTS grammar. Define AND/OR policy explicitly; preserve bulk selection semantics or require explicit mode before changing. Exact total and stable pagination within one snapshot.
- Sync: capture sorted canonical source inventory from working tree (including pending changes), hash exact source bytes, parse changed records uncached, reject unreadable/mismatched IDs, remove deleted records. Snapshot identity includes content manifest and parser/schema version, not HEAD alone or mtime alone. Serialize writer transactions with BEGIN IMMEDIATE; revalidate source manifest around publish/read, retry boundedly or return explicit freshness failure. External edits cannot be made atomic with SQLite, so promise results for a verified snapshot rather than continuous freshness. Rehydrate selected records from canonical bytes and verify digest. No trust in index for integrity/approval/validation/solver decisions; index poisoning must not grant authority. Define explicit corruption recovery and index availability/error semantics; do not unlink open database/WAL files. Preserve DECIGRAPH_NO_CACHE behavior with equivalent ephemeral search if practical.
- WAL candidate for local filesystems only; one writer, bounded busy timeout, rollback on error. Use versioned cache files or coordinated rebuild; do not delete active sidecars. Keep nonsearch commands independent of FTS5.
- Agent context: union canonical scope-applicable accepted decisions and deterministic graph neighbors with text retrieval; explain each reason. Scope/graph/formal coverage cannot be truncated by text relevance; historical decisions explicit. Extension boundary for semantic search later, no embeddings now.

## Evidence and outstanding gates

Local Linux Python 3.13.5 / SQLite 3.46.1: actual FTS5 CREATE, unicode61, 2/3/4 prefix indexes, WAL, phrase, prefix, accented text, Japanese exact token, pg_pool token phrase and transactional rollback succeeded in a three-row isolated probe. This is not the DeciGraph benchmark and proves nothing about cross-platform distributions.

Local git clone was blocked by DNS; GitHub connector provided pinned source reads and tree inventory. Added a reproducible baseline harness using the existing scale generator and actual CLI. Capture baseline from untouched search implementation before replacing it. Initial CI baseline targets 100/1,000/5,000; 25,000 and later comparative runs are still pending. Existing regression, property tests, relevance corpus, worktree/concurrency/fault injection and independent review remain mandatory. No performance claim yet.

References: https://www.sqlite.org/fts5.html ; https://www.sqlite.org/wal.html .
