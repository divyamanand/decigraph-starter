---
schema_version: '1.4'
id: dec_eac06c8ae380432bb22ae4c2ecbf04bf
revision: 1
title: 'Contradiction lookup is scope-agnostic: one shared topic word when scopes cannot tell decisions
  apart'
status: proposed
summary: A new or accepted decision with no path or component, or whose folder names share a subject word
  with the other, is compared by one shared title topic word with every overlapping-pair rule (candidate_conflict
  / triage_required). Unrelated folders keep the two-word cross_path_candidate warning.
context: ''
rationale: 'H57: review and propose were blind to contradictions when the proposal named a different folder,
  tags only or nothing; false positives measured equal to the same-path baseline (0/408, 2/330, 3/130).'
alternatives: []
consequences: []
scope:
  repository: null
  components: []
  paths:
  - src/decigraph/candidates.py
  - src/decigraph/overlap.py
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
created_at: '2026-12-05T00:30:00.774090Z'
updated_at: '2026-12-05T00:30:00.774090Z'
---

# Contradiction lookup is scope-agnostic: one shared topic word when scopes cannot tell decisions apart

**Status:** `proposed`  
**Decision ID:** `dec_eac06c8ae380432bb22ae4c2ecbf04bf`  
**Revision:** `1`

## Summary

A new or accepted decision with no path or component, or whose folder names share a subject word with the other, is compared by one shared title topic word with every overlapping-pair rule (candidate_conflict / triage_required). Unrelated folders keep the two-word cross_path_candidate warning.

## Context

_No context recorded._

## Rationale

H57: review and propose were blind to contradictions when the proposal named a different folder, tags only or nothing; false positives measured equal to the same-path baseline (0/408, 2/330, 3/130).

## Alternatives considered

_No alternatives recorded._

## Consequences

_No consequences recorded._

## Scope

- Components: —
- Paths: src/decigraph/candidates.py, src/decigraph/overlap.py
- Tags: —

## People

- Proposed by: agent:claude-code

---
_Generated from the YAML frontmatter. Edit frontmatter fields to change the record._
