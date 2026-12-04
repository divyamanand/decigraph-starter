"""The graph as a write action sees it: every decision id and edge, but only the decisions it asks for are read.

A write names one or two decisions. Rules about the rest of the graph (an id exists, an edge ends somewhere real)
need only the *ids* (file names) and the edges, so decision files are opened on demand and the rest are never
parsed. ``loaded`` holds what was read, which is also what the action may change.
"""
from __future__ import annotations

from types import SimpleNamespace
from typing import Callable

from decigraph.graph.models import Edge
from decigraph.schema import Decision
from decigraph.service.errors import NotFound


class LazyGraph:
    def __init__(self, ids: set[str], edges: list[Edge], read: Callable[[str], Decision | None],
                 resolve: Callable[[list, str], object], loaded: dict[str, Decision] | None = None) -> None:
        self.ids = ids
        self.edges = edges
        self.loaded: dict[str, Decision] = dict(loaded or {})
        self._read = read
        self._resolve = resolve
        self._shims: list | None = None

    def exists(self, decision_id: str) -> bool:
        return decision_id in self.ids

    def find(self, decision_id: str) -> Decision | None:
        """The decision with exactly this id, read once; None when there is none."""
        if decision_id not in self.ids:
            return None
        if decision_id not in self.loaded:
            record = self._read(decision_id)
            if record is None:
                return None
            self.loaded[decision_id] = record
        return self.loaded[decision_id]

    def get(self, reference: str) -> Decision:
        """Full id or unique prefix, with the same errors as the list-based lookup."""
        if self._shims is None:
            self._shims = [SimpleNamespace(id=item, short_id=item[:12]) for item in sorted(self.ids)]
        try:
            found = self._resolve(self._shims, reference)
        except NotFound:
            # A readable id (ADR-7) that no generated id explains may still be an `id:` tag: that needs the records.
            from decigraph import importer
            if importer.readable_key(reference) is None:
                raise
            found = self._resolve(self.all(), reference)
        record = self.find(found.id)
        if record is None:
            raise NotFound(f"Decision {reference!r} does not exist")
        return record

    def expand(self, reference: str) -> str:
        """Full id when the reference names a known decision; otherwise the text as given."""
        try:
            return self.get(reference).id
        except NotFound:
            return reference

    def all(self) -> list[Decision]:
        """Every decision (a full read); only for callers that really need them all."""
        return [self.find(item) for item in sorted(self.ids) if self.find(item) is not None]
