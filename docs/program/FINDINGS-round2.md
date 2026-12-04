# Round 2 reviewer findings (COMPLETE: 7 of 7 in)
Scores: r1 4, r2 5, r3 4, r4 4, r5 5, r6 4, r7 4 (min 4, median 4, 0/7 would adopt). No reviewer would adopt. Round 1 was min 3 / median 4.
Each finding becomes a deterministic failing test in the unit that fixes it. "n" = reviewers who found it.

| ID | Finding | n | Goal | Fixing unit |
|----|---------|---|------|-------------|
| G1 | Accepted text can be rewritten by a hand-written self-attributed event with correct hashes, or by hand-editing then running any journaled write that re-hashes the file (implement, amend --add-path) | r2,r4,r6,r7 | G2 | X1: review compares accepted-decision CONTENT with the merge-base: any change to an accepted decision's text/rationale/title/alternatives is an error unless the same PR adds a supersede event whose replacement is accepted; allowed fields: scope, review_by, status transitions via permitted actions; action must be permitted for the actor under BASE policy regardless of the event's label |
| G2 | Forged identity via committer e-mail or --author: authorship accepts author OR committer; no signature check | r4,r6,r7,r5,r2 | G1 | X2: committer e-mail is NOT trusted (author only unless an `identities`/`author_aliases` map says otherwise); optional `require_signed_commits` policy verifying `git log --format=%G?` for event-adding commits; honest docs |
| G3 | Action exits "passed" before running decigraph when .decisions is absent (PR deleting .decisions gets green) | r6 | G2 | X3: action.yml runs review whenever base has .decisions; deleting .decisions is an error |
| G4 | PR can edit the workflow itself (on: pull_request) to disable the gate; docs call it admin-only | r6 | G2 | X3 docs: CODEOWNERS and branch protection must cover .github/; doctor warns if CODEOWNERS lacks .github/ |
| G5 | `--fail-on tamper` does NOT fail on a new accepted-decision conflict (tier lacks conflicts) | r5 | G4 | X4: tamper includes conflicts; test against README table |
| G6 | chain_forked fails the default gate for normal concurrent work; no repair path; rebase does not fix | r2,r4,r5,r6 | G4 | X5: chain_forked is info (not tamper); `decigraph repair` re-links a forked chain by appending a journaled 'relink' event or verify accepts multi-parent chains; `--ours` merge resolutions produce actionable guidance |
| G7 | Honest identities fail the gate: GitHub noreply, agent/bot committers, rebase --reset-author, multi-person commits | r2,r4,r5,r6,r7 | G6 | X2b: `author_aliases` config (email -> person), .mailmap respected, `trusted_committers` allow-list for bots; multi-person commit = info when each actor is mapped |
| G8 | policy strengthening / adding an approver fails the gate (policy_changed warning / policy_weakened) with no workable path | r2,r6 | G6 | X6: strengthening is info; adding an approver or identity requires CODEOWNERS owner approval (verified) instead of failing; documented two-step recipe that works |
| G9 | Edits/deletions of proposed/superseded/deprecated decisions only warn; later break verify forever | r7 | G2 | X1b: unjournaled change/removal of any decision is an error (not only accepted) |
| G10 | Hand-edit of a PROPOSED decision after approvals is silent: approvals not bound to the text they approved | r5 | G1 | X7: each approval records the content hash (text fields) it approved; changing text drops/invalidates approvals; review errors on unjournaled proposal edits |
| G11 | Contradiction detection: heuristic catches ~2 of 10 paraphrases; warning only | r2,r4,r5,r6,r7 | G4 | X8: stronger deterministic candidate detector (shared subject/object tokens, technology lexicon, same-path+same-component accepted decisions require an explicit triage) and a 'required triage' mode: new accepted decision overlapping an accepted one must carry a link (conflicts_with/supersedes/refines/independent) or the review errors; opt-in embedding/LLM hook documented |
| G12 | verify_approvals true but no PR context: review passes silently; missing-token message wrong | r5,r6 | G1 | X9: error `verification_skipped` when policy.verify_approvals and no platform info supplied (opt-out `--no-verify-approvals` is an error finding, not silent) |
| G13 | CODEOWNERS `@org/team` recommended but makes verify_approvals fail | r6,r7 | G1 | X9b: resolve teams via the GitHub teams API when a token is available (fail closed) or document individuals; init prints working recipe |
| G14 | Approver-count/quorum: one person can deprecate/reject any accepted decision; scope narrowing alone | r6,r7 | G1 | OWNER DECISION F20 plus X10 optional `deprecate_requires_quorum` |
| G15 | list/search silently truncate at 100 | r4,r6,r7 | G6 | X11: truncation notice and `--all` |
| G16 | Performance O(N): 877 decisions: validate 11s, review 10s, why 3.6s, propose 4.9s | r7 (+r6) | G5 | X12: index cache keyed by file hash, incremental load, path trie for `why`/hook, benchmark test at 5,000 |
| G17 | Lock timeout: 4 of 40 simultaneous writers fail after 10s | r5 | G4 | X13: configurable timeout, fair queue/backoff, retry with jitter |
| G18 | Hook text injected verbatim (prompt injection channel) | r5 | G4 | X14: hook output delimits and length-limits decision text, strips control sequences |
| G19 | First-event timestamps self-reported/backdatable | r7,r4 | G2 | X15: event timestamp must be within the commit's author/committer date window (+-1 day) else warning; documented as untrusted |
| G20 | Parallel approvals on two branches conflict in git; --ours gives hash_mismatch; no repair | r2 | G4 | X5 (repair) |
| G21 | Misc: Decision: trailer unverified; rename drops scope; supersede unrelated scopes accepted; pre-existing conflict noise; journal-head anchor command missing; unpinned deps/mutable action tags; sample workflow lacks timeout/concurrency | r5,r7,r6 | G6 | X16 batch: `decigraph anchor` prints journal head; rename detection warning; supersede scope check; dedupe pre-existing conflicts; pin docs/sample |
| G22 | Docs overstate: 'edits and deletions are detected', 'catch contradictions before merge', 'accepted text cannot be edited' | all | G2 | X17 docs rewrite after code lands: per-attacker table matches tests (a test cross-checks each documented 'Detected' claim against a forge test) |

