"""``decigraph migrate``: rewrite decision files to the current schema.

Only decision files are rewritten, in one all-or-nothing UnitOfWork. Records are
read with the normal upgrade-on-read path and written back unchanged apart from
``schema_version`` (revision and timestamps are kept). Existing journal events are
never touched. For every rewritten record one new ``migrate`` event is appended
(hash chain intact, ``after_hash`` of the new file) by an actor the policy lets
change accepted decisions; ``who``/history ignore ``migrate`` events, so the
migrating person is not listed as a participant. ``review`` reports a migration
whose content is unchanged as info.

Nothing is written unless every decision file is either current or upgradable.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import yaml

from decigraph.integrity import content_hash
from decigraph.repositories.markdown import parse_markdown, render_markdown
from decigraph.schema import READABLE_SCHEMA_VERSIONS, SCHEMA_VERSION, is_newer_schema
from decigraph.service.actors import Actor
from decigraph.service.errors import ServiceError
from decigraph.service.journal import JournalEvent, JournalRepository, RecordChange, serialize_event
from decigraph.service.lock import ActionLock
from decigraph.service.policy import DecisionPolicy
from decigraph.service.unit_of_work import UnitOfWork


class MigrationError(ServiceError):
    """The repository cannot be migrated automatically; no file was changed."""


@dataclass
class MigrationResult:
    dry_run: bool
    migrated: list[str] = field(default_factory=list)        # decision ids rewritten
    would_migrate: list[str] = field(default_factory=list)   # dry run: ids that would be rewritten
    up_to_date: int = 0

    def to_json(self) -> dict:
        return {"dry_run": self.dry_run, "target_schema": SCHEMA_VERSION, "migrated": self.migrated,
                "would_migrate": self.would_migrate, "up_to_date": self.up_to_date}


def _raw_version(text: str) -> object:
    text = text.replace("\r\n", "\n")
    if not text.startswith("---\n") or "\n---\n" not in text[4:] + "\n":
        raise ValueError("missing YAML frontmatter")
    payload = yaml.safe_load(text[4:].split("\n---\n", 1)[0])
    if not isinstance(payload, dict):
        raise ValueError("YAML frontmatter must contain a mapping")
    return payload.get("schema_version")


MIGRATE = "migrate"


def migrate(repository_root: str | Path, *, dry_run: bool = False, directory_name: str = ".decisions",
            actor: Actor | None = None) -> MigrationResult:
    """Rewrite old-schema decision files and journal one ``migrate`` event per file.

    ``actor`` defaults to the person running the command. Raises PolicyViolation (nothing written) when the
    policy does not let that actor change accepted decisions (the same rule as re-scoping one).
    """
    root = Path(repository_root).expanduser().resolve()
    base = root / directory_name
    storage = base / "decisions"
    result = MigrationResult(dry_run=dry_run)
    if not storage.is_dir():
        return result

    with ActionLock(base):
        writes: dict[Path, str] = {}
        problems: list[str] = []
        for path in sorted(storage.glob("dec_*.md")):
            name = path.stem
            try:
                text = path.read_text(encoding="utf-8")
                version = _raw_version(text)
            except (OSError, ValueError, yaml.YAMLError) as error:
                problems.append(f"{name}: cannot be read ({error}); fix or restore this file by hand")
                continue
            if version == SCHEMA_VERSION:
                result.up_to_date += 1
            elif version in READABLE_SCHEMA_VERSIONS:
                try:
                    decision = parse_markdown(text)
                    if decision.id != name:
                        raise ValueError(f"filename ID does not match frontmatter ID {decision.id!r}")
                    rendered = render_markdown(decision)
                    if parse_markdown(rendered) != decision:
                        raise ValueError("rewrite would change the record's content")
                except Exception as error:
                    problems.append(f"{name}: schema {version} cannot be upgraded ({error}); fix this file by hand")
                    continue
                writes[path] = rendered
            elif is_newer_schema(version):
                problems.append(f"{name}: schema {version} is newer than this decigraph ({SCHEMA_VERSION}); "
                                "upgrade decigraph instead of migrating")
            else:
                problems.append(
                    f"{name}: schema {version!r} cannot be migrated automatically. Manual step: bring the file's "
                    f"fields up to schema {', '.join(sorted(READABLE_SCHEMA_VERSIONS))} and set schema_version "
                    "accordingly, or re-create the decision")
        if problems:
            raise MigrationError("Nothing was changed. " + "; ".join(problems))

        ids = [path.stem for path in writes]
        if dry_run:
            result.would_migrate = ids
            return result
        if writes:
            if actor is None:
                from decigraph.identity import current_actor
                actor = current_actor(root)
            DecisionPolicy.load(base).check("rescope", actor)
            journal = JournalRepository(base)
            stamp = datetime.now(timezone.utc)
            unit = UnitOfWork()
            for path, content in writes.items():
                decision = parse_markdown(content)
                event = JournalEvent(
                    timestamp=stamp, actor=actor, action=MIGRATE, decision_ids=[decision.id],
                    changes=[RecordChange(record_id=decision.id, kind="decision", change="updated",
                                          after_revision=decision.revision, after_status=decision.status,
                                          after_hash=content_hash(content))],
                    note=f"schema migrated to {SCHEMA_VERSION}", prev_hash=journal.previous_hash(decision.id))
                unit.write(path, content)
                unit.write(journal.path_for(event), serialize_event(event))
            unit.commit()
        result.migrated = ids
        return result
