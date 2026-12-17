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


## Second increment: repository scenarios and NetworkX impact

The existing verify-constraints and simulate-constraints CLI and MCP tools now accept an explicitly pinned repository ref instead of supplied snapshots. Original supplied-snapshot modes remain available. The new scenario adapter supports:
- change: replace the formal content of an accepted decision hypothetically (a real change still requires supersession);
- accept: model a committed proposal becoming accepted;
- remove: omit an accepted decision from the effective constraint set, without deleting a record;
- supersede: model the existing graph lifecycle planner's accepted/proposed replacement, refusing blocked transitions and retaining dependencies for review rather than silently rewiring them.

The projection derives hypothetical revisions from the committed records, does not construct forged sign-offs or accepted records, and marks any hypothetical accepted formalization partial. Existing human approval digests remain untouched. The original and proposed effective systems are checked in the isolated worker, including all accepted assertions regardless of graph connectivity. Proven minimal conflicts are reported separately as existing, new or resolved; truncated enumeration remains incomplete. NetworkX impact is reported independently of solver contradictions: graph revalidation candidates and all attributed conflicting decisions are combined for potentially affected components and paths. Impact is not proof of a contradiction or authorization.

Examples (full decision IDs from the committed repository):
```sh
decigraph verify-constraints --ref HEAD --json
decigraph simulate-constraints --ref HEAD --decision DECISION_ID --operation accept --json
decigraph simulate-constraints --ref HEAD --decision DECISION_ID --operation change --formalization formal.json --json
decigraph simulate-constraints --ref HEAD --decision DECISION_ID --operation remove --json
decigraph simulate-constraints --ref HEAD --decision OLD_ID --operation supersede --replacement NEW_ID --json
```

MCP: verify_formal_constraints(ref="HEAD") and simulate_formal_constraints(ref="HEAD", decision_id="...", operation="accept"). Inputs for supplied snapshots and repository scenarios are mutually exclusive. Repo root is the server's configured root, never a caller-provided path.

New tests cover cross-decision contradictions with no graph link, dependent records, all four hypothetical operations, preexisting and resolved contradictions, full CLI/MCP calls, stable commit pinning and unchanged decision/journal bytes. These are implementation tests pending fresh runtime verification. No platform authority or approval is granted by a scenario. Historical policy provenance, advisory PR integration and visualization remain separate work.


## Third increment: provenance and advisory reporting

Historical local policy replay now uses the same resolved commit as the snapshot, including the policy versions and journal landing lookups. Errors refuse export; replay warnings are surfaced in provenance. This reuses the existing policy replay semantics, including their limitations: old/unknown policy history, timestamp-based policy selection and no independent external review authenticity. It does not grant an approval or turn a mathematical result into a governance verdict.

PR review compares the already captured accepted-decision snapshots when formal content exists, using the isolated worker. Results are attached separately as `formal` in review JSON and as an advisory Markdown section. Existing/new/resolved minimal conflicts, solver status and coverage are distinguished. Existing governance errors or incomplete/unreadable history refuse formal comparison. No new conflict edge or failing policy finding is created. This report does not independently verify the authenticity of the repository and is not a substitute for the normal review verdict.

The graph payload includes advisory formal verification when accepted assertions exist. It refuses calculation for detected record mismatches/graph errors and uses the captured working tree, not a separately reloaded solver snapshot. The existing HTML viewer marks the participants in the returned UNSAT core, displays source statements with textContent, and exposes declared assertions separately. A single UNSAT core is not exhaustive; no pairwise edges are invented for multi-decision conflicts. Ordinary graphs without formal assertions retain their previous behavior.

## Verification update

The Markdown renderer's escaped f-string caused import-time failures; fixed in 29ef60e. On that revision, decision review (50125476935), benchmark and lock checks (50125476942), graph viewer and VS Code extension (50125476913) passed. Native Linux reported 35 passed / 2 failed, Windows 32 passed / 2 failed / 3 skipped. The two failures in each run were incorrect --root ordering in test invocations, corrected in f850cba. Those results are intermediate, not final-candidate evidence. Python compileall was added as a required first step in the dedicated native test job. All fresh regression, reporting/visualization and policy replay tests still require execution. The macOS job remains a separate verification gate.

See the final independent integration review handoff. No further feature expansion or optimization is required for the intended local advisory scope; final defects and evidence must be resolved before merge.
