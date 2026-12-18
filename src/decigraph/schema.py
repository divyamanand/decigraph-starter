"""Canonical DeciGraph decision schema (v1.4).

Decision records are nodes. Relationships are stored separately as edge records
under ``.decisions/graph/edges``.
"""
from __future__ import annotations

import re
import uuid
from datetime import date, datetime, timezone
from enum import Enum
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from decigraph import paths as _scope_paths
from decigraph.formal_model import DecisionFormalization

SCHEMA_VERSION = "1.5"
# Older versions that can still be read; they are upgraded to SCHEMA_VERSION in memory.
READABLE_SCHEMA_VERSIONS = frozenset({"1.1", "1.2", "1.3", "1.4", "1.5"})


def version_tuple(value: object) -> tuple[int, ...] | None:
    """"1.4" -> (1, 4); None when the value is not a dotted number."""
    if not isinstance(value, str) or not re.fullmatch(r"\d+(\.\d+)*", value.strip()):
        return None
    return tuple(int(part) for part in value.strip().split("."))


def is_newer_schema(value: object) -> bool:
    """True for a well-formed version above SCHEMA_VERSION, i.e. written by a newer decigraph."""
    found = version_tuple(value)
    return found is not None and found > version_tuple(SCHEMA_VERSION)


DECISION_ID_PATTERN = re.compile(r"^dec_[0-9a-f]{32}$")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class StrictModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        validate_assignment=True,
        str_strip_whitespace=True,
        use_enum_values=True,
    )


class DecisionStatus(str, Enum):
    PROPOSED = "proposed"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    DEPRECATED = "deprecated"
    SUPERSEDED = "superseded"


class ImplementationStatus(str, Enum):
    NOT_STARTED = "not_started"
    IN_PROGRESS = "in_progress"
    IMPLEMENTED = "implemented"
    BLOCKED = "blocked"


class SourceKind(str, Enum):
    MANUAL = "manual"
    CODING_CONVERSATION = "coding_conversation"
    AGENT_SESSION = "agent_session"
    PULL_REQUEST = "pull_request"
    COMMIT = "commit"
    ISSUE = "issue"
    DOCUMENT = "document"


class Alternative(StrictModel):
    name: Annotated[str, Field(min_length=1, max_length=160)]
    description: str = ""
    rejected_reason: str = ""


class Scope(StrictModel):
    repository: str | None = None
    components: list[str] = Field(default_factory=list)
    paths: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)

    @field_validator("components", "paths", "tags")
    @classmethod
    def clean_unique_strings(cls, values: list[str]) -> list[str]:
        cleaned = [value.strip() for value in values if value and value.strip()]
        return list(dict.fromkeys(cleaned))

    @field_validator("paths")
    @classmethod
    def stay_inside_repository(cls, values: list[str]) -> list[str]:
        for value in values:
            if not _scope_paths.is_inside_repository(value):
                raise ValueError(f"scope path {value!r} must be relative to the repository and must not contain '..'")
        return values


class SourceReference(StrictModel):
    kind: SourceKind
    external_id: str | None = None
    title: str | None = None
    url: str | None = None
    excerpt: str | None = None


class Implementation(StrictModel):
    status: ImplementationStatus = ImplementationStatus.NOT_STARTED
    pull_requests: list[str] = Field(default_factory=list)
    commits: list[str] = Field(default_factory=list)
    notes: str = ""

    @field_validator("pull_requests", "commits")
    @classmethod
    def clean_unique_references(cls, values: list[str]) -> list[str]:
        cleaned = [value.strip() for value in values if value and value.strip()]
        return list(dict.fromkeys(cleaned))


class ApprovalMode(str, Enum):
    HUMAN = "human"
    AGENT = "agent"


class Approval(StrictModel):
    """Who accepted or rejected a decision, and whether a human has confirmed an agent's call."""

    mode: ApprovalMode
    confirmed_by: str | None = None
    confirmed_at: datetime | None = None

    @model_validator(mode="after")
    def validate_confirmation(self) -> Self:
        if (self.confirmed_by is None) != (self.confirmed_at is None):
            raise ValueError("confirmed_by and confirmed_at must be set together")
        if self.mode == ApprovalMode.HUMAN.value and self.confirmed_by is not None:
            raise ValueError("only agent approvals can be confirmed")
        if self.confirmed_at is not None and self.confirmed_at.tzinfo is None:
            raise ValueError("confirmed_at must include a timezone")
        return self


