"""Content verification for claimed journal merges, separate from graph topology.

A merge note names versions, not trusted records. Recover exact versions by
content hash and replay the merge driver's allowed transformation. The caller
supplies the trusted policy's quorum, not a threshold from the claimed output.
"""
from __future__ import annotations

from itertools import permutations

from decigraph import merge_driver
from decigraph.approval_evidence import SnapshotLookup
from decigraph.repositories.markdown import parse_markdown, render_markdown


class MergeEvidence:
    def __init__(self, lookup: SnapshotLookup, required: int, *, historical_policy=None, new_events=None):
        self.lookup = lookup
        self.required = required
        self.historical_policy = historical_policy
        self._policy_at = None
        self.new_events = new_events
        self._cache = {}

    def __call__(self, decision_id: str, parent_hashes: tuple[str, ...], base_hash: str,
                 output_hash: str, event, change, *, current=False) -> bool:
        required = self.required
        if (not current and self.historical_policy is not None
                and (self.new_events is None or event.event_id not in self.new_events)):
            if self._policy_at is None:
                self._policy_at = self.historical_policy()
            historical = self._policy_at(event.timestamp)
            if historical is not None:
                required = historical.required_approvals
        key = decision_id, tuple(sorted(parent_hashes)), base_hash, output_hash, required, change.after_status, change.after_revision
        if key not in self._cache:
            try:
                self._cache[key] = self._check(*key)
            except (ValueError, TypeError, KeyError):
                self._cache[key] = False
        return self._cache[key]

    def _check(self, decision_id, parents, base_hash, output_hash, required, status, revision):
        base, output = (self.lookup(decision_id, digest) for digest in (base_hash, output_hash))
        versions = [self.lookup(decision_id, digest) for digest in parents]
        if base is None or output is None or any(version is None for version in versions):
            return False
        if (output.status != status or output.revision != revision
                or any(version.id != decision_id for version in [base, output, *versions])):
            return False
        ancestor = render_markdown(base)
        texts = [render_markdown(version) for version in versions]
        # Driver notes flatten unrepaired multi-way unions, losing the order of
        # the merges. Try canonical order first. For small n-way merges, accept
        # a result only if some sequence of legal binary unions produces it.
        # Bound the work for untrusted histories; larger ambiguous unions need
        # repair in smaller, independently evidenced stages.
        orders = [tuple(texts)] if len(texts) > 5 else permutations(texts)
        for order in orders:
            merged = order[0]
            for other in order[1:]:
                merged = merge_driver.merge_decisions(merged, other, ancestor, required)
                if merged is None:
                    break
            if merged is not None and parse_markdown(merged) == output:
                return True
        return False
