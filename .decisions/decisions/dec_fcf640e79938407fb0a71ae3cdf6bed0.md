---
schema_version: '1.4'
id: dec_fcf640e79938407fb0a71ae3cdf6bed0
revision: 1
title: A dropped reject is a status regression unless an approver names the override
status: proposed
summary: A human reject that a merge resolution dropped is status_regression (error) when the file matches
  a branch tip and no later human accept or relink recording 'kept X over rejected' exists. repair --acknowledge
  refuses to keep a proposed or accepted file over a rejection unless --keep-over-rejection ID is given
  by an approver. merge_dropped_change also covers accept, reject, deprecate and supersede, except where
  the kept side has a newer status change.
context: ''
rationale: A silently reversed reject let a rejected proposal be accepted later. Old relinks written by
  earlier versions that say 'kept X over rejected' count as an explicit choice for backward compatibility.
alternatives: []
consequences: []
scope:
  repository: null
  components: []
  paths:
  - src/decigraph/verify.py
  - src/decigraph/repair.py
  tags: []
proposed_by: agent:builder-q5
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
created_at: '2026-12-05T01:38:18.737891Z'
updated_at: '2026-12-05T01:38:18.737891Z'
---

# A dropped reject is a status regression unless an approver names the override

**Status:** `proposed`  
**Decision ID:** `dec_fcf640e79938407fb0a71ae3cdf6bed0`  
**Revision:** `1`

## Summary

A human reject that a merge resolution dropped is status_regression (error) when the file matches a branch tip and no later human accept or relink recording 'kept X over rejected' exists. repair --acknowledge refuses to keep a proposed or accepted file over a rejection unless --keep-over-rejection ID is given by an approver. merge_dropped_change also covers accept, reject, deprecate and supersede, except where the kept side has a newer status change.

## Context

_No context recorded._

## Rationale

A silently reversed reject let a rejected proposal be accepted later. Old relinks written by earlier versions that say 'kept X over rejected' count as an explicit choice for backward compatibility.

## Alternatives considered

_No alternatives recorded._

## Consequences

_No consequences recorded._

## Scope

- Components: —
- Paths: src/decigraph/verify.py, src/decigraph/repair.py
- Tags: —

## People

- Proposed by: agent:builder-q5

---
_Generated from the YAML frontmatter. Edit frontmatter fields to change the record._
