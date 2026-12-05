---
schema_version: '1.4'
id: dec_fdd714bbcf264d83b680dfbd701697ac
revision: 1
title: A path-less proposal is compared by synonym-folded words of its title and summary
status: proposed
summary: A decision with no path or component finds accepted decisions that share two topic words of title
  and summary (cap and limit, transfer and payment are one word); a title naming a safeguard finds the
  other decisions about that safeguard.
context: ''
rationale: Reviewers found 0 of 3 tag-only probes; a title-only match misses 'No cap on transfer value'
  against a per-transaction limit.
alternatives:
- name: Match on title words only
  description: ''
  rejected_reason: That is what missed the reviewers' probes
consequences: []
scope:
  repository: null
  components: []
  paths:
  - src/decigraph/candidates.py
  - src/decigraph/overlap.py
  tags:
  - recall
proposed_by: agent:builder-af1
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
created_at: '2026-12-05T04:01:10.363865Z'
updated_at: '2026-12-05T04:01:10.363865Z'
---

# A path-less proposal is compared by synonym-folded words of its title and summary

**Status:** `proposed`  
**Decision ID:** `dec_fdd714bbcf264d83b680dfbd701697ac`  
**Revision:** `1`

## Summary

A decision with no path or component finds accepted decisions that share two topic words of title and summary (cap and limit, transfer and payment are one word); a title naming a safeguard finds the other decisions about that safeguard.

## Context

_No context recorded._

## Rationale

Reviewers found 0 of 3 tag-only probes; a title-only match misses 'No cap on transfer value' against a per-transaction limit.

## Alternatives considered

### Match on title words only

_No description._

**Why not selected:** That is what missed the reviewers' probes

## Consequences

_No consequences recorded._

## Scope

- Components: —
- Paths: src/decigraph/candidates.py, src/decigraph/overlap.py
- Tags: recall

## People

- Proposed by: agent:builder-af1

---
_Generated from the YAML frontmatter. Edit frontmatter fields to change the record._
