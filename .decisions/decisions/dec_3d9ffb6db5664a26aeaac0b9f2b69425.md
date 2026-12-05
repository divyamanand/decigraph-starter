---
schema_version: '1.4'
id: dec_3d9ffb6db5664a26aeaac0b9f2b69425
revision: 1
title: doctor --strict requires explicit approvers
status: proposed
summary: An empty approvers list lets any e-mail count as a person, so doctor --strict lists it as a missing
  rollout item; the checklist and init template say so. Plain doctor still exits 0.
context: ''
rationale: ''
alternatives: []
consequences: []
scope:
  repository: null
  components: []
  paths:
  - src/decigraph/doctor.py
  - docs/rollout-checklist.md
  tags: []
proposed_by: agent:claude-code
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
created_at: '2026-12-05T00:26:15.651284Z'
updated_at: '2026-12-05T00:26:15.651284Z'
---

# doctor --strict requires explicit approvers

**Status:** `proposed`  
**Decision ID:** `dec_3d9ffb6db5664a26aeaac0b9f2b69425`  
**Revision:** `1`

## Summary

An empty approvers list lets any e-mail count as a person, so doctor --strict lists it as a missing rollout item; the checklist and init template say so. Plain doctor still exits 0.

## Context

_No context recorded._

## Rationale

_No rationale recorded._

## Alternatives considered

_No alternatives recorded._

## Consequences

_No consequences recorded._

## Scope

- Components: —
- Paths: src/decigraph/doctor.py, docs/rollout-checklist.md
- Tags: —

## People

- Proposed by: agent:claude-code

---
_Generated from the YAML frontmatter. Edit frontmatter fields to change the record._
