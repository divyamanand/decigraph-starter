---
schema_version: '1.4'
id: dec_d41ea0627fe54af59a9fe7671ffd0cb6
revision: 1
title: Import infers scope from existing paths named in the text and warns about decisions left without
  scope
status: proposed
summary: Markdown and JSON imports use existing files and folders named in a decision's text as its scope;
  imported decisions still without path or component are listed in a warning, and accept --all-ready counts
  accepted decisions without scope.
context: ''
rationale: 'H57: imported ADRs carried no path, so they never conflicted and never showed in why.'
alternatives: []
consequences: []
scope:
  repository: null
  components: []
  paths:
  - src/decigraph/importer.py
  - src/decigraph/cli.py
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
created_at: '2026-12-05T00:30:06.194498Z'
updated_at: '2026-12-05T00:30:06.194498Z'
---

# Import infers scope from existing paths named in the text and warns about decisions left without scope

**Status:** `proposed`  
**Decision ID:** `dec_d41ea0627fe54af59a9fe7671ffd0cb6`  
**Revision:** `1`

## Summary

Markdown and JSON imports use existing files and folders named in a decision's text as its scope; imported decisions still without path or component are listed in a warning, and accept --all-ready counts accepted decisions without scope.

## Context

_No context recorded._

## Rationale

H57: imported ADRs carried no path, so they never conflicted and never showed in why.

## Alternatives considered

_No alternatives recorded._

## Consequences

_No consequences recorded._

## Scope

- Components: —
- Paths: src/decigraph/importer.py, src/decigraph/cli.py
- Tags: —

## People

- Proposed by: agent:claude-code

---
_Generated from the YAML frontmatter. Edit frontmatter fields to change the record._
