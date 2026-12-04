"""Working out who is running a command: a person (from Git) or an AI agent."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Mapping

from decigraph.service.actors import Actor
from decigraph.service.errors import IdentityError

# Environment variables that coding agents set in the shells they start.
_AGENT_MARKERS = (("CLAUDECODE", "claude-code"), ("CURSOR_AGENT", "cursor"))


def git_identity(root: str | Path, env: Mapping[str, str] | None = None) -> tuple[str | None, str | None]:
    """(email, name) the way git picks an author: GIT_AUTHOR_*, then GIT_COMMITTER_*, then configuration.

    Either may be None.
    """
    env = os.environ if env is None else env
    from_env = (env.get("GIT_AUTHOR_EMAIL") or env.get("GIT_COMMITTER_EMAIL") or "").strip() or None
    name_env = (env.get("GIT_AUTHOR_NAME") or env.get("GIT_COMMITTER_NAME") or "").strip() or None

    def read(key: str) -> str | None:
        try:
            done = subprocess.run(["git", "-C", str(root), "config", key], capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            return None
        value = done.stdout.strip()
        return value if done.returncode == 0 and value else None
    return from_env or read("user.email"), name_env or read("user.name")


def detect_agent(env: Mapping[str, str]) -> str | None:
    explicit = env.get("DECIGRAPH_AGENT", "").strip()
    if explicit:
        return explicit
    for variable, agent_id in _AGENT_MARKERS:
        if env.get(variable):
            return agent_id
    return None


def current_actor(root: str | Path, env: Mapping[str, str] | None = None, *, agent_id: str | None = None) -> Actor:
    """The actor for a command run in ``root``.

    Inside an agent's shell the actor is that agent, acting for the Git user, so
    human-only actions stay with people. ``DECIGRAPH_ACTOR=kind:id`` overrides this
    for CI and scripts.
    """
    env = os.environ if env is None else env
    explicit = env.get("DECIGRAPH_ACTOR", "").strip()
    email, name = git_identity(root, env)
    if explicit:
        kind, _, identifier = explicit.partition(":")
        if kind == "human" and identifier:
            return Actor.human(identifier, name=env.get("DECIGRAPH_ACTOR_NAME") or None)
        if kind == "agent" and identifier:
            return Actor.agent(identifier, on_behalf_of=email)
        raise IdentityError("DECIGRAPH_ACTOR must look like human:<id> or agent:<id>")
    agent = agent_id or detect_agent(env)
    if agent:
        return Actor.agent(agent, on_behalf_of=email)
    if not email:
        raise IdentityError(
            "Cannot tell who you are. Set your Git identity first: "
            'git config user.email "you@example.com" && git config user.name "Your Name"')
    return Actor.human(email, name=name)
