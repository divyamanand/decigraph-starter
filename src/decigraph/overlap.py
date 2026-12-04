"""Propose-time feedback: which decisions already govern the same code, and which look like duplicates.

Everything here is pure, deterministic and standard-library only. It is information for the
person or agent proposing, never a block.

Duplicate rules (on titles only):

* exact: the titles are equal after lower-casing and dropping punctuation and extra whitespace
  ("Use  PostgreSQL!" == "use postgresql").
* near: the sets of title tokens (lower-case alphanumeric words) have a Jaccard similarity of at
  least ``NEAR_DUPLICATE_THRESHOLD`` (0.8). No stop-word removal or stemming, so the same inputs
  always give the same answer.

Scope rules: two scopes overlap when any pair of their path patterns overlaps (one covers the other
by file, folder prefix or glob; two globs overlap when the literal folders before their first glob
segment are nested) or when they share a component name (case-insensitive).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

from decigraph import paths as scope_paths
from decigraph.schema import Decision

NEAR_DUPLICATE_THRESHOLD = 0.8
LIVE_STATUSES = ("accepted", "proposed")
_WORD = re.compile(r"[a-z0-9]+")


def title_tokens(title: str) -> tuple[str, ...]:
    return tuple(_WORD.findall(title.lower()))


def normalise_title(title: str) -> str:
    """Case, whitespace and punctuation-insensitive form of a title."""
    return " ".join(title_tokens(title))


def jaccard(left: Iterable[str], right: Iterable[str]) -> float:
    first, second = set(left), set(right)
    if not first or not second:
        return 0.0
    return len(first & second) / len(first | second)


def _literal_prefix(pattern: str) -> list[str]:
    parts: list[str] = []
    for segment in scope_paths.normalize(pattern).split("/"):
        if scope_paths.is_glob(segment):
            break
        parts.append(segment)
    return parts


def paths_overlap(left: str, right: str) -> bool:
    """True when some file could fall under both scope patterns."""
    if scope_paths.covers(left, right) or scope_paths.covers(right, left):
        return True
    if scope_paths.is_glob(left) and scope_paths.is_glob(right):
        first, second = _literal_prefix(left), _literal_prefix(right)
        shorter = min(len(first), len(second))
        return first[:shorter] == second[:shorter]
    return False


def scopes_overlap(paths: Iterable[str], components: Iterable[str],
                   other_paths: Iterable[str], other_components: Iterable[str]) -> str | None:
    """The first reason two scopes overlap ("path src/db" / "component api"), or None."""
    other_list = list(other_paths)
    for mine in paths:
        for theirs in other_list:
            if paths_overlap(mine, theirs):
                return f"path {theirs}"
    shared = {item.lower() for item in components} & {item.lower() for item in other_components}
    if shared:
        return f"component {sorted(shared)[0]}"
    return None


def lost_paths(old: Iterable[str], new: Iterable[str]) -> list[str]:
    """Old scope patterns that no pattern of the new scope covers any more."""
    kept = list(new)
    return [pattern for pattern in old if not any(scope_paths.covers(candidate, pattern) for candidate in kept)]


@dataclass(frozen=True)
class Overlap:
    decision: Decision
    reason: str


@dataclass(frozen=True)
class Duplicate:
    decision: Decision
    kind: str       # "exact" or "near"
    similarity: float


@dataclass(frozen=True)
class OverlapReport:
    overlaps: list[Overlap]
    duplicates: list[Duplicate]


def find_overlaps(decisions: Iterable[Decision], scope_paths_: Iterable[str], title: str, *,
                  components: Iterable[str] = (), exclude_id: str | None = None,
                  threshold: float = NEAR_DUPLICATE_THRESHOLD) -> OverlapReport:
    """Accepted and proposed decisions whose scope overlaps, and those whose title duplicates ``title``.

    Overlaps are listed accepted first, then proposed, each by id. Duplicates are exact first, then
    by falling similarity. Duplicates need no scope overlap: the same title anywhere is worth a look.
    """
    wanted_paths, wanted_components = list(scope_paths_), list(components)
    tokens, normal = title_tokens(title), normalise_title(title)
    overlaps: list[Overlap] = []
    duplicates: list[Duplicate] = []
    for item in decisions:
        if item.status not in LIVE_STATUSES or item.id == exclude_id:
            continue
        reason = scopes_overlap(wanted_paths, wanted_components, item.scope.paths, item.scope.components)
        if reason:
            overlaps.append(Overlap(item, reason))
        if tokens:
            if normalise_title(item.title) == normal:
                duplicates.append(Duplicate(item, "exact", 1.0))
            else:
                score = jaccard(tokens, title_tokens(item.title))
                if score >= threshold:
                    duplicates.append(Duplicate(item, "near", round(score, 2)))
    overlaps.sort(key=lambda found: (found.decision.status != "accepted", found.decision.id))
    duplicates.sort(key=lambda found: (found.kind != "exact", -found.similarity, found.decision.id))
    return OverlapReport(overlaps, duplicates)


def duplicate_pairs(decisions: list[Decision]) -> list[tuple[Decision, Decision]]:
    """(decision, accepted twin) pairs: same normalised title as an accepted decision with an overlapping scope.

    Between two accepted decisions only the newer one is reported, so each pair appears once.
    """
    # Group the accepted decisions by normalised title once, so only same-title decisions are ever compared.
    normal = {id(item): normalise_title(item.title) for item in decisions}
    accepted_by_title: dict[str, list[Decision]] = {}
    for twin in decisions:
        if twin.status == "accepted":
            accepted_by_title.setdefault(normal[id(twin)], []).append(twin)
    pairs = []
    for item in decisions:
        title = normal[id(item)]
        if item.status not in LIVE_STATUSES or not title:
            continue
        for twin in accepted_by_title.get(title, ()):
            if twin.id == item.id:
                continue
            if item.status == "accepted" and (item.created_at, item.id) < (twin.created_at, twin.id):
                continue
            if scopes_overlap(item.scope.paths, item.scope.components, twin.scope.paths, twin.scope.components):
                pairs.append((item, twin))
    return pairs


def to_json(report: OverlapReport) -> dict:
    """The shape shared by the CLI --json output and the MCP propose tool."""
    def brief(item: Decision) -> dict:
        return {"id": item.id, "short_id": item.short_id, "title": item.title, "status": item.status}
    return {
        "overlaps": [{**brief(found.decision), "reason": found.reason} for found in report.overlaps],
        "duplicates": [{**brief(found.decision), "kind": found.kind, "similarity": found.similarity,
                        "advice": f"looks like a duplicate of {found.decision.short_id}; consider supersede or comment"}
                       for found in report.duplicates],
    }


def to_lines(report: OverlapReport) -> list[str]:
    """Human text for the CLI: governing decisions first, then duplicate flags."""
    lines = []
    if report.overlaps:
        lines.append("Decisions already covering the same scope:")
        lines += [f"  {found.decision.short_id}  {found.decision.status:<9}  {found.decision.title}"
                  for found in report.overlaps]
    for found in report.duplicates:
        lines.append(f"Looks like a {'duplicate' if found.kind == 'exact' else 'near-duplicate'} of "
                     f"{found.decision.short_id} ({found.decision.title!r}); consider supersede or comment.")
    return lines
