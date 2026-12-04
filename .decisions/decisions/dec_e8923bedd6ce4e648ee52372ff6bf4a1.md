---
schema_version: '1.4'
id: dec_e8923bedd6ce4e648ee52372ff6bf4a1
revision: 1
title: 'Per-decision journal chain is a DAG over prev_hash: forks and interleaving allowed, dangling or
  cyclic links are chain_broken'
status: proposed
summary: check_chain validates each event's prev_hash names an existing earlier event of its decision;
  repair relinks after the newest event and sorts the relink after it. A merge that drops another branch's
  amend/rescope/implement is merge_dropped_change (warning); repair prints it.
context: ''
rationale: Contiguous-order chain check failed two branches with interleaved events after merge and repair
  said nothing to repair (H7, H8).
alternatives: []
consequences: []
scope:
  repository: null
  components: []
  paths:
  - src/decigraph/verify.py
  - src/decigraph/repair.py
  tags: []
proposed_by: agent:wave8-y2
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
created_at: '2026-12-04T20:51:14.142838Z'
updated_at: '2026-12-04T20:51:14.142838Z'
---

# Per-decision journal chain is a DAG over prev_hash: forks and interleaving allowed, dangling or cyclic links are chain_broken

**Status:** `proposed`  
**Decision ID:** `dec_e8923bedd6ce4e648ee52372ff6bf4a1`  
**Revision:** `1`

## Summary

check_chain validates each event's prev_hash names an existing earlier event of its decision; repair relinks after the newest event and sorts the relink after it. A merge that drops another branch's amend/rescope/implement is merge_dropped_change (warning); repair prints it.

## Context

_No context recorded._

## Rationale

Contiguous-order chain check failed two branches with interleaved events after merge and repair said nothing to repair (H7, H8).

## Alternatives considered

_No alternatives recorded._

## Consequences

_No consequences recorded._

## Scope

- Components: —
- Paths: src/decigraph/verify.py, src/decigraph/repair.py
- Tags: —

## People

- Proposed by: agent:wave8-y2

---
_Generated from the YAML frontmatter. Edit frontmatter fields to change the record._
