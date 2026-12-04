# Round 1 reviewer findings (7 teams, scores 5/4/4/4/4/5/3, min 3, median 4)
Each finding becomes a deterministic failing test in the unit that fixes it (tests first). Reports: reviewer scratchpad.

| ID | Finding (reviewers) | Goal | Fixing unit |
|----|---------------------|------|-------------|
| F1 | Forged accept/amend + hand-written journal event passes review, even --fail-on warnings (all 7) | G2 | A3 after_hash, A4 hash verify, A7 actor==commit author |
| F2 | Deleting journal events is silent (all 7) | G2 | J1 journal append-only vs base (error) |
| F3 | Rewriting/backdating an existing journal event is silent (r2,r4,r7) | G2 | J1, A5 chain, A7 timestamps |
| F4 | Hand-edit/delete of accepted decision, hand-flip to accepted: warning only, rc 0 (all 7) | G2 | A6 (error) + new fail-on tier `tamper` (A9) |
| F5 | PR can weaken config.yaml (quorum, self-approval, agent-accept) unreported; review uses PR's own config (r1,r2,r4,r5,r7) | G1/G2 | A10 base-config review + error on weakening |
| F6 | DECIGRAPH_ACTOR=human:x / env stripping / git config email forge approvals (all 7) | G1 | B4 platform approvals, B5, plus docs of DECIGRAPH_ACTOR (U1) |
| F7 | Agent ids are self-asserted; propose as agent-a, accept as agent-b launders self-approval (r2) | G1 | W3 `on behalf of` same git user counts as self |
| F8 | Agents may `unlink` conflicts_with; removing a conflict link in a PR makes the failure vanish (r2,r7) | G4 | W3 unlink needs a person; review flags link removal on accepted pair |
| F9 | No overlap/duplicate feedback at propose (CLI), accept or review; contradictions only via manual link (all 7) | G4 | N1 propose-time overlap + exact-duplicate detection; N2 review candidate conflicts |
| F10 | Hand-set confirmed_by clears agent-unconfirmed warning (r1) | G2 | A4 hash verify |
| F11 | validate says "valid" on tampered/hand-promoted decisions; never checks approvals vs policy (r1,r2,r7) | G2 | V1 validate checks accepted decisions against policy; A8 verify |
| F12 | No per-path approvers; any approver may act on any package (r3) | G1 | B7 per-path approvers via CODEOWNERS |
| F13 | No middle fail-on tier: --fail-on warnings also blocks legit agent-unconfirmed (r2) | G2 | A9 `tamper` tier |
| F14 | Parallel amends last-write-wins, no stale-revision notice (r6) | G4 | A11 |
| F15 | amend --path replaces scope silently; MCP ignores --as-agent identity (r5) | G4 | N3 |
| F16 | status floods with agent proposals (r1,r3,r4,r5,r6) | G4 | U1 grouping/cap |
| F17 | Misleading errors: pydantic raw, "merge conflict markers", short id prefix, permission masks not-found, review header (r2,r3,r5,r6,r7) | G6 | U1 |
| F18 | scope_path_missing noise on forward-looking proposals (r1,r3,r4) | G6 | U1 |
| F19 | README calls PR check "the real gate"/journal "audit trail" beyond what is enforced (r1,r7) | G2 | A9 docs |
| F20 | Scope amend on accepted decision needs no approval (r7) | G1 | OWNER DECISION (policy), see FOLLOWUPS |
| F21 | init default allow_agent_accept: true (r1) | G4 | A10 (default for new repos only) |
| F22 | Lock is local-file only; no cross-clone protection (r2) | G4 | docs note (A9); not a code defect |

Held up in all 7 reports: concurrency (no lost writes, 4-6 parallel agents), quorum enforcement from CLI, speed (~0.3-0.5s at ~40-60 decisions), one-file-per-record merges, migrate --dry-run, --version.
