# Round 4 reviewer findings (COMPLETE, 7 of 7)
Scores: r1 4, r2 6, r3 6, r4 6, r5 6, r6 6, r7 6 -> min 4, median 6; would adopt: r5, r7 (r3 pilot). Round 3 was min 4, median 6.
Full reports: scratchpad reviews/round4/<name>.json. Confirmed fixed from round 3: H1 (squash identity), H2 (trailer), H4 (bare review), H6 (hidden subfolder), H7 (interleaved chain), H16 (cache), H12 (typo path exists but see H24), write-path scale (flat 0.3-0.6s at 2-5k). No round-3 regressions reported.

| ID | Finding | Reviewers | Goal | Unit |
|----|---------|-----------|------|------|
| H23 | BLOCKER: "born-accepted" forged decision (file written as accepted, forged approval entries, own propose event edited to match) passes review and verify, even with verify_approvals; only `validate` reports accepted_without_quorum | r1 | G1/G2 | Z1: quorum cross-check inside review+verify; a decision whose first event leaves it accepted is an error |
| H24 | `correct` lets one approver flip an accepted decision's meaning; review shows no old/new text and no finding | r1 r3 r4 r5 r7 | G2 | Z2: visible diff in review, similarity cap or second approver for large changes, pm-guide |
| H25 | Triage waivers: agent waives with depends_on; proposer waives alone; agent stripping env markers waives; `link` prints "Linked." for an ignored agent waiver | r1 r2 r3 r4 r6 | G4 | Z3: human-only, non-proposer waiver for every link type; honest CLI message |
| H26 | Edge files have no integrity check; hand-added edge with human created_by clears triage | r2 | G2 | Z3: edges journaled and checked in review/verify |
| H27 | `trusted_committers` is a bare e-mail string (spoofable) | r2 | G1 | Z4: docs + doctor warning; require signing for trusted entries when require_signed_commits |
| H28 | require_signed_commits cannot pass on a stock CI runner (key import/trust undocumented); doctor ignores signing settings; honest rebase/web re-sign gives signer_mismatch | r6 | G1/G3 | Z4: CI recipe, doctor signing checks, rebase story |
| H29 | Contradiction recall weak on data/ML and retry/lease paraphrases; accepted decisions' rejected alternatives not matched; different-path restatements missed; heartbeat-vs-lease false positive; negation-word false positives (3/9) | r4 r5 r1 | G4 | Z5 |
| H30 | Bulk import of 500+ decisions: thousands of triage errors; review of 500-5,000 added decisions 12-45s; repair --dry-run 28s at 5k; no bulk import (propose --from-json takes one object) | r1 r3 r5 | G5 | Z6: summarised triage for bulk adds, review/repair speed, `decigraph import` |
| H31 | Clock skew of minutes between honest colleagues gives hard event_out_of_order/chain_broken | r1 | G6 | Z7: tolerance window, info below it |
| H32 | Raising required_approvals makes validate fail old accepted decisions (review/verify pass) | r5 r7 | G6 | Z1: grandfather on policy change, documented |
| H33 | Merge friction: same link/implement from parallel branches gives add/add and content conflicts; repair keeps only one implement note | r5 | G4 | Z8: deterministic edge ids per author or a merge helper; git merge driver |
| H34 | Write lock unfair: 10 writers at 1-5k decisions on loaded box -> RepositoryBusy after 60s | r5 | G4/G5 | Z8: fair (ticket) lock, documented retry contract |
| H35 | Possible lost writes (3 of 1,040 parallel proposals vanished), probably reviewer pkill | r3 | G4 | Z8: reproduction attempt (r5 saw none with 4,000+ writes and 40 kill -9) |
| H36 | Squash/merge_group: per-event identity fails honest squash; merge_group has no PR number so verify_approvals errors; noreply authors need alias | r5 r6 | G3 | Z4 docs + recipe |
| H37 | Message/docs gaps: unlink shows no warning though README row says it does; `repair --acknowledge` prints "Nothing to repair" while chain_forked info stays; hand-edit errors should mention `correct`; pm-guide missing CODEOWNERS-team token and correct permissions; path plus unmapped component under path_approvers gives misleading refusal; review "By" column misleading; actor_unchecked hint wrong for bots; decigraph diff flags differ from review; MCP lacks correct tool | r1 r2 r3 r7 | G6 | Z9 |
