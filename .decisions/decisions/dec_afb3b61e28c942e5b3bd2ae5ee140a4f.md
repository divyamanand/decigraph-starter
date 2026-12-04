---
schema_version: '1.4'
id: dec_afb3b61e28c942e5b3bd2ae5ee140a4f
revision: 1
title: Only top-level dec_<id>.md, journal/*.json and graph/edges/edge_*.json are records; anything else
  there is stray_decision_file
status: proposed
summary: One shared definition (decigraph.layout) of record files for loader, verify, validate and review.
  Subfolders, .bak copies, wrong names and symlinks under decisions/, journal/, graph/ are errors.
context: ''
rationale: A decision moved into decisions/archive/ was invisible to list/why/hook while review/validate/verify
  stayed green (H6).
alternatives: []
consequences: []
scope:
  repository: null
  components: []
  paths:
  - src/decigraph/layout.py
  - src/decigraph/verify.py
  - src/decigraph/review.py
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
created_at: '2026-12-04T20:51:13.701358Z'
updated_at: '2026-12-04T20:51:13.701358Z'
---

# Only top-level dec_<id>.md, journal/*.json and graph/edges/edge_*.json are records; anything else there is stray_decision_file

**Status:** `proposed`  
**Decision ID:** `dec_afb3b61e28c942e5b3bd2ae5ee140a4f`  
**Revision:** `1`

## Summary

One shared definition (decigraph.layout) of record files for loader, verify, validate and review. Subfolders, .bak copies, wrong names and symlinks under decisions/, journal/, graph/ are errors.

## Context

_No context recorded._

## Rationale

A decision moved into decisions/archive/ was invisible to list/why/hook while review/validate/verify stayed green (H6).

## Alternatives considered

_No alternatives recorded._

## Consequences

_No consequences recorded._

## Scope

- Components: —
- Paths: src/decigraph/layout.py, src/decigraph/verify.py, src/decigraph/review.py
- Tags: —

## People

- Proposed by: agent:wave8-y2

---
_Generated from the YAML frontmatter. Edit frontmatter fields to change the record._
