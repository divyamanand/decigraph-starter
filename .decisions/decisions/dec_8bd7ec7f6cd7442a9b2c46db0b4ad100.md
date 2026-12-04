---
schema_version: '1.4'
id: dec_8bd7ec7f6cd7442a9b2c46db0b4ad100
revision: 1
title: Effects of a change to an accepted decision are judged against base policy, not the event label
status: proposed
summary: Review derives the effect (deprecate, supersede, rescope, confirm, implement) from the file diff
  and requires a journaled event with the matching action by an actor the base policy permits; other field
  changes are errors.
context: ''
rationale: Event labels are attacker-controlled; only the actual diff and the base policy are trustworthy.
alternatives: []
consequences: []
scope:
  repository: null
  components: []
  paths:
  - src/decigraph/review.py
  tags: []
proposed_by: agent:wave5-a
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
created_at: '2026-12-04T19:31:02.342681Z'
updated_at: '2026-12-04T19:31:02.342681Z'
---

# Effects of a change to an accepted decision are judged against base policy, not the event label

**Status:** `proposed`  
**Decision ID:** `dec_8bd7ec7f6cd7442a9b2c46db0b4ad100`  
**Revision:** `1`

## Summary

Review derives the effect (deprecate, supersede, rescope, confirm, implement) from the file diff and requires a journaled event with the matching action by an actor the base policy permits; other field changes are errors.

## Context

_No context recorded._

## Rationale

Event labels are attacker-controlled; only the actual diff and the base policy are trustworthy.

## Alternatives considered

_No alternatives recorded._

## Consequences

_No consequences recorded._

## Scope

- Components: —
- Paths: src/decigraph/review.py
- Tags: —

## People

- Proposed by: agent:wave5-a

---
_Generated from the YAML frontmatter. Edit frontmatter fields to change the record._
