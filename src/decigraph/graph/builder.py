"""Build a generated global graph index from decision and edge source records."""
from __future__ import annotations
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from decigraph.graph.models import Edge, GraphAdjacency, GraphIndex
from decigraph.graph.engine import record_projections
from decigraph.repositories.base import DecisionRepository
from decigraph.graph.repository import EdgeRepository

class GraphBuilder:
    def __init__(self, repository_root: str | Path, decision_repository: DecisionRepository, edge_repository: EdgeRepository, *, directory_name: str = ".decisions") -> None:
        self.repository_root = Path(repository_root).expanduser().resolve()
        self.directory_name = directory_name
        self.decision_repository = decision_repository
        self.edge_repository = edge_repository
        self.index_path = self.repository_root / directory_name / "graph" / "index" / "graph.json"

    def load_source_records(self):
        return self.decision_repository.list_all(), self.edge_repository.list_all()

    def build(self, *, write: bool = True, rows: dict[str, dict] | None = None,
              edges: list[Edge] | None = None) -> GraphIndex:
        """Regenerate the index. ``rows`` (title, status, revision by decision id) and ``edges``, when given, are
        used instead of reading every record."""
        if rows is not None and edges is not None:
            return self._assemble(rows, edges, write)
        decisions, edges = self.load_source_records()
        return self._assemble({
            d.id: {"title": d.title, "status": d.status.value if hasattr(d.status, "value") else str(d.status),
                   "revision": d.revision} for d in decisions}, edges, write)

    def _assemble(self, rows: dict[str, dict], edges: list[Edge], write: bool) -> GraphIndex:
        node_map = {identifier: {"path": f"{self.directory_name}/decisions/{identifier}.md", **facts}
                    for identifier, facts in sorted(rows.items())}
        edge_map = {e.edge_id: e.model_dump(mode="json") | {"directionality": e.directionality, "reverse_query": e.reverse_query} for e in edges}
        outgoing: dict[str, list[str]] = {identifier: [] for identifier in node_map}
        incoming: dict[str, list[str]] = {identifier: [] for identifier in node_map}
        by_relation: dict[str, list[str]] = {}
        for relation, graph in record_projections(node_map, edges).items():
            by_relation[relation.value] = [edge.edge_id for _, _, edge in graph.edges(data="record")]
            for identifier in graph:
                out_edges = graph.out_edges(identifier, data="record") if graph.is_directed() else graph.edges(identifier, data="record")
                in_edges = graph.in_edges(identifier, data="record") if graph.is_directed() else graph.edges(identifier, data="record")
                outgoing.setdefault(identifier, []).extend(edge.edge_id for _, _, edge in out_edges)
                incoming.setdefault(identifier, []).extend(edge.edge_id for _, _, edge in in_edges)
        sort_lists = lambda mapping: {key: sorted(value) for key, value in sorted(mapping.items())}
        index = GraphIndex(
            nodes=node_map,
            edges=edge_map,
            adjacency=GraphAdjacency(outgoing=sort_lists(outgoing), incoming=sort_lists(incoming), by_relation=sort_lists(by_relation)),
        )
        if write: self.write(index)
        return index

    def write(self, index: GraphIndex) -> None:
        self.index_path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(prefix=".graph.", suffix=".tmp", dir=self.index_path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(index.to_json())
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_name, self.index_path)
        except Exception:
            try: os.unlink(temp_name)
            except FileNotFoundError: pass
            raise
