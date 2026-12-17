# Phase 03 — repository integration, first increment

## Baseline and boundaries

Phase 02.1 merge 60beedf2d02e7409516cd0d1e6bff02569938d9d is on the development branch. Integrated into Phase 03 by merge 33be1a067feba6ea41301b1bea5c04fec12aa34b, preserving both histories. Compared each branch against bc2caaa; cli.py was the only overlapping file and both nonoverlapping edits were retained. The resulting comparison against Phase 02.1 had exactly the prior 20 Phase 03 changed paths. Phase 02.1's merge records owner acceptance of outstanding macOS verification and performance follow-up. No new journal causal ordering or transaction mechanism is introduced here.

## First integration increment

- Decision schema 1.5 adds optional immutable, typed decision-local formalization. Older readable schemas upgrade in memory; existing record bytes are not rewritten en masse. Existing unformalized decisions retain the exact previous approval digest. The new field is omitted from frontmatter when absent.
- Each assertion stores local ID, source statement, description, scope, kind, reviewed/draft label and expression. Each decision declares all symbols used by its own assertions. Shared symbols must have identical canonical declarations, rather than silently choosing one. Export IDs and record revision are derived from the owning decision, not caller-supplied metadata. The digest binds the complete formalization (including source attribution, coverage, declarations and expressions) and is stable across non-content revision bumps.
- Existing human sign-off uses Decision.text_digest(). Proposed content amendments clear prior approvals; accepted assertions cannot be changed through amend, wording correction or accepted-content review. Wording-only approval carry-over cannot cross a formalization change. Existing agent acceptance policy is not expanded. Agent/legacy approvals without matching human digest evidence are incomplete coverage for formal projection.
- Proposal JSON/import supports the field; amend supports --formalization FILE and --clear-formalization for proposed records. Markdown includes the exact formalization visibly as JSON for human review.
- The pure projection includes all accepted decisions, regardless of graph links. Historical and proposed records are excluded; unformalized accepted records are retained as coverage gaps. A commit-pinned adapter reads one Git revision's canonical bytes, checks journal chain/record evidence, approval hashes, quorum, edge integrity and graph structure before exporting. Current accepted records must have matching journal hashes, not merely legacy unverified history. Invalid or inconsistent input refuses export; it never becomes a successful SAT result.
- CLI verify-constraints --ref COMMIT derives the snapshot without caller-supplied ownership or coverage. The prior --snapshot FILE path remains experimental. Output contains exact commit and record hashes and remains advisory/authoritative=false. The local adapter does not establish GitHub review authenticity or replay every historical policy/landing rule; provenance explicitly says external_authorization=not_established. It is not a replacement for existing verify/review checks. Worker deadline covers solver-side snapshot parsing and evaluation, not Git acquisition or verification in the trusted local parent.
- Tests cover legacy digest preservation, source round-trip, vote reset, accepted-content refusal, global shared variables, lifecycle selection, incompatible declarations, exact ref provenance, committed tamper refusal and read-only CLI. New tests and schema migration are pending clean CI and independent review.

Example proposal JSON (save as decision.json):

```json
{
  "title": "Require at least three replicas",
  "summary": "The deployment must maintain redundancy.",
  "formalization": {
    "coverage": "complete",
    "symbols": [{"name":"app.replicas","sort":"int"}],
    "constraints": [{
      "id":"minimum",
      "description":"Minimum replicas",
      "source_statement":"At least three replicas",
      "scope":"app",
      "kind":"requirement",
      "formalization":"reviewed",
      "expression":{"op":"ge","args":[{"op":"var","name":"app.replicas"},{"op":"number","value":3}]}
    }]
  }
}
```

```sh
decigraph propose --from-json decision.json
# A permitted human reviews and accepts via the existing lifecycle.
# Commit the decision and journal files before checking the committed snapshot.
decigraph verify-constraints --ref HEAD --json
```

## Remaining gates

1. Obtain green combined Phase 02.1 + Phase 03 native and general regression CI. Review schema version compatibility, approval invariants, and committed snapshot checks. Previous Phase 03 full CI had a macOS failure whose job log was unavailable from GitHub at inspection; do not assume it was unrelated or fixed.
2. Complete trusted provenance design for full historical policy replay and externally verified approvals, with explicit coverage limitations; no formal status grants authority or blocks/bypasses the existing approval path.
3. Integrate hypothetical proposed revisions/supersession with NetworkX impact and compare complete effective base and candidate snapshots; retain bounded conflict enumeration and distinguish preexisting/new/resolved findings.
4. Add read-only repository MCP and advisory PR/visualization results (never automatic policy waiver).
5. Obtain independent integration review and clean final CI. Owner approval is still required for merge.

No public untrusted deployment, optional dependency strategy change, or automatic inference of natural-language constraints is included.
