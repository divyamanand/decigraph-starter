---
schema_version: '1.3'
id: dec_7583eb14ec1444acbf7b4b7ff35ddafb
revision: 1
title: Amend takes an optional --expected-revision guard
status: proposed
summary: 'amend, accept, approve, reject and deprecate accept --expected-revision N (MCP amend_decision:
  expected_revision) and refuse with ''changed since revision N (now M); re-read and retry'' when the
  stored revision differs. The check runs inside the existing lock, so atomicity and the journal format
  are unchanged. Without the flag nothing is refused.'
context: ''
rationale: Parallel amends were last-write-wins with no notice (F14). Opt-in keeps existing scripts working.
alternatives: []
consequences: []
scope:
  repository: null
  components: []
  paths:
  - src/decigraph/cli.py
  - src/decigraph/service/service.py
  tags: []
proposed_by: agent:builder-a11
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
created_at: '2026-12-04T18:31:32.615374Z'
updated_at: '2026-12-04T18:31:32.615374Z'
---

# Amend takes an optional --expected-revision guard

**Status:** `proposed`  
**Decision ID:** `dec_7583eb14ec1444acbf7b4b7ff35ddafb`  
**Revision:** `1`

## Summary

amend, accept, approve, reject and deprecate accept --expected-revision N (MCP amend_decision: expected_revision) and refuse with 'changed since revision N (now M); re-read and retry' when the stored revision differs. The check runs inside the existing lock, so atomicity and the journal format are unchanged. Without the flag nothing is refused.

## Context

_No context recorded._

## Rationale

Parallel amends were last-write-wins with no notice (F14). Opt-in keeps existing scripts working.

## Alternatives considered

_No alternatives recorded._

## Consequences

_No consequences recorded._

## Scope

- Components: —
- Paths: src/decigraph/cli.py, src/decigraph/service/service.py
- Tags: —

## People

- Proposed by: agent:builder-a11

---
_Generated from the YAML frontmatter. Edit frontmatter fields to change the record._
