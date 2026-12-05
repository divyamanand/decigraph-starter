---
schema_version: '1.4'
id: dec_25a97c5aede542cfa28c0db5140a7ee4
revision: 1
title: 'Bulk accept: compare each new decision in full with only the 12 most alike overlapping accepted
  ones'
status: proposed
summary: Review's candidate check is capped at 12 full comparisons per new decision (closest by title
  words plus every title duplicate); the rest are counted in an info finding candidate_compare_capped.
  Trades recall in very dense folders for linear time at thousands of decisions.
context: ''
rationale: Pair evaluation was quadratic (review of 3,800 decisions took 137 s); no sound cheap prefilter
  exists for the contradiction rules.
alternatives:
- name: Exact all-pairs
  description: ''
  rejected_reason: quadratic, minutes at 4,000
consequences: []
scope:
  repository: null
  components: []
  paths:
  - src/decigraph/candidates.py
  tags: []
proposed_by: agent:builder-t4
proposed_for: noreply@anthropic.com
decided_by: null
decided_at: null
approval: null
approvals: []
review_by: null
sources: []
implementation:
  status: not_started
  pull_requests: []
  commits: []
  notes: ''
created_at: '2026-12-05T00:43:53.581678Z'
updated_at: '2026-12-05T00:43:53.581678Z'
---

# Bulk accept: compare each new decision in full with only the 12 most alike overlapping accepted ones

**Status:** `proposed`  
**Decision ID:** `dec_25a97c5aede542cfa28c0db5140a7ee4`  
**Revision:** `1`

## Summary

Review's candidate check is capped at 12 full comparisons per new decision (closest by title words plus every title duplicate); the rest are counted in an info finding candidate_compare_capped. Trades recall in very dense folders for linear time at thousands of decisions.

## Context

_No context recorded._

## Rationale

Pair evaluation was quadratic (review of 3,800 decisions took 137 s); no sound cheap prefilter exists for the contradiction rules.

## Alternatives considered

### Exact all-pairs

_No description._

**Why not selected:** quadratic, minutes at 4,000

## Consequences

_No consequences recorded._

## Scope

- Components: —
- Paths: src/decigraph/candidates.py
- Tags: —

## People

- Proposed by: agent:builder-t4

---
_Generated from the YAML frontmatter. Edit frontmatter fields to change the record._
