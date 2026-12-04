---
schema_version: '1.4'
id: dec_f2767fac701f4db5aad91b4fa4cad6cf
revision: 1
title: Report same-topic conflicts across non-overlapping paths as a warning only
status: proposed
summary: Accepted decisions on sibling paths whose titles share two strong topic words and take opposite
  choices produce cross_path_candidate, a warning that never becomes triage_required.
context: ''
rationale: Different-path restatements were missed. Scopes say the areas are separate, so the finding
  must not block; an inverted title-word index keeps it cheap at thousands of decisions.
alternatives: []
consequences: []
scope:
  repository: null
  components: []
  paths:
  - src/decigraph/candidates.py
  tags:
  - h29
proposed_by: agent:z5-builder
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
created_at: '2026-12-04T21:51:39.718524Z'
updated_at: '2026-12-04T21:51:39.718524Z'
---

# Report same-topic conflicts across non-overlapping paths as a warning only

**Status:** `proposed`  
**Decision ID:** `dec_f2767fac701f4db5aad91b4fa4cad6cf`  
**Revision:** `1`

## Summary

Accepted decisions on sibling paths whose titles share two strong topic words and take opposite choices produce cross_path_candidate, a warning that never becomes triage_required.

## Context

_No context recorded._

## Rationale

Different-path restatements were missed. Scopes say the areas are separate, so the finding must not block; an inverted title-word index keeps it cheap at thousands of decisions.

## Alternatives considered

_No alternatives recorded._

## Consequences

_No consequences recorded._

## Scope

- Components: —
- Paths: src/decigraph/candidates.py
- Tags: h29

## People

- Proposed by: agent:z5-builder

---
_Generated from the YAML frontmatter. Edit frontmatter fields to change the record._
