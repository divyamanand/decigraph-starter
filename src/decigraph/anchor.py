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


def format_anchor(count: int, value: str, commit: str | None = None) -> str:
    """``decigraph-anchor:v1:<n>:<digest>``, plus ``@<commit>`` when the pin names the commit it was taken at."""
    return f"{PREFIX}{count}:{value}" + (f"@{commit}" if commit else "")


def _split(text: str) -> tuple[str, str | None]:
    body, _, commit = text.strip().partition("@")
    return body, (commit or None)


def pinned_commit(text: str) -> str | None:
    """The commit an anchor was pinned at (the optional ``@<sha>`` suffix), or None for a plain anchor."""
    commit = _split(text)[1]
    return commit if commit and len(commit) >= 7 and all(char in "0123456789abcdef" for char in commit) else None


def parse(text: str) -> tuple[int, str]:
    text = _split(text)[0]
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


def check_ancestry(commit: str, pinned: str, current_hashes: list[str], *, exists, is_ancestor, hashes_at) -> tuple[bool, str]:
    """A pin whose first events no longer sort first (an older branch was merged in) is still honest when the pinned
    commit is an ancestor of the history now: Git's own hashes make that commit, and the events in it, unchangeable.

    ``exists(commit)``, ``is_ancestor(commit)`` and ``hashes_at(commit)`` (ordered event file hashes) are supplied by
    the caller. Returns (still intact, explanation). It fails when the commit is gone or no longer an ancestor
    (history was rewritten), when the commit does not hold what the pin says, and when a pinned event was edited or
    removed after the pin."""
    count, value = parse(pinned)
    short = commit[:10]
    if not exists(commit):
        return False, (f"the pinned commit {short} is not in this repository: history was rewritten, or this clone is "
                       "shallow (fetch full history and try again)")
    if not is_ancestor(commit):
        return False, (f"history was rewritten: the pinned commit {short} is not an ancestor of the current history "
                       "any more (a force-push or rebase replaced it)")
    then = hashes_at(commit)
    if len(then) < count or digest(then[:count]) != value:
        return False, f"the pin does not match what commit {short} holds: it was not taken at that commit"
    missing = set(then[:count]) - set(current_hashes)
    if missing:
        return False, (f"{len(missing)} of the {count} pinned journal events were edited or removed after the pin "
                       f"(commit {short} is still in history, but its events are no longer the same files)")
    return True, (f"the pinned commit {short} is an ancestor of the current history and all {count} pinned events are "
                  "unchanged, so nothing was edited; an older branch merged in later sorts before them by timestamp, "
                  "which is why the plain prefix comparison differs")
