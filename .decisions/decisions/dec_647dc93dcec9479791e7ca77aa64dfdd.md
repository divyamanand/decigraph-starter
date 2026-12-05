---
schema_version: '1.4'
id: dec_647dc93dcec9479791e7ca77aa64dfdd
revision: 1
title: Overlap findings are summarised per component above 300 changed decisions
status: proposed
summary: review lists one info finding per shared component instead of every pair when more than 300 decisions
  changed.
context: ''
rationale: Pair listing was quadratic in memory and time.
alternatives: []
consequences: []
scope:
  repository: null
  components: []
  paths:
  - src/decigraph/review.py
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
created_at: '2026-12-05T00:43:54.263352Z'
updated_at: '2026-12-05T00:43:54.263352Z'
---

# Overlap findings are summarised per component above 300 changed decisions

**Status:** `proposed`  
**Decision ID:** `dec_647dc93dcec9479791e7ca77aa64dfdd`  
**Revision:** `1`

## Summary

review lists one info finding per shared component instead of every pair when more than 300 decisions changed.

## Context

_No context recorded._

## Rationale

Pair listing was quadratic in memory and time.

## Alternatives considered

_No alternatives recorded._

## Consequences

_No consequences recorded._

## Scope

- Components: —
- Paths: src/decigraph/review.py
- Tags: —

## People

- Proposed by: agent:builder-t4

---
_Generated from the YAML frontmatter. Edit frontmatter fields to change the record._
