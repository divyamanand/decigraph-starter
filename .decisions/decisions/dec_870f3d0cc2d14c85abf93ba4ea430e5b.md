---
schema_version: '1.4'
id: dec_870f3d0cc2d14c85abf93ba4ea430e5b
revision: 1
title: Path index with directory-fingerprint freshness for hook and why lookups
status: proposed
summary: A small index of accepted decisions' scope paths (literal prefix dictionary plus a short list
  of globs) selects candidate decisions for a path; only candidates are read and re-checked with the real
  matcher. Freshness is a fingerprint of name, size, mtime, ctime and inode of every decision file; any
  change forces a full reload.
context: ''
rationale: The pre-edit hook runs before every agent edit and must answer in under one second at 5,000
  decisions. The index is advisory only; verify, validate and review never use it, and a mismatch falls
  back to the full scan, so answers equal the uncached path.
alternatives:
- name: Always load all decisions
  description: ''
  rejected_reason: Costs more than the 1s hook budget at 5,000 decisions.
consequences: []
scope:
  repository: null
  components:
  - performance
  paths:
  - src/decigraph/path_index.py
  - src/decigraph/agent_hooks.py
  tags:
  - G5
proposed_by: agent:wave5-e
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
created_at: '2026-12-04T19:42:10.583923Z'
updated_at: '2026-12-04T19:42:10.583923Z'
---

# Path index with directory-fingerprint freshness for hook and why lookups

**Status:** `proposed`  
**Decision ID:** `dec_870f3d0cc2d14c85abf93ba4ea430e5b`  
**Revision:** `1`

## Summary

A small index of accepted decisions' scope paths (literal prefix dictionary plus a short list of globs) selects candidate decisions for a path; only candidates are read and re-checked with the real matcher. Freshness is a fingerprint of name, size, mtime, ctime and inode of every decision file; any change forces a full reload.

## Context

_No context recorded._

## Rationale

The pre-edit hook runs before every agent edit and must answer in under one second at 5,000 decisions. The index is advisory only; verify, validate and review never use it, and a mismatch falls back to the full scan, so answers equal the uncached path.

## Alternatives considered

### Always load all decisions

_No description._

**Why not selected:** Costs more than the 1s hook budget at 5,000 decisions.

## Consequences

_No consequences recorded._

## Scope

- Components: performance
- Paths: src/decigraph/path_index.py, src/decigraph/agent_hooks.py
- Tags: G5

## People

- Proposed by: agent:wave5-e

---
_Generated from the YAML frontmatter. Edit frontmatter fields to change the record._
