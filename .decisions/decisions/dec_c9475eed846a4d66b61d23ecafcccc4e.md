---
schema_version: '1.3'
id: dec_c9475eed846a4d66b61d23ecafcccc4e
revision: 1
title: Journal event files are append-only against the merge-base
status: proposed
summary: 'review diffs .decisions/journal between the merge-base and head with rename detection off: a
  modified or type-changed file is journal_modified, a deleted one (including a rename''s old name) is
  journal_deleted, both errors. Added files are fine. Detection is by file, not by parsing events, so
  actor rewrites and timestamp backdating are caught.'
context: ''
rationale: ''
alternatives: []
consequences: []
scope:
  repository: null
  components: []
  paths:
  - src/decigraph/review.py
  tags:
  - J1
proposed_by: agent:builder-a10j1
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
created_at: '2026-12-04T18:25:17.121703Z'
updated_at: '2026-12-04T18:25:17.121703Z'
---

# Journal event files are append-only against the merge-base

**Status:** `proposed`  
**Decision ID:** `dec_c9475eed846a4d66b61d23ecafcccc4e`  
**Revision:** `1`

## Summary

review diffs .decisions/journal between the merge-base and head with rename detection off: a modified or type-changed file is journal_modified, a deleted one (including a rename's old name) is journal_deleted, both errors. Added files are fine. Detection is by file, not by parsing events, so actor rewrites and timestamp backdating are caught.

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
- Paths: src/decigraph/review.py
- Tags: J1

## People

- Proposed by: agent:builder-a10j1

---
_Generated from the YAML frontmatter. Edit frontmatter fields to change the record._
