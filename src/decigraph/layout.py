"""Which files under ``.decisions/`` are records: the one definition the loader, verify, validate and review share.

Inside ``decisions/``, ``journal/`` and ``graph/`` only these are records:

- ``decisions/dec_<32 hex>.md`` (top level only)
- ``journal/<anything>.json`` (top level only)
- ``graph/edges/edge_*.json``

Everything else in those three folders is *stray* (``stray_decision_file``): a subfolder, a ``.bak`` copy, a wrongly
named file, a symlink. Stray files are invisible to ``list``/``why``/the hook, so a decision parked there would
silently stop governing anything. Generated files (``graph/index/``, ``*.tmp``) and files outside those folders
(``config.yaml``, ``.gitignore``) are not records and not stray.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

from decigraph.schema import DECISION_ID_PATTERN

GUARDED = ("decisions", "journal", "graph")


def classify(relative: str, *, symlink: bool = False) -> str | None:
    """'decision', 'edge', 'event', 'stray' or None (not ours) for a path relative to the decisions folder."""
    parts = relative.split("/")
    if parts[0] not in GUARDED:
        return None
    name = parts[-1]
    if name.endswith(".tmp") and name.startswith("."):
        return None                                  # an atomic write in flight (git-ignored)
    if parts[0] == "graph" and len(parts) > 1 and parts[1] == "index":
        return None                                  # generated
    if symlink:
        return "stray"
    if parts[0] == "decisions":
        if len(parts) == 2 and name.endswith(".md") and DECISION_ID_PATTERN.fullmatch(name[:-3]):
            return "decision"
        return "stray"
    if parts[0] == "journal":
        return "event" if len(parts) == 2 and name.endswith(".json") else "stray"
    if len(parts) == 3 and parts[1] == "edges" and name.startswith("edge_") and name.endswith(".json"):
        return "edge"
    return "stray"


def blob_id(data: bytes) -> str:
    """Git's object id for these bytes, so a stray file compares the same in the working tree and in a commit."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def blob_id_of(path: Path) -> str:
    try:
        if path.is_symlink():
            return blob_id(os.readlink(path).encode("utf-8", "surrogateescape"))
        return blob_id(path.read_bytes())
    except OSError:
        return "unreadable"
