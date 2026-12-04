"""Errors raised by the Decision Service."""
from __future__ import annotations

from pathlib import Path

from decigraph.graph.validation import ValidationIssue


class ServiceError(Exception):
    """Base exception for Decision Service operations."""


class NotFound(ServiceError):
    """A decision or edge the action refers to does not exist."""


class PolicyViolation(ServiceError):
    """The actor is not allowed to perform this action."""


class InvalidAction(ServiceError):
    """The action makes no sense for the record's current state or the given input."""


class InvalidConfig(ServiceError):
    """The project's .decisions/config.yaml cannot be used."""


class GraphRuleViolation(ServiceError):
    """The action would add a new graph validation error; nothing was written."""

    def __init__(self, message: str, issues: list[ValidationIssue]) -> None:
        super().__init__(message)
        self.issues = list(issues)


class RepositoryBusy(ServiceError):
    """Another process is writing to this decision repository (the retry contract).

    Raised only after the writer waited its whole turn (``DECIGRAPH_LOCK_TIMEOUT``, default 60s) in the fair
    write queue. Nothing was written, so retrying the identical command or tool call is always safe. The message
    starts with ``repository_busy:``; the CLI exits 75 (EX_TEMPFAIL) and its ``--json`` error carries
    ``"code": "repository_busy"`` and ``"retryable": true``; MCP tools report the same message text.
    """

    code = "repository_busy"
    retryable = True


class IdentityError(ServiceError):
    """The person running the command cannot be identified."""


class RepositoryUnreadable(ServiceError):
    """One or more record files cannot be parsed; they must be fixed first."""

    def __init__(self, paths: list[Path], reasons: dict[Path, str] | None = None) -> None:
        self.paths = list(paths)
        self.reasons = dict(reasons or {})
        super().__init__("Cannot read: " + ", ".join(
            f"{path} ({self.reasons[path]})" if path in self.reasons else str(path) for path in self.paths))
