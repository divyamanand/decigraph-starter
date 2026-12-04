"""On-disk parse cache for decision records, keyed by the content hash of the file text.

Why: parsing decision files (YAML + validation) is the O(N) cost behind most commands. A file whose
bytes are unchanged parses to the same record, so the parsed form is kept between runs.

Safety rules (this module never decides anything about integrity):

* The key is the SHA-256 of the exact text that was read from disk (or from Git). The file is always
  read and hashed on every load, so an edited file can never be served from the cache: its key differs.
* The cache stores only the *parsed* record, and it is validated again through the schema when it is
  read back. Files that fail to parse are never cached, so errors are always reported from the file.
* The cache lives outside every tracked folder (``$DECIGRAPH_CACHE_DIR``, else the user cache dir), is
  stamped with a fingerprint of the schema code, and is discarded when unreadable, corrupt or stale.
  Deleting it is always safe. ``DECIGRAPH_NO_CACHE=1`` disables it.
* Integrity decisions (verify, validate's hash checks, review's hash comparisons) use the content hash
  of the file text, computed from the file on every run, never a value taken from the cache.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Callable

CACHE_FORMAT = 1
_FINGERPRINT: tuple[str, str] | None = None
_OPEN: dict[tuple[str, str], "KindCache"] = {}


def enabled() -> bool:
    return os.environ.get("DECIGRAPH_NO_CACHE", "").strip().lower() not in ("1", "true", "yes", "on")


def _fingerprint() -> str:
    """Changes whenever the code that defines the cached payloads changes."""
    global _FINGERPRINT
    from decigraph import schema
    if _FINGERPRINT is None or _FINGERPRINT[0] != schema.SCHEMA_VERSION:
        from decigraph import __version__, schema
        digest = hashlib.sha256(f"{CACHE_FORMAT}|{__version__}|{schema.SCHEMA_VERSION}".encode())
        for module in (schema, ):
            try:
                digest.update(Path(module.__file__).read_bytes())
            except OSError:
                digest.update(b"?")
        _FINGERPRINT = (schema.SCHEMA_VERSION, digest.hexdigest()[:24])
    return _FINGERPRINT[1]


def cache_dir(repository_root: str | Path) -> Path:
    configured = os.environ.get("DECIGRAPH_CACHE_DIR")
    if configured:
        base = Path(configured).expanduser()
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "decigraph"
    key = hashlib.sha256(str(Path(repository_root).resolve()).encode()).hexdigest()[:20]
    return base / key


def text_key(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


class KindCache:
    """One cache file for one kind of record ("decision")."""

    def __init__(self, directory: Path, kind: str) -> None:
        self.path = directory / f"{kind}.json"
        self.fingerprint = _fingerprint()
        self.entries: dict[str, Any] = {}
        self.seen: set[str] = set()
        self.dirty = False
        self.hits = 0
        self.misses = 0
        self._read()

    def _read(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if raw.get("fingerprint") == self.fingerprint and isinstance(raw.get("entries"), dict):
                self.entries = raw["entries"]
        except (OSError, ValueError, AttributeError):
            self.entries = {}

    def fetch(self, text: str, parse: Callable[[str], Any], dump: Callable[[Any], Any],
              load: Callable[[Any], Any]) -> Any:
        """The parsed record for this exact text. ``parse`` errors propagate and are never cached."""
        key = text_key(text)
        payload = self.entries.get(key)
        if payload is not None:
            try:
                record = load(payload)
            except Exception:
                record = None
            if record is not None:
                self.seen.add(key)
                self.hits += 1
                return record
        record = parse(text)
        self.entries[key] = dump(record)
        self.seen.add(key)
        self.dirty = True
        self.misses += 1
        return record

    def flush(self, *, prune: bool = False) -> None:
        """Save new entries. With ``prune`` (after a scan of the whole tree) forget records no file has any more."""
        if prune:
            stale = [key for key in self.entries if key not in self.seen]
            if stale:
                for key in stale:
                    del self.entries[key]
                self.dirty = True
        if not self.dirty:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            fd, temp = tempfile.mkstemp(prefix=".cache.", suffix=".tmp", dir=self.path.parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump({"fingerprint": self.fingerprint, "entries": self.entries}, handle,
                              separators=(",", ":"), ensure_ascii=False)
                os.replace(temp, self.path)
            except BaseException:
                try:
                    os.unlink(temp)
                except OSError:
                    pass
                raise
            self.dirty = False
        except (OSError, ValueError, TypeError):
            pass  # a cache that cannot be written is only a missed speed-up


def open_cache(repository_root: str | Path, kind: str) -> KindCache | None:
    """The process-wide cache for this repository, or None when caching is off."""
    if not enabled():
        return None
    handle = _OPEN.get((str(repository_root), kind))
    if handle is None:
        handle = _OPEN[(str(repository_root), kind)] = KindCache(cache_dir(repository_root), kind)
    return handle


def reset() -> None:
    """Forget in-process handles (tests)."""
    _OPEN.clear()


def parse_decision(repository_root: str | Path, text: str):
    """``parse_markdown(text)``, served from the cache when this exact text was parsed before."""
    from decigraph.repositories.markdown import parse_markdown
    from decigraph.schema import Decision
    cache = open_cache(repository_root, "decision")
    if cache is None or cache.fingerprint != _fingerprint():   # no cache, or the schema code changed in-process
        return parse_markdown(text)
    return cache.fetch(text, parse_markdown, lambda d: d.model_dump(mode="json"), Decision.model_validate)


def flush(repository_root: str | Path, *, prune: bool = False) -> None:
    cache = open_cache(repository_root, "decision")
    if cache is not None:
        cache.flush(prune=prune)
