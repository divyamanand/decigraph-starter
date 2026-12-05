---
schema_version: '1.4'
id: dec_5cf435fd00aa4556be4977afbaac65d9
revision: 1
title: Events a merge commit adds are attributed to the merge commit
status: proposed
summary: adding_commits also lists journal files that a merge commit adds against every parent, so repair
  events committed with the merge no longer look unattributable (shallow history warning).
context: ''
rationale: 'H59b: pm-guide step 7 made review exit 1 with a wrong shallow-history warning.'
alternatives: []
consequences: []
scope:
  repository: null
  components: []
  paths:
  - src/decigraph/authorship.py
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
created_at: '2026-12-05T00:31:06.299218Z'
updated_at: '2026-12-05T00:31:06.299218Z'
---

# Events a merge commit adds are attributed to the merge commit

**Status:** `proposed`  
**Decision ID:** `dec_5cf435fd00aa4556be4977afbaac65d9`  
**Revision:** `1`

## Summary

adding_commits also lists journal files that a merge commit adds against every parent, so repair events committed with the merge no longer look unattributable (shallow history warning).

## Context

_No context recorded._

## Rationale

H59b: pm-guide step 7 made review exit 1 with a wrong shallow-history warning.

## Alternatives considered

_No alternatives recorded._

## Consequences

_No consequences recorded._

## Scope

- Components: —
- Paths: src/decigraph/authorship.py
- Tags: —

## People

- Proposed by: agent:claude-code

---
_Generated from the YAML frontmatter. Edit frontmatter fields to change the record._
