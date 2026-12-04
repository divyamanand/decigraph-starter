---
schema_version: '1.4'
id: dec_5a20cddabda94034b33fd3d26a7bfba8
revision: 1
title: Hook output quotes sanitised decision text as data
status: proposed
summary: Hooks strip control and format characters, flatten whitespace, cap title/summary length and prefix
  decision lines with '>' under a note that they are quoted data, not instructions.
context: ''
rationale: Decision text is attacker-influenced; hooks inject it into agent context.
alternatives: []
consequences: []
scope:
  repository: null
  components: []
  paths:
  - src/decigraph/agent_hooks.py
  tags: []
proposed_by: agent:wave5-d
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
created_at: '2026-12-04T19:39:41.702644Z'
updated_at: '2026-12-04T19:39:41.702644Z'
---

# Hook output quotes sanitised decision text as data

**Status:** `proposed`  
**Decision ID:** `dec_5a20cddabda94034b33fd3d26a7bfba8`  
**Revision:** `1`

## Summary

Hooks strip control and format characters, flatten whitespace, cap title/summary length and prefix decision lines with '>' under a note that they are quoted data, not instructions.

## Context

_No context recorded._

## Rationale

Decision text is attacker-influenced; hooks inject it into agent context.

## Alternatives considered

_No alternatives recorded._

## Consequences

_No consequences recorded._

## Scope

- Components: —
- Paths: src/decigraph/agent_hooks.py
- Tags: —

## People

- Proposed by: agent:wave5-d

---
_Generated from the YAML frontmatter. Edit frontmatter fields to change the record._
