"""Reading import files (``decigraph import``, ``propose --from-json`` with a list) into proposals (H43).

An import never carries a decision's status or approvals over: everything arrives as ``proposed`` and people approve it
in review. Legacy fields (``status: accepted``, ``decided_by``, ``approvals``, author, date, ...) are accepted so that
exports of other tools load unchanged, but they are IGNORED as facts; what they said is kept as one ``legacy:`` line at
the end of the decision's ``context`` for the record. Ids may be readable ("ADR-007"): a real ``dec_`` id is generated
from them (the same input always gives the same id, so re-importing with ``--skip-existing`` is safe).
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from decigraph.schema import DECISION_ID_PATTERN, Decision

FIELDS_REQUIRED = ("title", "summary")
FIELDS_OPTIONAL = ("id", "context", "rationale", "alternatives", "consequences", "scope", "review_by", "sources",
                   "implementation")
VALID_FIELDS = FIELDS_REQUIRED + FIELDS_OPTIONAL
# Accepted but never trusted: recorded in the legacy line, then dropped.
LEGACY_FIELDS = ("status", "approvals", "approval", "decided_by", "decided_at", "proposed_by", "proposed_for",
                 "revision", "author", "date", "created_at", "updated_at", "schema_version")
_LEGACY_LABEL = {"proposed_by": "author", "author": "author", "created_at": "date", "date": "date",
                 "status": "status", "decided_by": "decided_by", "decided_at": "decided_at", "approvals": "approvals"}


def schema_help() -> str:
    """The import JSON schema, for ``decigraph import --help`` and the error messages."""
    return (
        "Input: a JSON file holding a list of objects (or one object), or a folder of such files.\n"
        f"  required: {', '.join(FIELDS_REQUIRED)}\n"
        f"  optional: {', '.join(FIELDS_OPTIONAL)}\n"
        "    id            a dec_<32 hex> id, or any readable id such as \"ADR-007\" (a dec_ id is generated from it)\n"
        "    scope         {\"paths\": [...], \"components\": [...], \"tags\": [...], \"repository\": \"...\"}\n"
        "    alternatives  [{\"name\": ..., \"description\": ..., \"rejected_reason\": ...}]\n"
        "    consequences  [\"text\", ...]    sources [{\"kind\": \"document\", \"title\": ..., \"url\": ...}]\n"
        "    review_by     YYYY-MM-DD\n"
        f"  accepted but ignored: {', '.join(LEGACY_FIELDS)}\n"
        "    Everything is imported as proposed. What these fields said is kept as a `legacy:` line at the end of\n"
        "    the decision's context (original status, author, date, approvers).")


def readable_to_id(reference: str) -> str:
    return "dec_" + hashlib.sha256(reference.strip().encode("utf-8")).hexdigest()[:32]


def _legacy_line(item: dict, readable: str | None) -> str:
    parts: list[str] = []
    if readable:
        parts.append(f"id={readable}")
    seen: set[str] = set()
    for key in ("status", "proposed_by", "author", "created_at", "date", "decided_by", "decided_at", "approvals"):
        value = item.get(key)
        label = _LEGACY_LABEL[key]
        if value in (None, "", []) or label in seen:
            continue
        if key == "approvals" and isinstance(value, list):
            value = ",".join(str(entry.get("by", entry)) if isinstance(entry, dict) else str(entry) for entry in value)
        seen.add(label)
        parts.append(f"{label}={value}")
    return "legacy: " + "; ".join(parts) if parts else ""


def decision_from_item(item: object, where: str, position: int) -> Decision:
    """One import entry as a proposal-ready Decision (CliError-style ValueError with the valid fields on trouble)."""
    from decigraph.diagnose import describe_validation_error
    prefix = f"{where}: item {position}"
    if not isinstance(item, dict):
        raise ValueError(f"{prefix} is not an object with at least title and summary. Valid fields: "
                         f"{', '.join(VALID_FIELDS)}")
    unknown = sorted(set(item) - set(VALID_FIELDS) - set(LEGACY_FIELDS))
    if unknown:
        raise ValueError(f"{prefix}: unknown field(s) {', '.join(repr(name) for name in unknown)}. Valid fields: "
                         f"{', '.join(VALID_FIELDS)} (ignored legacy fields: {', '.join(LEGACY_FIELDS)}). "
                         "See `decigraph import --help`.")
    data = {key: value for key, value in item.items() if key in VALID_FIELDS}
    readable = None
    given = data.get("id")
    if isinstance(given, str) and not DECISION_ID_PATTERN.fullmatch(given.strip()):
        if not given.strip():
            raise ValueError(f"{prefix}: id is empty; leave it out to get a generated one")
        readable = given.strip()
        data["id"] = readable_to_id(readable)
    legacy = _legacy_line(item, readable)
    if legacy and isinstance(data.get("context", ""), str):
        data["context"] = ((data.get("context") or "").rstrip() + "\n\n" + legacy).strip()
    try:
        return Decision.model_validate(data)
    except ValueError as error:
        reason = describe_validation_error(error) if hasattr(error, "errors") else str(error)
        raise ValueError(f"{prefix}: {reason}. Valid fields: {', '.join(VALID_FIELDS)} "
                         "(see `decigraph import --help`)") from None


def read_batch(source: str | Path) -> list[tuple[str, dict]]:
    """Every raw entry of an import file or folder, with the file it came from."""
    source = Path(source)
    files = sorted(source.rglob("*.json")) if source.is_dir() else [source]
    entries: list[tuple[str, dict]] = []
    for path in files:
        payload = json.loads(path.read_text(encoding="utf-8"))
        for item in payload if isinstance(payload, list) else [payload]:
            if isinstance(item, dict):
                entries.append((str(path), item))
    return entries


def batch_references(source: str | Path) -> tuple[list[str], list[str]]:
    """(decision ids, titles) named by an import batch; a readable id maps to its generated dec_ id."""
    ids: list[str] = []
    titles: list[str] = []
    for _, item in read_batch(source):
        given = item.get("id")
        if isinstance(given, str) and given.strip():
            ids.append(given.strip() if DECISION_ID_PATTERN.fullmatch(given.strip()) else readable_to_id(given))
        elif isinstance(item.get("title"), str):
            titles.append(item["title"].strip())
    return ids, titles
