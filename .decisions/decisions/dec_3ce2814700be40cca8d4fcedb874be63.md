---
schema_version: '1.4'
id: dec_3ce2814700be40cca8d4fcedb874be63
revision: 1
title: Review, verify and validate integrity checks never use the parse cache
status: proposed
summary: review and verify parse every record from file bytes; the parse cache only serves non-integrity
  reads. Local reads (show, why, status, list, search, hook, MCP) warn when a decision file does not match
  its newest journal event.
context: ''
rationale: A poisoned or stale cache entry must not hide a hand edit (H16).
alternatives: []
consequences: []
scope:
  repository: null
  components: []
  paths:
  - src/decigraph/review.py
  - src/decigraph/index_cache.py
  tags: []
proposed_by: agent:wave8-y5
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
created_at: '2026-12-04T20:59:56.404389Z'
updated_at: '2026-12-04T20:59:56.404389Z'
---

# Review, verify and validate integrity checks never use the parse cache

**Status:** `proposed`  
**Decision ID:** `dec_3ce2814700be40cca8d4fcedb874be63`  
**Revision:** `1`

## Summary

review and verify parse every record from file bytes; the parse cache only serves non-integrity reads. Local reads (show, why, status, list, search, hook, MCP) warn when a decision file does not match its newest journal event.

## Context

_No context recorded._

## Rationale

A poisoned or stale cache entry must not hide a hand edit (H16).

## Alternatives considered

_No alternatives recorded._

## Consequences

_No consequences recorded._

## Scope

- Components: —
- Paths: src/decigraph/review.py, src/decigraph/index_cache.py
- Tags: —

## People

- Proposed by: agent:wave8-y5

---
_Generated from the YAML frontmatter. Edit frontmatter fields to change the record._