class Signoff(StrictModel):
    """One person's approval of a proposed decision."""

    by: Annotated[str, Field(min_length=1)]
    name: str | None = None
    at: datetime
    note: str = ""
    # sha256 of the decision text this person approved (Decision.text_digest()). None on older records.
    content_hash: str | None = None

    @field_validator("at")
    @classmethod
    def require_timezone_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("at must include a timezone")
        return value


class Decision(StrictModel):
    schema_version: str = SCHEMA_VERSION
    id: str = Field(default_factory=lambda: f"dec_{uuid.uuid4().hex}")
    revision: int = Field(default=1, ge=1)
    title: Annotated[str, Field(min_length=3, max_length=240)]
    status: DecisionStatus = DecisionStatus.PROPOSED
    summary: Annotated[str, Field(min_length=1, max_length=2_000)]
    context: str = ""
    rationale: str = ""
    alternatives: list[Alternative] = Field(default_factory=list)
    consequences: list[str] = Field(default_factory=list)
    formalization: DecisionFormalization | None = None
    scope: Scope = Field(default_factory=Scope)
    proposed_by: str | None = None
    # The principal of the proposer (a person's id, or the Git user an agent acted for).
    proposed_for: str | None = None
    decided_by: str | None = None
    decided_at: datetime | None = None
    approval: Approval | None = None
    approvals: list[Signoff] = Field(default_factory=list)
    review_by: date | None = None
    sources: list[SourceReference] = Field(default_factory=list)
    implementation: Implementation = Field(default_factory=Implementation)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    def text_fields(self) -> dict:
        """What was decided: the fields a person reads and approves. Never changes once accepted."""
        data = {"title": self.title, "summary": self.summary, "context": self.context,
                "rationale": self.rationale,
                "alternatives": [alt.model_dump(mode="json") for alt in self.alternatives],
                "consequences": list(self.consequences)}
        if self.formalization is not None:
            data["formalization"] = self.formalization.canonical_content()
        return data

    def text_digest(self) -> str:
        """'sha256:<hex>' of the text fields; approvals are bound to it."""
        import hashlib
        import json
        data = json.dumps(self.text_fields(), sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        return "sha256:" + hashlib.sha256(data.encode("utf-8")).hexdigest()

    @field_validator("id")
    @classmethod
    def validate_id(cls, value: str) -> str:
        if not DECISION_ID_PATTERN.fullmatch(value):
            raise ValueError("id must match dec_<32 lowercase hexadecimal characters>")
        return value

    @field_validator("schema_version")
    @classmethod
    def validate_schema_version(cls, value: str) -> str:
        if value not in READABLE_SCHEMA_VERSIONS:
            raise ValueError(f"unsupported schema_version {value!r}; expected {SCHEMA_VERSION!r}")
        return SCHEMA_VERSION

    @field_validator("decided_at", "created_at", "updated_at")
    @classmethod
    def require_timezone_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("timestamps must include a timezone")
        return value

    @field_validator("consequences")
    @classmethod
    def clean_consequences(cls, values: list[str]) -> list[str]:
        return [value.strip() for value in values if value and value.strip()]

    @model_validator(mode="after")
    def validate_decision_state(self) -> Self:
        if self.status in (DecisionStatus.ACCEPTED, DecisionStatus.REJECTED):
            if not self.decided_by:
                raise ValueError(f"decided_by is required when status is {self.status}")
            if self.decided_at is None:
                raise ValueError(f"decided_at is required when status is {self.status}")
        if self.updated_at < self.created_at:
            raise ValueError("updated_at cannot be earlier than created_at")
        signers = [signoff.by.lower() for signoff in self.approvals]
        if len(signers) != len(set(signers)):
            raise ValueError("a person can approve a decision only once")
        return self

    @property
    def short_id(self) -> str:
        return self.id[:12]

    def to_frontmatter(self) -> dict:
        data = self.model_dump(mode="json")
        if self.formalization is None:
            data.pop("formalization", None)
        else:
            data["formalization"] = self.formalization.canonical_content()
        return data


class DecisionQuery(StrictModel):
    statuses: set[DecisionStatus] | None = None
    tags: list[str] = Field(default_factory=list)
    component: str | None = None
    path: str | None = None
    limit: int = Field(default=100, ge=1, le=1_000_000)

    @field_validator("tags")
    @classmethod
    def normalize_tags(cls, values: list[str]) -> list[str]:
        return list(dict.fromkeys(value.strip() for value in values if value.strip()))
