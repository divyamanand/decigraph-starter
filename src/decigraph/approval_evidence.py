"""Resolve the content actually voted on, independently of the final signoff list.

The immutable approval event is the authority for its actor's vote, subject to
normal journal integrity, actor attribution and policy checks. Older events have
no explicit binding; only the exact decision bytes named by their after_hash can
supply one. No inference from an actor name or a final signoff digest is allowed.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Callable

import yaml

from decigraph import correction, gitio
from decigraph.integrity import content_hash
from decigraph.repositories.errors import RepositoryError
from decigraph.repositories.markdown import parse_markdown, render_markdown
from decigraph.schema import Decision
from decigraph.service.journal import JournalEvent, RecordChange

SnapshotLookup = Callable[[str, str], Decision | None]
APPROVING = frozenset({"approve", "accept", "supersede", "correct"})


def snapshot_lookup(root: str | Path, directory: str, ref: str = "HEAD", *, states=()) -> SnapshotLookup:
    """Look up historical decision versions by exact canonical file hash, on demand.

    Restrict Git history to the reviewed ref (or HEAD for worktree reads). The
    current/base snapshots avoid a subprocess for the usual single-vote case.
    Unavailable bytes are not evidence. Never use a record from an unrelated ref.
    """
    snapshots = {(identifier, state.decision_hashes[identifier]): decision
                 for state in states for identifier, decision in state.decisions.items()
                 if identifier in state.decision_hashes}
    scanned = set()

    def lookup(identifier: str, digest: str) -> Decision | None:
        key = (identifier, digest)
        if key in snapshots:
            return snapshots[key]
        if identifier not in scanned:
            scanned.add(identifier)
            try:
                prefix = gitio.run(root, "rev-parse", "--show-prefix").strip()
                path = f"{prefix}{directory.strip('/')}/decisions/{identifier}.md"
                commits = gitio.run(root, "log", "--full-history", "--format=%H", ref, "--", f":(top){path}")
                for commit in commits.splitlines():
                    try:
                        text = gitio.run(root, "show", f"{commit}:{path}")
                        decision = parse_markdown(text)
                        if decision.id == identifier:
                            snapshots[identifier, content_hash(text)] = decision
                    except (gitio.GitError, ValueError, yaml.YAMLError, RepositoryError):
                        continue
            except gitio.GitError:
                pass
        return snapshots.get(key)

    return lookup


def _wording_transition(event: JournalEvent, change: RecordChange) -> tuple[str, str] | None:
    vote = change.vote
    if (vote is None or event.action != "correct" or change.before_status != "accepted"
            or change.after_status != "accepted" or not event.note.startswith("wording-only: ")
            or vote.before_text is None or vote.after_text is None):
        return None
    try:
        old = Decision(**vote.before_text)
        new = Decision(**vote.after_text)
    except (TypeError, ValueError):
        return None
    if old.text_fields() != vote.before_text or new.text_fields() != vote.after_text:
        return None
    if vote.digest != new.text_digest():
        return None
    return _checked_transition(event, old, new)


def _checked_transition(event: JournalEvent, old: Decision, new: Decision) -> tuple[str, str] | None:
    if old.formalization != new.formalization:
        return None
    if any(old.text_fields()[k] != new.text_fields()[k] for k in ("alternatives", "consequences")):
        return None
    binding = correction.parse_binding(event.note)
    assessment = correction.assess(old, new)
    if (binding is None or binding[1:] != (old.text_digest(), new.text_digest())
            or binding[0] != frozenset(c.name for c in assessment.changes)
            or assessment.guarded):
        return None
    return old.text_digest(), new.text_digest()


def _legacy_transition(event: JournalEvent, change: RecordChange, new: Decision,
                       versions: dict[int, set[str]], lookup: SnapshotLookup) -> tuple[str, str] | None:
    """Replay a pre-binding correction only with a unique, recoverable accepted input."""
    if (not event.note.startswith("wording-only: ")
            or not change.before_status == change.after_status == new.status == "accepted"
            or change.before_revision is None or change.after_revision != new.revision
            or new.revision != change.before_revision + 1):
        return None
    inputs = versions.get(change.before_revision, set())
    if len(inputs) != 1:
        return None
    old = lookup(new.id, next(iter(inputs)))
    if old is None or old.id != new.id or old.status != "accepted" or old.revision != change.before_revision:
        return None
    return _checked_transition(event, old, new)


def bound_approvals(decision: Decision, history: list[JournalEvent],
                    lookup: SnapshotLookup | None = None) -> set[str]:
    """Return labels of signoffs backed by actor, vote time and text provenance.

    Wording-only corrections may extend a binding only after independently
    classifying their exact old/new text. A correction never creates another
    person's vote. Retain separate bindings for divergent branch versions.
    """
    proofs: dict[tuple[str, datetime], set[str]] = defaultdict(set)

    def carry(transition: tuple[str, str] | None) -> None:
        if transition is not None:
            old, new = transition
            for digests in proofs.values():
                if old in digests:
                    digests.add(new)

    current_hash = None
    accepted_versions: dict[int, set[str]] = defaultdict(set)
    for event in history:
        if event.schema_version == "1.0":
            continue
        change = next((c for c in event.changes if c.kind == "decision" and c.record_id == decision.id), None)
        if change is None or change.after_status not in ("proposed", "accepted") or not change.after_hash:
            continue
        if change.after_status == "accepted" and change.after_revision is not None:
            accepted_versions[change.after_revision].add(change.after_hash)
        if event.actor.kind != "human" or event.action not in APPROVING:
            continue
        label = event.actor.label()
        if change.vote is not None:
            vote = change.vote
            # A bulk event can be slightly later than its common signoff time.
            if vote.at > event.timestamp:
                continue
            carry(_wording_transition(event, change))
            proofs[label, vote.at].add(vote.digest)
            continue
        # Legacy 1.1: recover the precise historical output; never use current
        # signoffs when the actual bytes do not match that event's hash.
        historical = lookup(decision.id, change.after_hash) if lookup is not None else None
        if historical is None:
            if current_hash is None:
                current_hash = content_hash(render_markdown(decision))
            if current_hash == change.after_hash:
                historical = decision
        if historical is None or historical.id != decision.id:
            continue
        signoff = next((s for s in historical.approvals if s.by.lower() == label), None)
        if signoff is not None and signoff.at <= event.timestamp:
            digest = historical.text_digest()
            if signoff.content_hash in (None, digest):
                if lookup is not None and event.action == "correct":
                    carry(_legacy_transition(event, change, historical, accepted_versions, lookup))
                proofs[label, signoff.at].add(digest)
    digest = decision.text_digest()
    return {s.by.lower() for s in decision.approvals
            if s.content_hash in (None, digest) and digest in proofs.get((s.by.lower(), s.at), ())}
