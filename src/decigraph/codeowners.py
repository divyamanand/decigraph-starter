"""Parse a CODEOWNERS file and answer "who owns this path?" (GitHub semantics).

Last matching pattern wins; "#" starts a comment; a pattern with no owners
clears ownership; a leading or inner "/" anchors a pattern to the repository
root; a trailing "/" restricts it to directories; "*" and "?" stay inside one
path segment and "**" spans segments. Pure standard library.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

LOCATIONS = (".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS")
DECISIONS_DIR = ".decisions/"

_EMAIL = re.compile(r"^[^@\s/]+@[^@\s/]+\.[^@\s/]+$")
_HANDLE = re.compile(r"^@[^@\s/]+(/[^@\s/]+)?$")


def _clean(path: str) -> str:
    cleaned = path.replace("\\", "/").strip()
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned.lstrip("/")


def _translate(glob: str) -> str:
    out: list[str] = []
    i, n = 0, len(glob)
    while i < n:
        c = glob[i]
        if c == "*":
            if glob.startswith("**", i):
                j = i + 2
                if glob.startswith("/", j) and (i == 0 or glob[i - 1] == "/"):
                    out.append("(?:.*/)?")        # "**/" = zero or more folders
                    i = j + 1
                else:
                    out.append(".*")
                    i = j
                continue
            out.append("[^/]*")
        elif c == "?":
            out.append("[^/]")
        else:
            out.append(re.escape(c))
        i += 1
    return "".join(out)


def _compile(pattern: str) -> re.Pattern[str]:
    directory_only = pattern.endswith("/")
    body = pattern.rstrip("/")
    anchored = "/" in body
    body = body.lstrip("/")
    prefix = "" if anchored else "(?:.*/)?"
    tail = "/.*" if directory_only else "(?:/.*)?"
    return re.compile("^" + prefix + _translate(body) + tail + "$", re.DOTALL)


def _is_owner(token: str) -> bool:
    return bool(_HANDLE.match(token) or _EMAIL.match(token))


@dataclass(frozen=True)
class _Rule:
    pattern: str
    regex: re.Pattern[str]
    owners: tuple[str, ...]


@dataclass
class CodeOwners:
    rules: list[_Rule] = field(default_factory=list)
    status: str = "present"          # "present" or "absent"
    source: str | None = None        # repo-relative location of the file read

    def owners_for(self, path: str) -> list[str]:
        """Owners of a repository path ("dir/" with a trailing slash = a folder)."""
        target = _clean(path)
        found: tuple[str, ...] = ()
        for rule in self.rules:
            if rule.regex.match(target):
                found = rule.owners
        return list(found)


def parse(text: str) -> CodeOwners:
    rules: list[_Rule] = []
    for raw in text.splitlines():
        tokens = raw.split()
        if not tokens or tokens[0].startswith("#"):
            continue
        pattern, rest = tokens[0], tokens[1:]
        owners: list[str] = []
        for token in rest:
            if token.startswith("#"):
                break
            if _is_owner(token):
                owners.append(token)
        rules.append(_Rule(pattern, _compile(pattern), tuple(owners)))
    return CodeOwners(rules=rules)


def load(root: str | Path) -> CodeOwners:
    """Read the first CODEOWNERS found under root (GitHub's precedence order)."""
    base = Path(root)
    for location in LOCATIONS:
        candidate = base / location
        if candidate.is_file():
            text = candidate.read_text(encoding="utf-8", errors="replace")
            parsed = parse(text.lstrip("﻿"))
            parsed.source = location
            return parsed
    return CodeOwners(status="absent")


def decisions_owners(root: str | Path) -> list[str]:
    """Owners of the .decisions/ directory ([] if no CODEOWNERS or no match)."""
    return load(root).owners_for(DECISIONS_DIR)
