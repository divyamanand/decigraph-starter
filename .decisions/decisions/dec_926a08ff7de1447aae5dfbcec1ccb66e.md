---
schema_version: '1.4'
id: dec_926a08ff7de1447aae5dfbcec1ccb66e
revision: 1
title: Late commits are info, local review skips platform-only checks as info
status: proposed
summary: event_recorded_earlier (info) replaces event_timestamp_skew for events dated before their commit
  unless older than their chain predecessor or the base commit; review --local reports verification_skipped_local
  (info), CI keeps verification_skipped as an error; a reasoned unlink of a conflict by a permitted human
  is conflict_link_unlinked (info).
context: ''
rationale: H13, H14 and H18 were false-positive failures for honest workflows. CI behaviour is unchanged
  where it protects the gate.
alternatives: []
consequences: []
scope:
  repository: null
  components: []
  paths:
  - src/decigraph/authorship.py
  - src/decigraph/review.py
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
created_at: '2026-12-04T20:59:16.887076Z'
updated_at: '2026-12-04T20:59:16.887076Z'
---

# Late commits are info, local review skips platform-only checks as info

**Status:** `proposed`  
**Decision ID:** `dec_926a08ff7de1447aae5dfbcec1ccb66e`  
**Revision:** `1`

## Summary

event_recorded_earlier (info) replaces event_timestamp_skew for events dated before their commit unless older than their chain predecessor or the base commit; review --local reports verification_skipped_local (info), CI keeps verification_skipped as an error; a reasoned unlink of a conflict by a permitted human is conflict_link_unlinked (info).

## Context

_No context recorded._

## Rationale

H13, H14 and H18 were false-positive failures for honest workflows. CI behaviour is unchanged where it protects the gate.

## Alternatives considered

_No alternatives recorded._

## Consequences

_No consequences recorded._

## Scope

- Components: —
- Paths: src/decigraph/authorship.py, src/decigraph/review.py
- Tags: —

## People

- Proposed by: agent:wave8-y4

---
_Generated from the YAML frontmatter. Edit frontmatter fields to change the record._
