"""Per-record journal head index: the newest event of each decision without reading every event file.

Why: writing an event needs ``prev_hash`` (the hash of the decision's newest event file), and reading a decision
should warn when its file no longer matches what the journal last recorded. Scanning thousands of event files for
either is the cost that made every write grow linearly with the size of the repository.

The index lives beside the parse cache (outside every tracked folder), keyed by the journal directory itself:
it remembers each event file's name, size and modification time, so one directory listing shows which files are
new (they are read and added), and any removed or modified file makes it rebuild from scratch.

Safety rules (advisory speed-up only, never a verdict):

* Write predecessors are reconstructed from all authoritative event bytes; persisted heads cannot authorize a write.
* Anything that does not add up (missing file, wrong decision, unreadable index) falls back to the full scan.
* ``DECIGRAPH_NO_CACHE=1`` disables the index; the scan is then used every time.
* Integrity verdicts (verify, validate, review) never use this module; they read the files.
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from decigraph import index_cache
from decigraph.integrity import content_hash

_FORMAT = 2  # Older indexes could mark unreadable events as indexed.


def for_directory(journal_dir: Path) -> "JournalIndex | None":
    """The index for this journal folder, or None when caching is off."""
    if not index_cache.enabled():
        return None
    return JournalIndex(journal_dir, journal_dir.parent.parent)


class JournalIndex:
    def __init__(self, journal_dir: Path, repository_root: Path) -> None:
        self.journal_dir = Path(journal_dir)
        self.file = index_cache.cache_dir(repository_root) / "journal_heads.json"
        self.files: dict[str, str] = {}              # event file name -> "size:mtime_ns"
        self.heads: dict[str, str] = {}              # primary decision id -> newest event file name
        self.recorded: dict[str, list[str]] = {}     # decision id -> [event file name, after_hash] of its newest writer
        self.dirty = False
        self.loaded = False
        self._causal_graph = None

    # ------------------------------------------------------------------ persistence

    def _load(self) -> None:
        self.loaded = True
        try:
            raw = json.loads(self.file.read_text(encoding="utf-8"))
            if (raw.get("format") != _FORMAT or raw.get("fingerprint") != index_cache._fingerprint()
                    or raw.get("dir") != str(self.journal_dir)):
                return
            self.files = {str(k): str(v) for k, v in raw["files"].items()}
            self.heads = {str(k): str(v) for k, v in raw["heads"].items()}
            self.recorded = {str(k): [str(v[0]), str(v[1])] for k, v in raw["recorded"].items()}
        except (OSError, ValueError, AttributeError, KeyError, TypeError, IndexError):
            self.files, self.heads, self.recorded = {}, {}, {}

    def _save(self) -> None:
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            fd, temp = tempfile.mkstemp(prefix=".journal.", suffix=".tmp", dir=self.file.parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    payload = {"format": _FORMAT, "fingerprint": index_cache._fingerprint(), "dir": str(self.journal_dir),
                               "files": self.files, "heads": self.heads, "recorded": self.recorded}
                    handle.write(json.dumps(payload, separators=(",", ":")))
                os.replace(temp, self.file)
            except BaseException:
                try:
                    os.unlink(temp)
                except OSError:
                    pass
                raise
            self.dirty = False
        except (OSError, ValueError, TypeError):
            pass

    # --------------------------------------------------------------------- refresh

    def _listing(self) -> dict[str, str]:
        found: dict[str, str] = {}
        with os.scandir(self.journal_dir) as entries:
            for entry in entries:
                if entry.name.endswith(".json"):
                    info = entry.stat()
                    found[entry.name] = f"{info.st_size}:{info.st_mtime_ns}"
        return found

    def _absorb(self, name: str) -> None:
        try:
            event = json.loads((self.journal_dir / name).read_text(encoding="utf-8"))
            ids = event.get("decision_ids") or []
            changes = event.get("changes") or []
        except OSError:
            # Never publish a complete directory listing with a missing head.
            # The repository retries by scanning the journal directly.
            raise
        except Exception:
            return                                          # unparseable: skipped, the verifier reports it
        if isinstance(ids, list) and ids and isinstance(ids[0], str) and name > self.heads.get(ids[0], ""):
            self.heads[ids[0]] = name
        if not isinstance(changes, list):
            return
        for change in changes:
            try:
                if change.get("kind") == "decision" and change.get("after_hash"):
                    current = self.recorded.get(change["record_id"])
                    if current is None or name > current[0]:
                        self.recorded[change["record_id"]] = [name, change["after_hash"]]
            except (AttributeError, KeyError, TypeError):
                continue

    def refresh(self) -> None:
        """Bring the index up to date with the journal folder: read only the files that are new."""
        if not self.loaded:
            self._load()
        current = self._listing()
        if any(name not in current or current[name] != sig for name, sig in self.files.items()):
            # A file was removed or rewritten: nothing remembered can be trusted.
            self.files, self.heads, self.recorded = {}, {}, {}
            self.dirty = True
        added = sorted(set(current) - set(self.files))
        for name in added:
            self._absorb(name)
        if added:
            self.dirty = True
        self.files = current
        if self.dirty:
            self._save()

    def rebuild(self) -> None:
        self.files, self.heads, self.recorded, self.loaded = {}, {}, {}, True
        self.dirty = True
        self.refresh()

    # ---------------------------------------------------------------------- queries

    def refresh_causal(self, *, include_recorded: bool = False) -> None:
        """Reconstruct write authority from event bytes, not persisted metadata.

        Keep the existing advisory index available for its other callers during
        migration. Its cached heads are overwritten from this fresh snapshot;
        they are never used to authorize a predecessor.
        """
        from decigraph.service.journal import authoritative_record_entries, read_causal_snapshot
        self._causal_graph = None
        # Loading advisory metadata is enough; refreshing by filename would
        # reread new events immediately before the authoritative full scan.
        if not self.loaded:
            self._load()
        graph, paths = read_causal_snapshot(self.journal_dir)
        heads = {}
        for stream in graph.streams():
            candidates = graph.heads(stream)
            if len(candidates) == 1:
                heads[stream] = paths[next(iter(candidates))].name
        recorded = (authoritative_record_entries(self.journal_dir, (graph, paths))
                    if include_recorded else self.recorded)
        # Preserve the advisory inventory contract without re-parsing events.
        # Stat metadata is descriptive only, never an input to the causal graph.
        files = self._listing()
        if set(files) != {path.name for path in paths.values()}:
            # A concurrent out-of-band edit invalidated the inventory. Do not
            # publish an inconsistent cache, or return a head for that snapshot.
            from decigraph.service.errors import RepositoryUnreadable
            raise RepositoryUnreadable([self.journal_dir])
        if heads != self.heads or recorded != self.recorded or files != self.files:
            self.heads = heads
            self.recorded = recorded
            self.files = files
            self.dirty = True
        if self.dirty:
            self._save()
        self._causal_graph = graph

    def previous_hash(self, decision_id: str, *, refresh: bool = True) -> tuple[bool, str | None]:
        """Resolve a head from a fresh, authoritative snapshot.

        refresh=False is reserved for a batch under the action lock after
        refresh_causal; no persisted cache field can authorize a write.
        """
        from decigraph.service.journal import unique_causal_head
        if refresh or self._causal_graph is None:
            self.refresh_causal()
        return True, unique_causal_head(self._causal_graph, decision_id)

    def mismatched(self, hashes: dict[str, str]) -> list[str]:
        """Compare with the unique causal writer, never a filename-selected cache entry."""
        from decigraph.service.journal import advisory_record_entries
        recorded = advisory_record_entries(self.journal_dir)
        return [identifier for identifier, current in hashes.items()
                if identifier in recorded and recorded[identifier][1] != current]

    def recorded_hash(self, decision_id: str) -> str | None:
        """Return the unique causal writer's hash; ambiguous branches are not evidence."""
        self.refresh_causal(include_recorded=True)
        entry = self.recorded.get(decision_id)
        return entry[1] if entry else None
