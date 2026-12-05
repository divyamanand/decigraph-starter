---
schema_version: '1.4'
id: dec_5b7e6fdbe4f2476daeed9ec2248f453c
revision: 1
title: A normal quorum does not count as a bulk action
status: proposed
summary: bulk_action ignores accept and approve events on decisions that two or more different people
  acted on in the same change; one person deciding a batch alone is still flagged.
context: ''
rationale: Three approvers each using --all-ready is the intended workflow, not a rubber stamp.
alternatives: []
consequences: []
scope:
  repository: null
  components: []
  paths:
  - src/decigraph
  tags: []
proposed_by: agent:af5-builder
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
created_at: '2026-12-05T03:53:35.354880Z'
updated_at: '2026-12-05T03:53:35.354880Z'
---

# A normal quorum does not count as a bulk action

**Status:** `proposed`  
**Decision ID:** `dec_5b7e6fdbe4f2476daeed9ec2248f453c`  
**Revision:** `1`

## Summary

bulk_action ignores accept and approve events on decisions that two or more different people acted on in the same change; one person deciding a batch alone is still flagged.

## Context

_No context recorded._

## Rationale

Three approvers each using --all-ready is the intended workflow, not a rubber stamp.

## Alternatives considered

_No alternatives recorded._

## Consequences

_No consequences recorded._

## Scope

- Components: —
- Paths: src/decigraph
- Tags: —

## People

- Proposed by: agent:af5-builder

---
_Generated from the YAML frontmatter. Edit frontmatter fields to change the record._
