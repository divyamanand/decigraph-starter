"""Per-project rules for which actor may perform which action."""
from __future__ import annotations

from pathlib import Path
from typing import Annotated

import yaml
from pydantic import Field, StrictBool, StrictInt, ValidationError

from decigraph.schema import StrictModel
from decigraph.service.actors import Actor, ActorKind
from decigraph.service.errors import InvalidConfig, PolicyViolation

CONFIG_FILENAME = "config.yaml"

_OPEN_TO_ALL = frozenset({"propose", "link", "unlink", "comment", "amend", "implement"})
# "rescope" is changing the scope or review date of an accepted decision.
# "unlink_conflict" is removing a conflicts_with link where either decision is accepted.
_HUMAN_ONLY = frozenset({"approve", "reject", "deprecate", "confirm", "rescope", "unlink_conflict"})
_AGENT_IF_ALLOWED = frozenset({"accept", "supersede"})


class DecisionPolicy(StrictModel):
    allow_agent_accept: StrictBool = True
    required_approvals: Annotated[StrictInt, Field(ge=1, le=20)] = 1
    approvers: list[str] = Field(default_factory=list)
    allow_self_approval: StrictBool = True

    @classmethod
    def load(cls, base_dir: Path) -> "DecisionPolicy":
        """Read config.yaml from the .decisions directory; defaults apply if it is missing."""
        path = Path(base_dir) / CONFIG_FILENAME
        if not path.exists():
            return cls()
        try:
            payload = yaml.safe_load(path.read_text(encoding="utf-8"))
            if payload is None:
                return cls()
            if not isinstance(payload, dict):
                raise ValueError("the file must contain key: value settings")
            return cls.model_validate(payload)
        except (yaml.YAMLError, ValidationError, ValueError, OSError) as exc:
            raise InvalidConfig(f"Invalid settings in {path}: {exc}") from exc

    def _listed(self, identifier: str | None) -> bool:
        if not self.approvers:
            return True
        return bool(identifier) and identifier.lower() in {entry.strip().lower() for entry in self.approvers}

    def is_approver(self, actor: Actor) -> bool:
        """May this actor take deciding actions, as far as the approvers list goes?"""
        return self._listed(actor.id if actor.kind == ActorKind.HUMAN.value else actor.on_behalf_of)

    def check(self, action: str, actor: Actor) -> None:
        """Raise PolicyViolation if "actor" may not perform "action"."""
        if action not in _OPEN_TO_ALL | _HUMAN_ONLY | _AGENT_IF_ALLOWED:
            raise ValueError(f"unknown action: {action}")
        if action in _OPEN_TO_ALL:
            return
        verb = {"rescope": "change the scope or review date of",
                "unlink_conflict": "remove a conflicts_with link on"}.get(action, action)
        if actor.kind == ActorKind.HUMAN.value:
            if not self.is_approver(actor):
                raise PolicyViolation(
                    f"{actor.id} is not listed under approvers in {CONFIG_FILENAME}, so cannot {verb} decisions")
            return
        if action in _HUMAN_ONLY:
            raise PolicyViolation(f"Only a human may {verb} an accepted decision; {actor.label()} is an agent"
                                  if action == "rescope" else
                                  f"Only a human may {verb} an accepted decision (conflicts_with links on accepted "
                                  f"decisions are protected); {actor.label()} is an agent"
                                  if action == "unlink_conflict" else
                                  f"Only a human may {action} a decision; {actor.label()} is an agent")
        if not self.allow_agent_accept:
            raise PolicyViolation(f"Agents may not {action} decisions in this project (allow_agent_accept is false)")
        if self.required_approvals > 1:
            raise PolicyViolation(
                f"This project needs {self.required_approvals} human approvals, so an agent cannot {action} a decision")
        if not self.is_approver(actor):
            raise PolicyViolation(
                f"Only the approvers listed in {CONFIG_FILENAME} may {action} decisions, "
                f"and {actor.label()} is not acting for one of them")
