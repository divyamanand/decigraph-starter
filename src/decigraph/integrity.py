"""Canonical content hashing."""

from __future__ import annotations

import hashlib
from pathlib import Path


def content_hash(data: bytes | str) -> str:
    """Return 'sha256:<hex>' of canonical bytes (BOM stripped, newlines LF)."""
    text = data if isinstance(data, str) else data.decode("utf-8")
    if text.startswith("﻿"):
        text = text[1:]
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def file_hash(path: str | Path) -> str:
    """Return the canonical content hash of the file at ``path``."""
    return content_hash(Path(path).read_bytes())
