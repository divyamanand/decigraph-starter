"""DeciGraph core: versioned decisions and a Git-friendly relationship graph."""
from importlib import metadata as _metadata
from pathlib import Path as _Path


def _read_version() -> str:
    """The version lives only in pyproject.toml; installed copies read it from package metadata."""
    try:
        return _metadata.version("decigraph-core")
    except _metadata.PackageNotFoundError:
        pass
    # Source checkout that is not installed: read pyproject.toml next to src/.
    try:
        import tomllib

        pyproject = _Path(__file__).resolve().parents[2] / "pyproject.toml"
        return tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["version"]
    except (OSError, KeyError, ValueError):
        return "0+unknown"


__version__ = _read_version()

from decigraph.schema import (
    Alternative, Approval, ApprovalMode, Decision, DecisionQuery, DecisionStatus, ImplementationStatus, Scope, Signoff,
)
from decigraph.graph import Edge, GraphBuilder, GraphValidator, JSONEdgeRepository, MergeAnalyzer, RelationType
from decigraph.repositories.filesystem import MarkdownDecisionRepository
from decigraph.service import Actor, DecisionService

__all__ = [
    "Actor", "DecisionService", "Alternative", "Signoff",
    "Approval", "ApprovalMode", "Decision", "DecisionQuery", "DecisionStatus", "Edge", "GraphBuilder",
    "GraphValidator", "ImplementationStatus", "JSONEdgeRepository",
    "MarkdownDecisionRepository", "MergeAnalyzer", "RelationType", "Scope",
]
