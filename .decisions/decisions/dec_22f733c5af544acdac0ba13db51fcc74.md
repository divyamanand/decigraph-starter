---
schema_version: '1.4'
id: dec_22f733c5af544acdac0ba13db51fcc74
revision: 1
title: Team CODEOWNERS entries resolve through the teams API or codeowner_teams from the base config
status: proposed
summary: A team owner of config.yaml can approve policy onboarding when its members are readable from
  GitHub or listed under codeowner_teams in the BASE policy (never the head's); adding a member is a widening
  that needs a CODEOWNER approval; unresolved teams are named in the error and by doctor.
context: ''
rationale: ''
alternatives: []
consequences: []
scope:
  repository: null
  components: []
  paths:
  - src/decigraph/review.py
  - src/decigraph/approvals_check.py
  - src/decigraph/service/policy.py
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
created_at: '2026-12-05T00:26:15.916889Z'
updated_at: '2026-12-05T00:26:15.916889Z'
---

# Team CODEOWNERS entries resolve through the teams API or codeowner_teams from the base config

**Status:** `proposed`  
**Decision ID:** `dec_22f733c5af544acdac0ba13db51fcc74`  
**Revision:** `1`

## Summary

A team owner of config.yaml can approve policy onboarding when its members are readable from GitHub or listed under codeowner_teams in the BASE policy (never the head's); adding a member is a widening that needs a CODEOWNER approval; unresolved teams are named in the error and by doctor.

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
- Paths: src/decigraph/review.py, src/decigraph/approvals_check.py, src/decigraph/service/policy.py
- Tags: —

## People

- Proposed by: agent:claude-code

---
_Generated from the YAML frontmatter. Edit frontmatter fields to change the record._
