"""Typo and wording corrections of accepted decisions (``decigraph correct``).

An accepted decision's text is fixed; the one exception is a journaled ``correct`` event written by a person
the policy lets decide on it. The event's note carries a binding to the exact change:

    <reason> [correct fields=summary,title old=sha256:... new=sha256:...]

``old`` and ``new`` are ``Decision.text_digest()`` before and after. ``decigraph review`` accepts a text change
on an accepted decision only when a chain of such events leads from the base's digest to the head's digest.
"""
from __future__ import annotations

import re

CORRECTABLE_FIELDS = ("title", "summary", "rationale", "context")
_BINDING = re.compile(r"\[correct fields=([a-z,]+) old=(sha256:[0-9a-f]{64}) new=(sha256:[0-9a-f]{64})\]\s*$")


def binding_note(reason: str, fields: list[str], old_digest: str, new_digest: str) -> str:
    return f"{reason.strip()} [correct fields={','.join(sorted(fields))} old={old_digest} new={new_digest}]"


def parse_binding(note: str) -> tuple[frozenset[str], str, str] | None:
    """(fields, old digest, new digest) from a correct event's note, or None when the note carries no binding."""
    match = _BINDING.search(note or "")
    if match is None:
        return None
    fields = frozenset(match.group(1).split(","))
    if not fields <= set(CORRECTABLE_FIELDS):
        return None
    return fields, match.group(2), match.group(3)
