---
schema_version: '1.4'
id: dec_ea9f6679a94e4f7b8aad9cb07ed5b354
revision: 1
title: Stuck proposals are one info line, not a new warning per pull request
status: proposed
summary: A proposal the base branch already cannot get approved is reported once as stuck_proposal (info)
  with the reject command; one a pull request makes stuck stays a new quorum_unreachable warning.
context: ''
rationale: Re-warning on every unrelated pull request trains people to ignore warnings.
alternatives: []
consequences: []
scope:
  repository: null
  components: []
  paths:
  - src/decigraph/review.py
  tags:
  - policy-diagnostics
proposed_by: agent:claude-r5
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
created_at: '2026-12-05T01:34:51.651890Z'
updated_at: '2026-12-05T01:34:51.651890Z'
---

# Stuck proposals are one info line, not a new warning per pull request

**Status:** `proposed`  
**Decision ID:** `dec_ea9f6679a94e4f7b8aad9cb07ed5b354`  
**Revision:** `1`

## Summary

A proposal the base branch already cannot get approved is reported once as stuck_proposal (info) with the reject command; one a pull request makes stuck stays a new quorum_unreachable warning.

## Context

_No context recorded._

## Rationale

Re-warning on every unrelated pull request trains people to ignore warnings.

## Alternatives considered

_No alternatives recorded._

## Consequences

_No consequences recorded._

## Scope

- Components: —
- Paths: src/decigraph/review.py
- Tags: policy-diagnostics

## People

- Proposed by: agent:claude-r5

---
_Generated from the YAML frontmatter. Edit frontmatter fields to change the record._
