---
schema_version: '1.4'
id: dec_9ba7020cc0f640f8b891fa12efeb6fc9
revision: 1
title: doctor --strict is the rollout readiness gate
status: proposed
summary: doctor --strict exits 1 and lists each missing item among verify_approvals, require_signed_commits,
  CODEOWNERS for .decisions and the merge driver; plain doctor still exits 0
context: ''
rationale: Agent-swarm protection is advisory until these are on; a machine-checkable gate makes rollout
  verifiable
alternatives: []
consequences: []
scope:
  repository: null
  components: []
  paths:
  - src/decigraph/doctor.py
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
created_at: '2026-12-04T23:28:28.705933Z'
updated_at: '2026-12-04T23:28:28.705933Z'
---

# doctor --strict is the rollout readiness gate

**Status:** `proposed`  
**Decision ID:** `dec_9ba7020cc0f640f8b891fa12efeb6fc9`  
**Revision:** `1`

## Summary

doctor --strict exits 1 and lists each missing item among verify_approvals, require_signed_commits, CODEOWNERS for .decisions and the merge driver; plain doctor still exits 0

## Context

_No context recorded._

## Rationale

Agent-swarm protection is advisory until these are on; a machine-checkable gate makes rollout verifiable

## Alternatives considered

_No alternatives recorded._

## Consequences

_No consequences recorded._

## Scope

- Components: —
- Paths: src/decigraph/doctor.py
- Tags: —

## People

- Proposed by: agent:claude-code

---
_Generated from the YAML frontmatter. Edit frontmatter fields to change the record._
