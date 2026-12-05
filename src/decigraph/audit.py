"""``decigraph audit``: a read-only replay of review over a range of history, with an evidence table.

``review --base ROOT --head main`` is ONE comparison: an event added and removed again inside the range is not in
that diff. ``audit`` runs the review for every commit on the first-parent line (each commit against its first
parent), so a removal, a rollback or a backdated accept in the middle of history shows up in the commit that made
it, and it prints, per accepted decision, who approved it and when (event timestamps are self-reported), the commit
that added the approving event, that commit's signature status (``git log --format=%G?``) and signer, and the
config.yaml version in force. Nothing is written.
"""
from __future__ import annotations

from pathlib import Path

from decigraph import gitio, review
from decigraph.service.journal import JournalEvent

_DECIDING = ("accept", "approve", "supersede", "confirm")
_SHOWN_LEVELS = ("error", "conflict", "warning")


def _commits(root: Path, first: str | None, last: str) -> list[tuple[str, str, str, str, str]]:
    """(sha, first parent or '', author e-mail, committer date, subject), oldest first, first-parent line only."""
    span = f"{first}..{last}" if first else last
    out = gitio.run(root, "log", "--first-parent", "--reverse", "--format=%H%x1f%P%x1f%ae%x1f%cI%x1f%s", span)
    found = []
    for line in out.splitlines():
        sha, parents, author, when, subject = (line.split("\x1f") + ["", "", "", "", ""])[:5]
        if sha:
            found.append((sha, parents.split()[0] if parents.split() else "", author, when, subject))
    return found


def _adding_commits(root: Path, directory: str) -> dict[str, str]:
    """Journal file name -> the oldest commit that added it."""
    top = gitio.run(root, "rev-parse", "--show-prefix").strip()
    out = gitio.run(root, "log", "--diff-filter=A", "--format=%x00%H", "--name-only", "--",
                    f"{top}{directory.strip('/')}/journal")
    found: dict[str, str] = {}
    for block in out.split("\x00"):
        lines = [line for line in block.splitlines() if line.strip()]
        for name in lines[1:]:
            found[name.rsplit("/", 1)[-1]] = lines[0].strip()       # newest first: the oldest commit wins
    return found


def _signatures(root: Path, shas: set[str]) -> dict[str, tuple[str, str]]:
    if not shas:
        return {}
    out = gitio.run(root, "log", "--no-walk", "--format=%H%x1f%G?%x1f%GS", *sorted(shas))
    found = {}
    for line in out.splitlines():
        sha, status, signer = (line.split("\x1f") + ["", ""])[:3]
        found[sha] = (status or "N", signer)
    return found


def _policy_version(root: Path, directory: str, sha: str, cache: dict[str, str]) -> str:
    if sha not in cache:
        top = gitio.run(root, "rev-parse", "--show-prefix").strip()
        out = gitio.run(root, "log", "-1", "--format=%h", sha, "--", f"{top}{directory.strip('/')}/{review.CONFIG_FILENAME}",
                        check=False).strip()
        cache[sha] = out or "defaults (no committed config)"
    return cache[sha]


def _touches(event: JournalEvent, decision_id: str) -> bool:
    return decision_id in event.decision_ids or any(c.record_id == decision_id for c in event.changes)


