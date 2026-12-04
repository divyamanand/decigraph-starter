---
schema_version: '1.4'
id: dec_acc845633ce7491eab9e4baded37c592
revision: 1
title: status works on ids and lists only approvals you can give
status: proposed
summary: cmd_status keys proposals by id (no Decision equality) and DecisionService.may_approve filters
  the waiting list by approvers, path_approvers, agent rules, authorship and earlier sign-offs.
context: ''
rationale: ''
alternatives: []
consequences: []
scope:
  repository: null
  components: []
  paths:
  - src/decigraph/cli.py
  - src/decigraph/service/service.py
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
created_at: '2026-12-04T22:35:58.103259Z'
updated_at: '2026-12-04T22:35:58.103259Z'
---

# status works on ids and lists only approvals you can give

**Status:** `proposed`  
**Decision ID:** `dec_acc845633ce7491eab9e4baded37c592`  
**Revision:** `1`

## Summary

cmd_status keys proposals by id (no Decision equality) and DecisionService.may_approve filters the waiting list by approvers, path_approvers, agent rules, authorship and earlier sign-offs.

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
- Paths: src/decigraph/cli.py, src/decigraph/service/service.py
- Tags: —

## People

- Proposed by: agent:claude-code

---
_Generated from the YAML frontmatter. Edit frontmatter fields to change the record._
