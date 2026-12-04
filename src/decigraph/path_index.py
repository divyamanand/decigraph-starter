"""Path index: which accepted decisions can govern a file, without reading every decision.

``decigraph hook`` runs before every agent edit, so it must not parse thousands of records. This module
keeps a small index (decision id -> scope paths of the accepted decisions) beside the parse cache and
uses it to pick the few candidate decisions for a path; only those files are then read and checked with
the real matcher (``decigraph.paths``), so the answer is the same as scanning everything.

Lookup is a trie in effect: a path is covered by a literal pattern exactly when the pattern equals one of
the path's folder prefixes, so each prefix is one dictionary lookup (depth lookups, not N). Patterns that
need real matching (globs, the whole repository) are kept in a short list and always tried.

Freshness: the index is tied to a fingerprint of the decisions folder (name, size, mtime, ctime and inode
of every file, read from the directory without opening any file). Any change to any decision file gives a
different fingerprint, and the index is then rebuilt from a full load. This is advisory information for
agents and queries; integrity decisions (verify, validate, review) never use it.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path

from decigraph import index_cache
from decigraph import paths as scope_paths

_WHOLE = scope_paths._WHOLE_REPOSITORY


def fingerprint(storage_dir: Path) -> str:
    """Hash of the metadata of every decision file; one directory scan, no file is opened."""
    rows = []
    try:
        with os.scandir(storage_dir) as entries:
            for entry in entries:
                name = entry.name
                if name.startswith("dec_") and name.endswith(".md"):
                    info = entry.stat()
                    rows.append(f"{name}|{info.st_size}|{info.st_mtime_ns}|{info.st_ctime_ns}|{info.st_ino}")
    except OSError:
        return ""
    rows.sort()
    return hashlib.sha256("\n".join(rows).encode()).hexdigest()


class PathIndex:
    """Accepted decisions by scope path."""

    def __init__(self, entries: dict[str, list[str]]) -> None:
        self.entries = entries                                   # decision id -> its scope paths
        self._literal: dict[str, list[str]] = {}
        self._pattern: list[str] = []                            # globs and whole-repository scopes
        for identifier, patterns in entries.items():
            for pattern in patterns:
                wanted = scope_paths.normalize(pattern)
                if wanted in _WHOLE or scope_paths.is_glob(wanted):
                    self._pattern.append(identifier)
                if wanted not in _WHOLE:
                    # A glob character may still be part of a real file name, so literal lookup applies to all.
                    self._literal.setdefault(wanted, []).append(identifier)

    def candidates(self, path: str) -> set[str]:
        """Ids of decisions that might cover ``path`` (a superset of the ones that do)."""
        candidate = scope_paths.normalize(path)
        found = set(self._pattern)
        parts = candidate.split("/")
        for depth in range(1, len(parts) + 1):
            found.update(self._literal.get("/".join(parts[:depth]), ()))
        return found

    # -------------------------------------------------------------- persistence

    @staticmethod
    def _file(repository_root: Path) -> Path:
        return index_cache.cache_dir(repository_root) / "paths.json"

    @classmethod
    def load_fresh(cls, repository_root: Path, storage_dir: Path) -> "PathIndex | None":
        if not index_cache.enabled():
            return None
        try:
            raw = json.loads(cls._file(repository_root).read_text(encoding="utf-8"))
            if (raw.get("fingerprint") != index_cache._fingerprint() or not raw.get("tree")
                    or raw["tree"] != fingerprint(storage_dir)):
                return None
            return cls({str(key): [str(item) for item in value] for key, value in raw["entries"].items()})
        except (OSError, ValueError, AttributeError, KeyError, TypeError):
            return None

    def save(self, repository_root: Path, tree: str) -> None:
        """Store the index for the decisions-folder state ``tree`` (taken *before* the decisions were read)."""
        if not index_cache.enabled() or not tree:
            return
        target = self._file(repository_root)
        try:
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            fd, temp = tempfile.mkstemp(prefix=".paths.", suffix=".tmp", dir=target.parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump({"fingerprint": index_cache._fingerprint(), "tree": tree, "entries": self.entries},
                              handle, separators=(",", ":"), ensure_ascii=False)
                os.replace(temp, target)
            except BaseException:
                try:
                    os.unlink(temp)
                except OSError:
                    pass
                raise
        except (OSError, ValueError, TypeError):
            pass
