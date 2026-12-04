---
schema_version: '1.4'
id: dec_3d9aa734c2064c86bb16f8d6da0acc2d
revision: 1
title: Co-authored-by trailers vouch only for alias-mapped people; signer must be the author's key
status: proposed
summary: A trailer is free text; it counts only for a person named in base author_aliases. With require_signed_commits
  and signing_keys the signer must be a key of the commit author (signer_mismatch)
context: ''
rationale: 'H2/H3: trailer laundering and trusted-signer-for-someone-else'
alternatives: []
consequences: []
scope:
  repository: null
  components: []
  paths:
  - src/decigraph/authorship.py
  - src/decigraph/service/policy.py
  tags:
  - identity
proposed_by: agent:wave8-y1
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
created_at: '2026-12-04T20:51:48.434806Z'
updated_at: '2026-12-04T20:51:48.434806Z'
---

# Co-authored-by trailers vouch only for alias-mapped people; signer must be the author's key

**Status:** `proposed`  
**Decision ID:** `dec_3d9aa734c2064c86bb16f8d6da0acc2d`  
**Revision:** `1`

## Summary

A trailer is free text; it counts only for a person named in base author_aliases. With require_signed_commits and signing_keys the signer must be a key of the commit author (signer_mismatch)

## Context

_No context recorded._

## Rationale

H2/H3: trailer laundering and trusted-signer-for-someone-else

## Alternatives considered

_No alternatives recorded._

## Consequences

_No consequences recorded._

## Scope

- Components: —
- Paths: src/decigraph/authorship.py, src/decigraph/service/policy.py
- Tags: identity

## People

- Proposed by: agent:wave8-y1

---
_Generated from the YAML frontmatter. Edit frontmatter fields to change the record._
