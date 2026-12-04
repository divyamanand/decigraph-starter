---
schema_version: '1.4'
id: dec_17f382d044c64d79a98ded6b3fc2eefc
revision: 1
title: 'Size corrections: typo fixes stay one-approver, larger or meaning-changing ones need a second
  approver'
status: proposed
summary: decigraph correct measures each changed field by normalised edit distance and word-level meaning
  signals (numbers, negations, prefix flips, replaced words). Pure typos keep one approver; larger or
  signalled changes send the decision back to proposed for a second person; rewrites over 50% of a field
  are refused with advice to supersede. Review shows old and new text and warns correction_meaning_may_change
  inside the tamper gate.
context: ''
rationale: 'H24: one approver could flip an accepted decision''s meaning with a one-word change that review
  showed no diff for. A word-list detector cannot prove meaning, so the old and new text are always shown
  and a second person is required.'
alternatives: []
consequences: []
scope:
  repository: null
  components: []
  paths:
  - src/decigraph/correction.py
  - src/decigraph/review.py
  - src/decigraph/service/service.py
  tags:
  - wave9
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
created_at: '2026-12-04T21:47:11.152818Z'
updated_at: '2026-12-04T21:47:11.152818Z'
---

# Size corrections: typo fixes stay one-approver, larger or meaning-changing ones need a second approver

**Status:** `proposed`  
**Decision ID:** `dec_17f382d044c64d79a98ded6b3fc2eefc`  
**Revision:** `1`

## Summary

decigraph correct measures each changed field by normalised edit distance and word-level meaning signals (numbers, negations, prefix flips, replaced words). Pure typos keep one approver; larger or signalled changes send the decision back to proposed for a second person; rewrites over 50% of a field are refused with advice to supersede. Review shows old and new text and warns correction_meaning_may_change inside the tamper gate.

## Context

_No context recorded._

## Rationale

H24: one approver could flip an accepted decision's meaning with a one-word change that review showed no diff for. A word-list detector cannot prove meaning, so the old and new text are always shown and a second person is required.

## Alternatives considered

_No alternatives recorded._

## Consequences

_No consequences recorded._

## Scope

- Components: —
- Paths: src/decigraph/correction.py, src/decigraph/review.py, src/decigraph/service/service.py
- Tags: wave9

## People

- Proposed by: agent:claude-code

---
_Generated from the YAML frontmatter. Edit frontmatter fields to change the record._
