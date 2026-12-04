---
schema_version: '1.3'
id: dec_28a7b7f7b94e4ab685d5a88f1b1aafae
revision: 1
title: The hash chain hangs off an event's primary decision (decision_ids[0]) and is verifiable per branch
  tip
status: proposed
summary: prev_hash links events that share the same first decision id. Events naming several decisions
  (link, supersede) are chained under the first only. After a merge, two events may share one prev_hash
  (a fork); this is normal and verifiers must not flag it. The next write links to the newest event by
  file name.
context: ''
rationale: A single field needs one chain key. Per-decision chains avoid a shared head, so branches merge
  as plain file union with no conflicts. Secondary decisions lose chain cover for events where they are
  not first, which is acceptable because the primary chain still detects deletion or edits of that event.
alternatives:
- name: One global chain
  description: ''
  rejected_reason: Every concurrent branch would conflict on the head
- name: prev_hash per decision id (a map)
  description: ''
  rejected_reason: Larger schema change; revisit if verification shows gaps for secondary decisions
consequences: []
scope:
  repository: null
  components: []
  paths:
  - src/decigraph/service/journal.py
  - tests/test_journal_hash_chain.py
  tags:
  - journal
  - integrity
proposed_by: agent:builder-a2a3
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
created_at: '2026-12-04T18:25:04.393898Z'
updated_at: '2026-12-04T18:25:04.393898Z'
---

# The hash chain hangs off an event's primary decision (decision_ids[0]) and is verifiable per branch tip

**Status:** `proposed`  
**Decision ID:** `dec_28a7b7f7b94e4ab685d5a88f1b1aafae`  
**Revision:** `1`

## Summary

prev_hash links events that share the same first decision id. Events naming several decisions (link, supersede) are chained under the first only. After a merge, two events may share one prev_hash (a fork); this is normal and verifiers must not flag it. The next write links to the newest event by file name.

## Context

_No context recorded._

## Rationale

A single field needs one chain key. Per-decision chains avoid a shared head, so branches merge as plain file union with no conflicts. Secondary decisions lose chain cover for events where they are not first, which is acceptable because the primary chain still detects deletion or edits of that event.

## Alternatives considered

### One global chain

_No description._

**Why not selected:** Every concurrent branch would conflict on the head

### prev_hash per decision id (a map)

_No description._

**Why not selected:** Larger schema change; revisit if verification shows gaps for secondary decisions

## Consequences

_No consequences recorded._

## Scope

- Components: —
- Paths: src/decigraph/service/journal.py, tests/test_journal_hash_chain.py
- Tags: journal, integrity

## People

- Proposed by: agent:builder-a2a3

---
_Generated from the YAML frontmatter. Edit frontmatter fields to change the record._
