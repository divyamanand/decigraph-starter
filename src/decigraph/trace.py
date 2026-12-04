"""Which decisions drive a file, or one line of it.

Two sources are combined:

* Commit level: the commit that last touched a line (git blame) names decisions in a
  "Decision:" trailer, or a decision lists that commit under implementation.commits.
* Path level: an accepted decision's scope covers the file.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from decigraph import gitio
from decigraph.schema import Decision
from decigraph.service.results import ApplicableDecision
from decigraph.service.service import DecisionService

TRAILER_KEY = "Decision"
UNCOMMITTED = "0" * 40
_ID_IN_TEXT = re.compile(r"dec_[0-9a-f]{4,32}")
_FIELD, _RECORD = "\x1f", "\x1e"


@dataclass(frozen=True)
class BlameLine:
    line: int
    commit: str
    author: str
    email: str
    time: int
    summary: str


@dataclass
class Segment:
    """Consecutive lines last changed by one commit."""

    start: int
    end: int
    commit: str
    author: str
    email: str
    date: str
    summary: str
    decision_ids: list[str] = field(default_factory=list)
    unresolved: list[str] = field(default_factory=list)


@dataclass
class FileTrace:
    path: str
    tracked: bool
    file_decisions: list[ApplicableDecision]
    segments: list[Segment]
    decisions: dict[str, Decision]

    def at_line(self, line: int) -> Segment | None:
        return next((segment for segment in self.segments if segment.start <= line <= segment.end), None)


def relative_path(root: Path, path: str | Path) -> str:
    candidate = Path(path)
    if candidate.is_absolute():
        try:
            candidate = candidate.resolve().relative_to(root.resolve())
        except ValueError:
            raise ValueError(f"{path} is outside the repository {root}") from None
    return candidate.as_posix()


def blame(root: str | Path, path: str) -> list[BlameLine]:
    """git blame for the working copy of a file; [] when Git cannot blame it."""
    try:
        output = gitio.run(root, "blame", "--porcelain", "--", path)
    except gitio.GitError:
        return []
    meta: dict[str, dict[str, str]] = {}
    lines: list[BlameLine] = []
    current = ""
    final_line = 0
    for raw in output.split("\n"):
        if raw.startswith("\t"):
            info = meta.get(current, {})
            lines.append(BlameLine(
                line=final_line, commit=current, author=info.get("author", ""),
                email=info.get("author-mail", "").strip("<>"), time=int(info.get("author-time", "0") or 0),
                summary=info.get("summary", "")))
            continue
        head, _, rest = raw.partition(" ")
        if len(head) == 40 and all(char in "0123456789abcdef" for char in head):
            current = head
            parts = rest.split(" ")
            final_line = int(parts[1]) if len(parts) > 1 else 0
            meta.setdefault(current, {})
        elif current:
            meta[current][head] = rest
    return lines


def commit_trailers(root: str | Path, commits: list[str]) -> dict[str, list[str]]:
    """Decision references named in each commit's "Decision:" trailers."""
    wanted = [commit for commit in dict.fromkeys(commits) if commit and commit != UNCOMMITTED]
    if not wanted:
        return {}
    layout = f"%H{_FIELD}%(trailers:key={TRAILER_KEY},valueonly=true,separator=%x2C){_RECORD}"
    try:
        output = gitio.run(root, "log", "--no-walk=unsorted", f"--format={layout}", "--stdin",
                           stdin="\n".join(wanted) + "\n")
    except gitio.GitError:
        return {}
    found: dict[str, list[str]] = {}
    for record in output.split(_RECORD):
        commit, _, values = record.strip().partition(_FIELD)
        if commit:
            found[commit] = list(dict.fromkeys(_ID_IN_TEXT.findall(values)))
    return found


def trace_file(service: DecisionService, path: str | Path) -> FileTrace:
    root = service.repository_root
    relative = relative_path(root, path)
    decisions, _ = service._load()
    by_id = {decision.id: decision for decision in decisions}
    implemented_by = [(commit.lower(), decision.id) for decision in decisions
                      for commit in decision.implementation.commits if len(commit) >= 7]

    def resolve(reference: str) -> str | None:
        if reference in by_id:
            return reference
        matches = [identifier for identifier in by_id if identifier.startswith(reference)]
        return matches[0] if len(matches) == 1 else None

    blamed = blame(root, relative)
    trailers = commit_trailers(root, [line.commit for line in blamed])
    per_commit: dict[str, tuple[list[str], list[str]]] = {}
    for commit in {line.commit for line in blamed}:
        resolved, unresolved = [], []
        for reference in trailers.get(commit, []):
            identifier = resolve(reference)
            (resolved if identifier else unresolved).append(identifier or reference)
        for recorded, identifier in implemented_by:
            if commit != UNCOMMITTED and (commit.startswith(recorded) or recorded.startswith(commit)):
                resolved.append(identifier)
        per_commit[commit] = (list(dict.fromkeys(resolved)), list(dict.fromkeys(unresolved)))

    segments: list[Segment] = []
    for line in blamed:
        last = segments[-1] if segments else None
        if last is not None and last.commit == line.commit and last.end == line.line - 1:
            last.end = line.line
            continue
        resolved, unresolved = per_commit[line.commit]
        when = datetime.fromtimestamp(line.time, tz=timezone.utc).isoformat() if line.time else ""
        segments.append(Segment(start=line.line, end=line.line, commit=line.commit, author=line.author,
                                email=line.email, date=when, summary=line.summary,
                                decision_ids=list(resolved), unresolved=list(unresolved)))
    return FileTrace(path=relative, tracked=bool(blamed), file_decisions=service.applicable(relative, decisions=decisions),
                     segments=segments, decisions=by_id)
