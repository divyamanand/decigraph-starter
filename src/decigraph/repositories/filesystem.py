"""Local Markdown decision repository. Records live in .decisions/decisions/."""
from __future__ import annotations
import os
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from decigraph import index_cache
from decigraph.integrity import content_hash
from decigraph.repositories.base import DecisionRepository
from decigraph.repositories.errors import CorruptDecisionFile, SchemaTooNew, DecisionAlreadyExists, DecisionNotFound, RevisionConflict
from decigraph.repositories.markdown import parse_markdown, render_markdown
from decigraph.schema import DECISION_ID_PATTERN, Decision, DecisionQuery

class MarkdownDecisionRepository(DecisionRepository):
    def __init__(self, repository_root: str | Path, directory_name: str = ".decisions") -> None:
        self.repository_root = Path(repository_root).expanduser().resolve()
        self.base_dir = self.repository_root / directory_name
        self.storage_dir = self.base_dir / "decisions"
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        # Content hash of each decision file as last read by this object (decision id -> hash), so a caller can
        # compare the text it was shown with what the journal recorded, without reading anything twice.
        self.read_hashes: dict[str, str] = {}

    def _path_for(self, decision_id: str) -> Path:
        if not DECISION_ID_PATTERN.fullmatch(decision_id):
            raise ValueError("invalid DeciGraph decision ID")
        return self.storage_dir / f"{decision_id}.md"

    def path_for(self, decision_id: str) -> Path:
        return self._path_for(decision_id)

    def read_uncached(self, decision_id: str) -> Decision | None:
        """One decision parsed straight from its file, without opening the parse cache (what a write needs)."""
        path = self._path_for(decision_id)
        with self._lock:
            return self._read_path(path, cached=False) if path.exists() else None

    def _read_path(self, path: Path, *, cached: bool = True) -> Decision:
        try:
            text = path.read_text(encoding="utf-8")
            decision = index_cache.parse_decision(self.repository_root, text) if cached else parse_markdown(text)
            self.read_hashes[decision.id] = content_hash(text)
        except SchemaTooNew as exc:
            raise SchemaTooNew(f"{path}: {exc}") from exc
        except Exception as exc:
            raise CorruptDecisionFile(f"Could not parse {path}: {exc}") from exc
        if path.stem != decision.id:
            raise CorruptDecisionFile(f"Filename ID {path.stem!r} does not match frontmatter ID {decision.id!r}")
        return decision

    def _write_atomic(self, decision: Decision) -> None:
        destination = self._path_for(decision.id)
        fd, temp_name = tempfile.mkstemp(prefix=f".{decision.id}.", suffix=".tmp", dir=self.storage_dir)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(render_markdown(decision))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_name, destination)
        except Exception:
            try: os.unlink(temp_name)
            except FileNotFoundError: pass
            raise

    def create(self, decision: Decision) -> Decision:
        with self._lock:
            path = self._path_for(decision.id)
            if path.exists(): raise DecisionAlreadyExists(f"Decision {decision.id} already exists")
            initial = decision.model_copy(update={"revision": 1})
            self._write_atomic(initial)
            return initial

    def get(self, decision_id: str) -> Decision | None:
        path = self._path_for(decision_id)
        with self._lock:
            return self._read_path(path) if path.exists() else None

    def update(self, decision: Decision, *, expected_revision: int) -> Decision:
        with self._lock:
            path = self._path_for(decision.id)
            if not path.exists(): raise DecisionNotFound(f"Decision {decision.id} does not exist")
            current = self._read_path(path)
            if current.revision != expected_revision or decision.revision != expected_revision:
                raise RevisionConflict(f"Decision {decision.id} revision mismatch; current={current.revision}, expected={expected_revision}")
            if not self._is_transition_allowed(current.status, decision.status):
                raise ValueError(f"invalid status transition: {current.status} -> {decision.status}")
            updated = decision.model_copy(update={"revision": current.revision + 1, "created_at": current.created_at, "updated_at": datetime.now(timezone.utc)})
            updated = Decision.model_validate(updated.model_dump(mode="python"))
            self._write_atomic(updated)
            return updated

    def list_all(self) -> list[Decision]:
        with self._lock:
            records = [self._read_path(p) for p in sorted(self.storage_dir.glob("dec_*.md"))]
        return sorted(records, key=lambda d: d.id)

    def list(self, query: DecisionQuery | None = None) -> list[Decision]:
        query = query or DecisionQuery()
        decisions = self.list_all()
        if query.statuses: decisions = [d for d in decisions if d.status in query.statuses]
        if query.tags:
            requested = set(query.tags)
            decisions = [d for d in decisions if requested.issubset(set(d.scope.tags))]
        if query.component: decisions = [d for d in decisions if query.component in d.scope.components]
        if query.path:
            q = query.path.rstrip("/")
            decisions = [d for d in decisions if any(p == q or p.startswith(q + "/") or q.startswith(p.rstrip("/") + "/") for p in d.scope.paths)]
        decisions.sort(key=lambda d: d.updated_at, reverse=True)
        return decisions[:query.limit]

    @staticmethod
    def _is_transition_allowed(old_status: str, new_status: str) -> bool:
        if old_status == new_status: return True
        allowed = {
            "proposed": {"accepted", "rejected", "deprecated"},
            "accepted": {"superseded", "deprecated"},
            "rejected": {"deprecated"},
            "deprecated": set(),
            "superseded": set(),
        }
        return new_status in allowed.get(str(old_status), set())
