"""Plain-language reasons for record problems: pydantic errors and unreadable files."""
from __future__ import annotations

import json
import re

import yaml
from pydantic import ValidationError

# A real conflict has an opening and a closing marker; a lone "=======" line is just text.
_MARKER = re.compile(r"^(<{7}( |$)|>{7}( |$))", re.MULTILINE)


def has_conflict_markers(text: str) -> bool:
    return _MARKER.search(text.replace("\r\n", "\n")) is not None


def describe_error(error: dict) -> str:
    """One pydantic error as 'field must be ...' (field and constraint named)."""
    where = ".".join(str(part) for part in error.get("loc", ()) if part != "__root__")
    kind, context = error.get("type", ""), error.get("ctx") or {}
    label = where or "value"
    if kind == "string_too_short":
        return f"{label} must be at least {context.get('min_length')} characters"
    if kind == "string_too_long":
        return f"{label} must be at most {context.get('max_length')} characters"
    if kind == "too_short":
        return f"{label} needs at least {context.get('min_length')} item(s)"
    if kind == "too_long":
        return f"{label} can have at most {context.get('max_length')} item(s)"
    if kind == "missing":
        return f"{label} is required"
    if kind == "extra_forbidden":
        return f"{label} is not a recognised field"
    if kind == "greater_than_equal":
        return f"{label} must be at least {context.get('ge')}"
    if kind == "less_than_equal":
        return f"{label} must be at most {context.get('le')}"
    message = str(error.get("msg", "is invalid"))
    message = message.removeprefix("Value error, ")
    return f"{label}: {message}" if where else message


def describe_validation_error(error: ValidationError) -> str:
    """All problems of a pydantic ValidationError, one short sentence each, joined with '; '."""
    return "; ".join(dict.fromkeys(describe_error(item) for item in error.errors())) or "invalid value"


def unreadable_reason(text: str | None, kind: str = "decision") -> str:
    """Why a record file cannot be read. Names merge conflict markers only when they are really there."""
    if text is None:
        return "the file cannot be read"
    if has_conflict_markers(text):
        return "it contains merge conflict markers; resolve them"
    try:
        if kind == "decision":
            from decigraph.repositories.markdown import parse_markdown
            try:
                parse_markdown(text)
            except ValidationError as error:
                return _missing_decider(text) or describe_validation_error(error)
            except yaml.YAMLError as error:
                return "the front matter is not valid YAML: " + _yaml_problem(error)
            return "the file name does not match the decision ID"
        json.loads(text)
        return "the content is not a valid record"
    except ValueError as error:
        return str(error).splitlines()[0] if str(error) else "the content is not a valid record"


def _yaml_problem(error: yaml.YAMLError) -> str:
    """The parse error in one line, with its position when the parser gives one."""
    problem = getattr(error, "problem", None) or " ".join(str(error).split())
    context = getattr(error, "context", None)
    mark = getattr(error, "problem_mark", None)
    where = f" (line {mark.line + 1}, column {mark.column + 1})" if mark is not None else ""
    return (f"{context}: " if context else "") + str(problem) + where


def _missing_decider(text: str) -> str | None:
    content = text.replace("\r\n", "\n")
    if not content.startswith("---\n"):
        return None
    try:
        payload = yaml.safe_load(content[4:].split("\n---\n", 1)[0])
    except yaml.YAMLError:
        return None
    if not isinstance(payload, dict) or payload.get("status") not in ("accepted", "rejected"):
        return None
    gaps = [name for name in ("decided_by", "decided_at") if not payload.get(name)]
    if not gaps:
        return None
    return f"{payload['status']} but missing " + "/".join(gaps)
