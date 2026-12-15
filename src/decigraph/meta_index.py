"""Decision metadata index: id, status, title, revision and scope of every decision, refreshed incrementally.

Why: a write (propose, accept, comment, ...) touches one or two decisions, but the rules it must respect (does
this id exist, which decisions overlap this scope, are all files still readable) concern all of them. Parsing every
file for each write made write latency grow with the size of the repository.

The index lives beside the parse cache (outside every tracked folder). Each decision file is remembered by a
signature (size, mtime, ctime, inode); a refresh lists the folder (one ``stat`` per file, nothing is opened) and
parses only the files whose signature is new or changed. Files that do not parse are remembered as ``bad`` so the
caller can fall back to the strict full load, which reports them.

This is advisory information for writes and queries. Integrity verdicts (verify, validate, review) never use it.
``DECIGRAPH_NO_CACHE=1`` disables it (``open_index`` returns None).
"""
from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

from decigraph import index_cache

_FORMAT = 2


@dataclass
class Row:
    sig: str
    id: str
    status: str = ""
    title: str = ""
    revision: int = 0
    paths: list[str] | None = None
    components: list[str] | None = None
    summary: str = ""
    bad: bool = False

    def as_decision_like(self) -> SimpleNamespace:
        """Enough of a Decision for the overlap and duplicate checks (which read id, status, title, summary and scope)."""
        return SimpleNamespace(id=self.id, status=self.status, title=self.title, summary=self.summary,
                               scope=SimpleNamespace(paths=self.paths or [], components=self.components or []))


def open_index(repository_root: Path, storage_dir: Path) -> "MetaIndex | None":
    if not index_cache.enabled():
        return None
    return MetaIndex(Path(repository_root), Path(storage_dir))


class MetaIndex:
    def __init__(self, repository_root: Path, storage_dir: Path) -> None:
        self.storage_dir = storage_dir
        self.file = index_cache.cache_dir(repository_root) / "meta.json"
        self.rows: dict[str, Row] = {}               # file stem -> row
        self._loaded = False

    # ------------------------------------------------------------------ persistence

    def _load(self) -> None:
        self._loaded = True
        try:
            raw = json.loads(self.file.read_text(encoding="utf-8"))
            if (raw.get("format") != _FORMAT or raw.get("fingerprint") != index_cache._fingerprint()
                    or raw.get("dir") != str(self.storage_dir)):
                return
            for stem, row in raw["rows"].items():
                if row[0] == "!":
                    self.rows[stem] = Row(row[1], stem, bad=True)
                else:
                    self.rows[stem] = Row(row[0], stem, row[1], row[2], row[3], row[4], row[5], row[6])
        except (OSError, ValueError, AttributeError, KeyError, TypeError, IndexError):
            self.rows = {}

    def _save(self) -> None:
        rows = {stem: (["!", row.sig] if row.bad else
                       [row.sig, row.status, row.title, row.revision, row.paths, row.components, row.summary])
                for stem, row in self.rows.items()}
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            fd, temp = tempfile.mkstemp(prefix=".meta.", suffix=".tmp", dir=self.file.parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    payload = {"format": _FORMAT, "fingerprint": index_cache._fingerprint(),
                               "dir": str(self.storage_dir), "rows": rows}
                    handle.write(json.dumps(payload, separators=(",", ":"), ensure_ascii=False))
                os.replace(temp, self.file)
            except BaseException:
                try:
                    os.unlink(temp)
                except OSError:
                    pass
                raise
        except (OSError, ValueError, TypeError):
            pass

    # --------------------------------------------------------------------- refresh

    def refresh(self) -> dict[str, Row]:
        """Rows for every decision file now on disk; only new or changed files are read."""
        from decigraph.repositories.markdown import parse_markdown
        if not self._loaded:
            self._load()
        current: dict[str, str] = {}
        with os.scandir(self.storage_dir) as entries:
            for entry in entries:
                name = entry.name
                if name.startswith("dec_") and name.endswith(".md"):
                    info = entry.stat()
                    current[name[:-3]] = f"{info.st_size}:{info.st_mtime_ns}:{info.st_ctime_ns}:{info.st_ino}"
        changed = False
        for stem in [stem for stem in self.rows if stem not in current]:
            del self.rows[stem]
            changed = True
        for stem, sig in current.items():
            known = self.rows.get(stem)
            if known is not None and known.sig == sig:
                continue
            changed = True
            try:
                decision = parse_markdown((self.storage_dir / f"{stem}.md").read_text(encoding="utf-8"))
                if decision.id != stem:
                    raise ValueError("file name does not match the decision ID")
            except Exception:
                self.rows[stem] = Row(sig, stem, bad=True)
                continue
            self.rows[stem] = Row(sig, stem, str(getattr(decision.status, "value", decision.status)), decision.title, decision.revision,
                                  list(decision.scope.paths), list(decision.scope.components), decision.summary or "")
        if changed:
            self._save()
        return self.rows

    def bad(self) -> list[str]:
        return sorted(stem for stem, row in self.rows.items() if row.bad)
