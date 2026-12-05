"""Matching repository paths against the patterns in a decision's scope.

A pattern is a file, a directory (which covers everything below it) or a glob.
In a glob, "*", "?" and "[...]" stay inside one path segment and "**" stands for
any number of segments.
"""
from __future__ import annotations

from fnmatch import fnmatchcase
from functools import lru_cache

_GLOB_CHARS = frozenset("*?[")
_WHOLE_REPOSITORY = frozenset({"", ".", "*", "**"})


@lru_cache(maxsize=65536)
def normalize(path: str) -> str:
    """Forward slashes, no empty or "." segments, ".." folded into the segment before it."""
    parts: list[str] = []
    for segment in path.replace("\\", "/").strip().split("/"):
        if segment in ("", "."):
            continue
        if segment == ".." and parts and parts[-1] != "..":
            parts.pop()
        else:
            parts.append(segment)
    return "/".join(parts)


@lru_cache(maxsize=65536)
def is_glob(pattern: str) -> bool:
    return any(char in _GLOB_CHARS for char in pattern)


def is_inside_repository(pattern: str) -> bool:
    """False for absolute paths and for paths that climb out with '..'."""
    raw = pattern.replace("\\", "/").strip()
    if raw.startswith("/") or (len(raw) > 1 and raw[1] == ":"):
        return False
    return ".." not in raw.split("/")


@lru_cache(maxsize=4096)
def _glob_covers(pattern: str, path: str) -> bool:
    """Segment-by-segment match; linear in len(pattern) * len(path), so no input is slow."""
    wanted, given = pattern.split("/"), path.split("/")
    # reachable[j] is True when the pattern consumed so far can match the first j path segments.
    reachable = [True] + [False] * len(given)
    for segment in wanted:
        if segment == "**":
            seen = False
            for index in range(len(given) + 1):
                seen = seen or reachable[index]
                reachable[index] = seen
        else:
            reachable = [False] + [reachable[index] and fnmatchcase(given[index], segment)
                                   for index in range(len(given))]
        if not any(reachable):
            return False
    # A pattern that matches a directory also covers what is inside it.
    return any(reachable)


@lru_cache(maxsize=262144)
def covers(pattern: str, path: str) -> bool:
    """True when "path" falls under the scope pattern."""
    wanted, candidate = normalize(pattern), normalize(path)
    if wanted in _WHOLE_REPOSITORY:
        return True
    # A real file name may contain glob characters (app/[id]/page.tsx): try it as written first.
    if candidate == wanted or candidate.startswith(wanted + "/"):
        return True
    return is_glob(wanted) and _glob_covers(wanted, candidate)


def specificity(pattern: str) -> tuple[int, int]:
    """Sort key: more literal path segments first, then longer patterns."""
    wanted = normalize(pattern)
    if wanted in _WHOLE_REPOSITORY:
        return (0, 0)
    literal = [segment for segment in wanted.split("/") if not is_glob(segment)]
    return (len(literal), len(wanted))


def best_match(patterns: list[str], path: str) -> str | None:
    """The most specific pattern covering "path", or None."""
    matching = [pattern for pattern in patterns if covers(pattern, path)]
    return max(matching, key=specificity) if matching else None


@lru_cache(maxsize=4096)
def _overlap(a: tuple[str, ...], b: tuple[str, ...]) -> bool:
    if not a or not b:
        return True                      # one pattern is a folder above the other
    if a[0] == "**":
        return _overlap(a[1:], b) or _overlap(a, b[1:])
    if b[0] == "**":
        return _overlap(a, b[1:]) or _overlap(a[1:], b)
    x, y = a[0], b[0]
    if is_glob(x) and is_glob(y):
        same = True
    elif is_glob(x):
        same = fnmatchcase(y, x)
    elif is_glob(y):
        same = fnmatchcase(x, y)
    else:
        same = x == y
    return same and _overlap(a[1:], b[1:])


def may_overlap(a: str, b: str) -> bool:
    """Could some file be covered by both patterns? Errs towards True for two globs."""
    left, right = normalize(a), normalize(b)
    if left in _WHOLE_REPOSITORY or right in _WHOLE_REPOSITORY:
        return True
    return covers(a, b) or covers(b, a) or _overlap(tuple(left.split("/")), tuple(right.split("/")))
