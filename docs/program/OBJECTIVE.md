# DeciGraph production-readiness objective (FROZEN)

Status: FROZEN on 2026-12-04. Changing anything below needs the owner's explicit approval.
Checkpoints may only add rows to docs/program/CHECKPOINTS.md; they never edit this file.

## Objective
DeciGraph can be adopted by an engineering organisation to record, trace and control decisions made by
humans and AI-agent swarms, so that agents cannot silently contradict or repeat decisions, and the audit
trail cannot be forged or bypassed by a casual or accidental actor.

## Goals (each is measurable)
- G1 Identity: an approval counts only if the platform (GitHub reviews + CODEOWNERS) confirms it.
- G2 Gate: hand-edited/deleted accepted decisions and journal tampering fail the PR check; all legitimate
  workflows pass with zero false positives.
- G3 Release: versioned, tagged (v1), installable package; changelog + semver policy; `decigraph migrate`.
- G4 Swarm control: concurrent agents in one repo get consistent answers; contradictions and re-litigation
  of accepted decisions are surfaced before merge (candidate detection, humans confirm links).
- G5 Scale: pre-edit hook and queries stay fast at 5,000 decisions (benchmark test, budget set in A0).
- G6 Field-proven: a panel of independent reviewer teams each build their own project with DeciGraph and
  rate it practical.

## Design defaults (assumed until the owner says otherwise; recorded in .decisions/)
- Journal integrity uses a per-record hash chain (not one global chain).
- Stale or dismissed GitHub approvals do not count.
- Journal is append-only; `migrate` never rewrites it.

## Non-goals
Defending against a repo admin who disables branch protection; GitLab/Bitbucket; org/multi-repo support
(follow-up objective); semantic/embedding search as a gate.

## Baseline (measured 2026-12-04, before any work)
- 198 tests pass, 2 fail (tests/test_lock_and_identity.py: test_second_process_waits_then_reports_busy,
  test_parallel_processes_all_succeed), tests/test_mcp_server.py cannot import (fastmcp not installed here).
- Package 1.0.0, not tagged for Action pinning, no migrate command, journal schema 1.0, no hashes.

## Definition of done (ALL must hold)
1. Every unit in the 21-unit plan merged on the dev branch, each with tests that failed before the change.
2. Full suite green (including the two baseline failures and the MCP tests), >=90% coverage on new modules.
3. Every finding from reviewers is closed by a deterministic test or documented repro, not by opinion.
4. Reviewer panel: >=7 independent reviewer teams, each building a distinct project (different language,
   size, and agent-swarm pattern) in an isolated directory, recording its decisions in DeciGraph, and
   attempting at least one forgery/bypass. Each scores production-readiness; ALL score >=9/10 with no open
   blocker, in two consecutive rounds with no code change between them.
5. Owner-only gates left to the owner: real PyPI publish, branch protection, merging to main.

## Divergence rule
A step diverges if it is not required by a goal above. Diverged work is reverted or moved to a follow-up list.

## Stop conditions (so "keep going" is bounded and honest)
Stop and report to the owner when: done criteria are met; OR 3 consecutive checkpoints show no score
improvement; OR an owner-only gate is needed; OR a step needs an action in CLAUDE.md's forbidden list
(GitHub Actions dispatch/re-run, load tests on shared systems).
