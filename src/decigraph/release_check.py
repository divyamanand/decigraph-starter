"""Deterministic release checks: does the changelog match the version being released?"""
from __future__ import annotations

import re

_IDENT = r"(?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*)"
SEMVER = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    rf"(?:-({_IDENT}(?:\.{_IDENT})*))?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$"
)
_HEADING = re.compile(r"^##\s+\[([^\]]+)\]", re.MULTILINE)


def _key(version: str):
    """Sort key following semver precedence (build metadata ignored)."""
    m = SEMVER.match(version)
    assert m
    core = tuple(int(m.group(i)) for i in (1, 2, 3))
    if m.group(4) is None:
        return core, (1,)  # a release outranks its own pre-releases
    parts = tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in m.group(4).split("."))
    return core, (0, parts)


def check_release(changelog_text: str, pyproject_version: str) -> list[str]:
    """Return a list of problems; an empty list means the changelog is ready for this version."""
    problems: list[str] = []
    if not SEMVER.match(pyproject_version or ""):
        problems.append(f"version {pyproject_version!r} is not valid semantic version (MAJOR.MINOR.PATCH)")
        return problems

    entries = [h.strip() for h in _HEADING.findall(changelog_text) if h.strip().lower() != "unreleased"]
    for h in entries:
        if not SEMVER.match(h):
            problems.append(f"changelog heading [{h}] is not valid semantic version")
    versions = [h for h in entries if SEMVER.match(h)]

    if pyproject_version not in versions:
        problems.append(f"no section for version {pyproject_version} in the changelog")
        return problems

    idx = versions.index(pyproject_version)
    if idx + 1 < len(versions):
        previous = versions[idx + 1]
        if _key(pyproject_version) <= _key(previous):
            problems.append(
                f"version {pyproject_version} is not greater than the previous changelog entry {previous}"
            )
    return problems
