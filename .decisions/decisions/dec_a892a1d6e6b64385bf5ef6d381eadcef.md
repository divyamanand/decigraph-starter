---
schema_version: '1.4'
id: dec_a892a1d6e6b64385bf5ef6d381eadcef
revision: 1
title: Review judges new deciding events by the base tip policy as well as the merge-base policy
status: proposed
summary: When the base ref has moved past the merge-base, review also judges new accept, approve and similar
  events by the policy file on the base tip; the stricter wins.
context: ''
rationale: A branch cut before an offboarding or tightening would otherwise be judged by the old rules.
alternatives: []
consequences: []
scope:
  repository: null
  components: []
  paths:
  - src/decigraph/review.py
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
created_at: '2026-12-05T03:55:59.024631Z'
updated_at: '2026-12-05T03:55:59.024631Z'
---

# Review judges new deciding events by the base tip policy as well as the merge-base policy

**Status:** `proposed`  
**Decision ID:** `dec_a892a1d6e6b64385bf5ef6d381eadcef`  
**Revision:** `1`

## Summary

When the base ref has moved past the merge-base, review also judges new accept, approve and similar events by the policy file on the base tip; the stricter wins.

## Context

_No context recorded._

## Rationale

A branch cut before an offboarding or tightening would otherwise be judged by the old rules.

## Alternatives considered

_No alternatives recorded._

## Consequences

_No consequences recorded._

## Scope

- Components: —
- Paths: src/decigraph/review.py
- Tags: —

## People

- Proposed by: agent:claude-code

---
_Generated from the YAML frontmatter. Edit frontmatter fields to change the record._