def evidence(root: Path, to: str, directory: str) -> list[dict]:
    """One row per decision that is accepted at ``to``."""
    state = review.state_at(root, to, directory)
    adding = _adding_commits(root, directory)
    rows: list[dict] = []
    deciding: dict[str, list[tuple[JournalEvent, str | None]]] = {}
    for event in sorted(state.events, key=lambda e: (e.timestamp, e.event_id)):
        if event.action not in _DECIDING:
            continue
        name = state.event_paths.get(event.event_id, "").rsplit("/", 1)[-1]
        for decision_id in {*event.decision_ids, *(c.record_id for c in event.changes if c.kind == "decision")}:
            deciding.setdefault(decision_id, []).append((event, adding.get(name)))
    wanted = {sha for items in deciding.values() for _, sha in items if sha}
    signatures = _signatures(root, wanted)
    versions: dict[str, str] = {}
    for decision_id, decision in sorted(state.decisions.items()):
        if decision.status != "accepted":
            continue
        approvers = []
        for event, sha in deciding.get(decision_id, []):
            status, signer = signatures.get(sha or "", ("N", ""))
            approvers.append({"actor": event.actor.id if event.actor.kind == "human" else event.actor.display(),
                              "kind": event.actor.kind, "action": event.action,
                              "event_time": event.timestamp.isoformat(), "commit": sha, "signature": status,
                              "signer": signer})
        last = next((a for a in reversed(approvers) if a["commit"]), None)
        rows.append({
            "id": decision_id, "title": decision.title, "approvers": approvers,
            "adding_commit": last["commit"] if last else None,
            "signature": last["signature"] if last else "N",
            "signer": last["signer"] if last else "",
            "policy_version": _policy_version(root, directory, last["commit"], versions) if last
            else "unknown (no commit adds its approving events)",
        })
    return rows


def audit(root: str | Path, first: str | None = None, to: str = "HEAD", directory: str = ".decisions") -> dict:
    """Replay review per first-parent commit and build the evidence table at ``to``."""
    root = Path(root)
    review.check_ref(to)
    if first:
        review.check_ref(first)
    commits = []
    for sha, parent, author, when, subject in _commits(root, first, to):
        entry = {"commit": sha, "author": author, "date": when, "subject": subject, "findings": []}
        if not parent:
            entry["note"] = "root commit: nothing to compare with"
        else:
            report = review.review(root, parent, sha, directory=directory, local=True)
            entry["findings"] = [
                {"code": f.code, "level": f.level, "message": f.message, "decision_ids": list(f.decision_ids)}
                for f in report.findings if f.new and f.level in _SHOWN_LEVELS]
        commits.append(entry)
    flagged = [c for c in commits if c["findings"]]
    return {
        "from": first, "to": to, "commits_audited": len(commits),
        "errors": sum(1 for c in flagged for f in c["findings"] if f["level"] in ("error", "conflict")),
        "warnings": sum(1 for c in flagged for f in c["findings"] if f["level"] == "warning"),
        "commits": commits,
        "decisions": evidence(root, to, directory),
    }


def to_text(data: dict) -> str:
    lines = [f"Audit of {data['commits_audited']} commit(s) up to {data['to']}"
             + (f" (after {data['from']})" if data["from"] else " (the whole first-parent history)")
             + f": {data['errors']} error(s), {data['warnings']} warning(s). Event times are self-reported; "
               "commit dates and signatures are what Git recorded.", ""]
    flagged = [c for c in data["commits"] if c["findings"]]
    if flagged:
        lines.append("Findings by commit")
        for commit in flagged:
            lines.append(f"  {commit['commit'][:8]} {commit['date']} {commit['author']}: {commit['subject']}")
            for finding in commit["findings"]:
                lines.append(f"    [{finding['level']}] {finding['code']}: {finding['message']}")
        lines.append("")
    else:
        lines += ["No findings in any commit.", ""]
    lines.append(f"Evidence for {len(data['decisions'])} accepted decision(s)")
    for row in data["decisions"]:
        lines.append(f"  {row['id']}  {row['title']}")
        lines.append(f"    added by commit {(row['adding_commit'] or 'unknown')[:8]}, signature {row['signature']}"
                     + (f" ({row['signer']})" if row["signer"] else "") + f", config.yaml version {row['policy_version']}")
        for item in row["approvers"]:
            lines.append(f"    {item['event_time']}  {item['action']:<9} {item['actor']}"
                         f"  commit {(item['commit'] or 'unknown')[:8]}  signature {item['signature']}")
    return "\n".join(lines) + "\n"
