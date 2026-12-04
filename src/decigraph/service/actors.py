"""Who is performing an action: a person or an AI agent."""
from __future__ import annotations

from enum import Enum
from typing import Annotated

from pydantic import Field, field_validator

from decigraph.schema import StrictModel


class ActorKind(str, Enum):
    HUMAN = "human"
    AGENT = "agent"


class Actor(StrictModel):
    kind: ActorKind
    id: Annotated[str, Field(min_length=1, max_length=120, pattern=r"^[^\s:]+$")]
    name: Annotated[str, Field(max_length=160)] | None = None
    # For an agent: the person whose session it is acting in.
    on_behalf_of: Annotated[str, Field(max_length=120, pattern=r"^[^\s:]+$")] | None = None

    @field_validator("id", "on_behalf_of", mode="before")
    @classmethod
    def lower_case(cls, value):
        # E-mail addresses identify people; "Asha@x.io" and "asha@x.io" are one person.
        return value.lower() if isinstance(value, str) else value

    def principal(self) -> str:
        """The person this actor counts as for "who is approving whose work".

        A human is itself; an agent is the Git user it acts for. An agent with no
        known Git user has no person behind it, so it is only itself (its label).
        """
        if self.kind == ActorKind.HUMAN.value:
            return self.id
        return self.on_behalf_of or self.label()

    def label(self) -> str:
        """Stable text form stored in records, e.g. ``agent:claude-code``."""
        return f"{self.kind}:{self.id}"

    def display(self) -> str:
        if self.kind == ActorKind.AGENT.value and self.on_behalf_of:
            return f"{self.id} (for {self.on_behalf_of})"
        return self.name or self.id

    @classmethod
    def human(cls, id: str, name: str | None = None) -> "Actor":
        return cls(kind=ActorKind.HUMAN, id=id, name=name or None)

    @classmethod
    def agent(cls, id: str, on_behalf_of: str | None = None) -> "Actor":
        return cls(kind=ActorKind.AGENT, id=id, on_behalf_of=on_behalf_of or None)
