---
schema_version: '1.4'
id: dec_708c229f623a4effb6a4b68fff50ab4a
revision: 1
title: Review 'By' lists every actor who wrote new events for the decision
status: proposed
summary: The By column shows all distinct actors (proposer first), 'no journal event' for a change no
  event explains and 'not recorded' for a deleted decision, instead of the last actor or 'unknown'.
context: ''
rationale: The last actor made an added decision look like someone else's proposal.
alternatives: []
consequences: []
scope:
  repository: null
  components: []
  paths:
  - src/decigraph/review.py
  tags: []
proposed_by: agent:wave9-z4z9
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
created_at: '2026-12-04T21:45:21.623291Z'
updated_at: '2026-12-04T21:45:21.623291Z'
---

# Review 'By' lists every actor who wrote new events for the decision

**Status:** `proposed`  
**Decision ID:** `dec_708c229f623a4effb6a4b68fff50ab4a`  
**Revision:** `1`

## Summary

The By column shows all distinct actors (proposer first), 'no journal event' for a change no event explains and 'not recorded' for a deleted decision, instead of the last actor or 'unknown'.

## Context

_No context recorded._

## Rationale

The last actor made an added decision look like someone else's proposal.

## Alternatives considered

_No alternatives recorded._

## Consequences

_No consequences recorded._

## Scope

- Components: —
- Paths: src/decigraph/review.py
- Tags: —

## People

- Proposed by: agent:wave9-z4z9

---
_Generated from the YAML frontmatter. Edit frontmatter fields to change the record._