Held up in all reports: concurrency (no lost writes up to 40 writers), naive tamper detection, policy-weakening detection judged on base, verify_approvals fail-closed behaviour, one-file-per-record merges.

## Added from r1 (score 4)
| ID | Finding | n | Goal | Fixing unit |
|----|---------|---|------|-------------|
| G23 | Deleting a conflicts_with edge in the same PR that accepts the contradicting decision passes even at --fail-on warnings (link removal only checked when BOTH ends were accepted at base; edge deletion has no journal cross-check) | r1 | G4 | X4b: any removed conflicts_with edge, and any hand-deleted edge without a journaled unlink, is an error when either end is accepted at head |
| G24 | Re-proposing a SUPERSEDED decision's title/subject is not flagged; near-duplicate and paraphrase/semantic contradictions ("floats" vs "integer cents") missed; propose prints ~50 unfiltered same-scope lines | r1 | G4 | X8 (add superseded re-proposal warning, relevance ranking and cap on the same-scope list) |
| G25 | With approvers: [] (the init default) two e-mails of one person satisfy required_approvals 2 (sybil approvals) | r1,r5 | G1 | X10b: doctor/review warn when approvers is empty and required_approvals > 1 or verify_approvals off; init asks for an approvers list |
| G26 | `validate` says valid for a hand-edited accepted decision that `verify` fails; decigraph-mcp has no --root while `decigraph mcp --root` does; scope_path_missing noise at scale | r1 | G6 | X16 batch |
| G27 | squash/multi-person commit produces one warning per event (32 for 48 events) | r1 | G6 | X2b: one aggregated finding per commit |

## Added from r3 (score 4)
| ID | Finding | n | Goal | Fixing unit |
|----|---------|---|------|-------------|
| G28 | path_approvers is enforced only by the service; `review` never applies it (accept as a non-approver with config temporarily stripped, then restore: review passes). The same trick with `approvers` IS caught | r3 | G1 | X18: review replays every deciding event against BASE path_approvers (accept/approve/reject/deprecate/supersede/confirm) |
| G29 | path_approvers matching holes: glob scopes, rescope of an accepted decision via amend, component/tag-only scope, unnormalised `a//b` paths | r3 | G1 | X18: normalise paths; globs match any rule path they can cover; amend scope of an accepted decision is governed; decisions with no paths but a component map via component->path rule or require lead approvers |
| G30 | verify_approvals incompatible with per-team ownership: only CODEOWNERS of `.decisions/` counts; decisions live in one flat dir | r3,r6 | G1 | X18b: a path_approvers owner who approved the PR on GitHub (via identities) counts as a verified approver for decisions in their paths, replacing the whole-directory CODEOWNERS requirement when path_approvers apply |
| G31 | accept vs reject of one decision on two branches: manual git conflict, resolved merge passes review (warning) but verify fails (hash_mismatch) | r3,r1,r2 | G4 | X5: same repair/merge helper; review and verify must agree (hash_mismatch is also an error in review on merged trees) |
| G32 | path_approvers undocumented, absent from doctor; config template says identities 'Not used yet'; plus-addressed emails count as separate people when verify_approvals off | r3 | G6 | X10b/X17 |
| G33 | Lock failures under 5-way contention on a 283-decision repo (2 of 40 failed; agents without retry dropped 30 of 200 decisions) | r3,r5,r1 | G4 | X13 |

