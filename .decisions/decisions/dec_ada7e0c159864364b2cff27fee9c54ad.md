---
schema_version: '1.4'
id: dec_ada7e0c159864364b2cff27fee9c54ad
revision: 1
title: Impossible approval quorums are warned about, not silent
status: proposed
summary: doctor, validate and review emit quorum_unreachable (warning) when approvers, a path_approvers
  rule or lead_approvers cannot reach required_approvals (plus one without self-approval), or a decision
  touches rules with no common approver.
context: ''
rationale: Sole-owner and small-pool deadlocks were invisible until someone tried to approve (H11). Escape
  is an onboarding pull request approved by a CODEOWNER.
alternatives: []
consequences: []
scope:
  repository: null
  components: []
  paths:
  - src/decigraph/reachability.py
  tags: []
proposed_by: agent:wave8-y4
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
created_at: '2026-12-04T20:59:16.630228Z'
updated_at: '2026-12-04T20:59:16.630228Z'
---

# Impossible approval quorums are warned about, not silent

**Status:** `proposed`  
**Decision ID:** `dec_ada7e0c159864364b2cff27fee9c54ad`  
**Revision:** `1`

## Summary

doctor, validate and review emit quorum_unreachable (warning) when approvers, a path_approvers rule or lead_approvers cannot reach required_approvals (plus one without self-approval), or a decision touches rules with no common approver.

## Context

_No context recorded._

## Rationale

Sole-owner and small-pool deadlocks were invisible until someone tried to approve (H11). Escape is an onboarding pull request approved by a CODEOWNER.

## Alternatives considered

_No alternatives recorded._

## Consequences

_No consequences recorded._

## Scope

- Components: —
- Paths: src/decigraph/reachability.py
- Tags: —

## People

- Proposed by: agent:wave8-y4

---
_Generated from the YAML frontmatter. Edit frontmatter fields to change the record._
