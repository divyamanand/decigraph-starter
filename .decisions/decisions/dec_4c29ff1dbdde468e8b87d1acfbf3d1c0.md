---
schema_version: '1.3'
id: dec_4c29ff1dbdde468e8b87d1acfbf3d1c0
revision: 1
title: New repositories default to allow_agent_accept false
status: proposed
summary: Round-1 finding F21. decigraph init writes false for new repos only; an existing config.yaml
  is never rewritten; --allow-agent-accept opts in and --no-agent-accept stays as a hidden no-op.
context: ''
rationale: ''
alternatives: []
consequences: []
scope:
  repository: null
  components: []
  paths:
  - src/decigraph/cli.py
  tags:
  - A10
proposed_by: agent:builder-a10j1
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
created_at: '2026-12-04T18:23:50.949693Z'
updated_at: '2026-12-04T18:23:50.949693Z'
---

# New repositories default to allow_agent_accept false

**Status:** `proposed`  
**Decision ID:** `dec_4c29ff1dbdde468e8b87d1acfbf3d1c0`  
**Revision:** `1`

## Summary

Round-1 finding F21. decigraph init writes false for new repos only; an existing config.yaml is never rewritten; --allow-agent-accept opts in and --no-agent-accept stays as a hidden no-op.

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
- Paths: src/decigraph/cli.py
- Tags: A10

## People

- Proposed by: agent:builder-a10j1

---
_Generated from the YAML frontmatter. Edit frontmatter fields to change the record._
