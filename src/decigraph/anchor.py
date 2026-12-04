"""A journal head you can pin outside the repository (a ticket, a signed tag message, a wiki page).

``decigraph anchor`` prints ``decigraph-anchor:v1:<n>:<digest>``: ``n`` is the number of journal events and
``digest`` a rolling SHA-256 over the content hashes of the first ``n`` events in journal order (oldest first).
``decigraph anchor --verify <anchor>`` recomputes the digest of the first ``n`` events: it matches when none of
them was edited, removed or reordered, and later events may have been added since. It cannot tell you whether
the anchor itself was pinned honestly, so keep the copy somewhere an attacker with write access to the
repository cannot edit. Limits: an event merged in from an older branch whose timestamp sorts before the
pinned ones changes the prefix, so verify against the commit you pinned (``--ref``) when branches are merged.
"""
from __future__ import annotations

import hashlib

PREFIX = "decigraph-anchor:v1:"


def digest(file_hashes: list[str]) -> str:
    running = b""
    for item in file_hashes:
        running = hashlib.sha256(running + item.encode("utf-8")).digest()
    return running.hex()


def format_anchor(count: int, value: str) -> str:
    return f"{PREFIX}{count}:{value}"


def parse(text: str) -> tuple[int, str]:
    text = text.strip()
    if not text.startswith(PREFIX):
        raise ValueError(f"{text!r} is not a decigraph anchor (expected {PREFIX}<events>:<digest>)")
    count, _, value = text[len(PREFIX):].partition(":")
    if not count.isdigit() or len(value) != 64 or any(char not in "0123456789abcdef" for char in value):
        raise ValueError(f"{text!r} is not a decigraph anchor (expected {PREFIX}<events>:<digest>)")
    return int(count), value


def compute(file_hashes_in_order: list[str]) -> str:
    return format_anchor(len(file_hashes_in_order), digest(file_hashes_in_order))


def check(file_hashes_in_order: list[str], pinned: str) -> tuple[bool, str]:
    """(matches, explanation)."""
    count, value = parse(pinned)
    if len(file_hashes_in_order) < count:
        return False, (f"the pinned anchor covers {count} events but the journal has only "
                       f"{len(file_hashes_in_order)}: events were removed")
    if digest(file_hashes_in_order[:count]) != value:
        return False, f"the first {count} journal events do not match the pinned anchor: history was edited or reordered"
    extra = len(file_hashes_in_order) - count
    return True, f"the first {count} journal events match the pinned anchor" + (f" ({extra} newer event{'s' * (extra != 1)})" if extra else "")
