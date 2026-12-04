"""A local witness for journal events: what each event file hashed to when this clone wrote it (H44).

The hash chain protects every event that a later event points at, but the newest event of a decision has no
successor, so editing it in place (its note, its action) leaves the decision file and the chain consistent. Review
catches that in a pull request (the base has the original) and ``decigraph anchor`` catches it against a pinned
head. Whole-tree ``verify`` has neither, so this module adds a third, local witness: whenever the service writes an
event it records the event file's content hash under the user cache directory (outside every tracked folder);
``verify`` then reports ``journal_event_edited`` for any event file whose bytes no longer match.

Residual, documented: the witness only knows events written on this machine; a fresh clone (CI) has none, and
deleting the cache removes it. It is an extra net, never the only one.
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from decigraph import index_cache
from decigraph.integrity import file_hash

_FILE = "journal_witness.json"
_LIMIT = 200_000


def _path(repository_root: Path) -> Path:
    return index_cache.cache_dir(repository_root) / _FILE


def _read(repository_root: Path) -> dict[str, str]:
    try:
        raw = json.loads(_path(repository_root).read_text(encoding="utf-8"))
        return {str(k): str(v) for k, v in raw["events"].items()}
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        return {}


def record(repository_root: str | Path, event_files: list[Path]) -> None:
    """Remember the hashes of event files that were just written. Never raises."""
    if not index_cache.enabled() or not event_files:
        return
    root = Path(repository_root)
    try:
        events = _read(root)
        for path in event_files:
            events[path.name] = file_hash(path)
        if len(events) > _LIMIT:
            events = dict(sorted(events.items())[-_LIMIT:])
        target = _path(root)
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd, temp = tempfile.mkstemp(prefix=".witness.", suffix=".tmp", dir=target.parent)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump({"events": events}, handle, separators=(",", ":"))
        os.replace(temp, target)
    except (OSError, ValueError, TypeError):
        pass


def edited(repository_root: str | Path, journal_dir: Path) -> list[str]:
    """Names of event files whose bytes differ from what this clone recorded when it wrote them."""
    if not index_cache.enabled():
        return []
    known = _read(Path(repository_root))
    if not known:
        return []
    found = []
    for path in sorted(Path(journal_dir).glob("*.json")):
        expected = known.get(path.name)
        if expected is None:
            continue
        try:
            if file_hash(path) != expected:
                found.append(path.name)
        except OSError:
            continue
    return found


def forget(repository_root: str | Path) -> None:
    """Drop the witness (a deliberate rewrite of old events, such as a migration, starts a new one)."""
    try:
        _path(Path(repository_root)).unlink()
    except OSError:
        pass
