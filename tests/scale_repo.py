"""Generate a large, internally consistent DeciGraph repository (decisions, hash-chained journal, edges, git)."""
from __future__ import annotations

import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

from decigraph.graph.models import Edge
from decigraph.graph.relationships import RelationType
from decigraph.graph.repository import serialize_edge
from decigraph.integrity import content_hash
from decigraph.repositories.markdown import render_markdown
from decigraph.schema import Decision, Scope
from decigraph.service import Actor
from decigraph.service.journal import JournalEvent, RecordChange, serialize_event

AREAS = ["billing", "auth", "search", "ingest", "ui", "infra", "reports", "mail"]


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), "-c", "user.name=Gen", "-c", "user.email=gen@example.com", *args],
                   check=True, capture_output=True)


def generate(root: Path, count: int, *, commit: bool = True) -> list[str]:
    """Write ``count`` decisions (2 of 3 accepted) with journal events; returns decision ids."""
    root = Path(root)
    base = root / ".decisions"
    for sub in ("decisions", "journal", "graph/edges"):
        (base / sub).mkdir(parents=True, exist_ok=True)
    (root / "src").mkdir(exist_ok=True)
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    author, boss = Actor.human("gen@example.com", name="Gen Erator"), Actor.human("boss@example.com", name="Boss")
    journal = base / "journal"

    def write_event(event: JournalEvent) -> str:
        stamp = event.timestamp.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        text = serialize_event(event)
        (journal / f"{stamp}_{event.event_id.removeprefix('evt_')}.json").write_text(text, encoding="utf-8", newline="\n")
        last[event.decision_ids[0]] = (content_hash(text), event.timestamp)
        return content_hash(text)

    ids: list[str] = []
    last: dict[str, tuple[str, datetime]] = {}
    for n in range(count):
        area = AREAS[n % len(AREAS)]
        when = start + timedelta(seconds=n * 7)
        accepted = n % 3 != 0
        fields = dict(
            title=f"Decision {n} about {area} module {n // len(AREAS)} handling",
            summary=f"We choose approach {n} for the {area} module, number {n}.",
            context="Generated context " * 5, rationale="Generated rationale " * 8,
            scope=Scope(components=[area], paths=[f"src/{area}/mod{n // len(AREAS)}/"], tags=[f"t{n % 17}"]),
            proposed_by=author.label(), created_at=when, updated_at=when, revision=1,
        )
        proposed = Decision(**fields)
        text = render_markdown(proposed)
        propose_hash = write_event(JournalEvent(
            timestamp=when, actor=author, action="propose", decision_ids=[proposed.id],
            changes=[RecordChange(record_id=proposed.id, kind="decision", change="created", after_revision=1,
                                  after_status="proposed", after_hash=content_hash(text))]))
        if accepted:
            later = when + timedelta(seconds=3)
            final = proposed.model_dump(mode="python") | {
                "status": "accepted", "decided_by": boss.label(), "decided_at": later, "updated_at": later,
                "revision": 2, "approval": {"mode": "human"},
                "approvals": [{"by": boss.label(), "name": "Boss", "at": later}]}
            final = Decision.model_validate(final)
            text = render_markdown(final)
            write_event(JournalEvent(
                timestamp=later, actor=boss, action="accept", decision_ids=[proposed.id], prev_hash=propose_hash,
                changes=[RecordChange(record_id=proposed.id, kind="decision", change="updated", before_revision=1,
                                      after_revision=2, before_status="proposed", after_status="accepted",
                                      after_hash=content_hash(text))]))
        (base / "decisions" / f"{proposed.id}.md").write_text(text, encoding="utf-8", newline="\n")
        ids.append(proposed.id)
    for n in range(0, count - 1, 10):
        edge = Edge(source_id=ids[n], target_id=ids[n + 1], relation=RelationType.RELATED_TO)
        edge_text = serialize_edge(edge)
        (base / "graph" / "edges" / f"{edge.edge_id}.json").write_text(edge_text, encoding="utf-8")
        previous, stamp = last[ids[n]]          # H26: a link is journaled, like every record
        write_event(JournalEvent(
            timestamp=stamp + timedelta(seconds=1), actor=boss, action="link", decision_ids=[ids[n], ids[n + 1]],
            prev_hash=previous,
            changes=[RecordChange(record_id=edge.edge_id, kind="edge", change="created",
                                  after_hash=content_hash(edge_text))]))
    if commit:
        if not (root / ".git").exists():
            _git(root, "init", "-q", "-b", "main")
        (root / "src" / "app.py").write_text("print('hi')\n")
        _git(root, "add", "-A")
        _git(root, "commit", "-q", "-m", "seed")
    return ids
