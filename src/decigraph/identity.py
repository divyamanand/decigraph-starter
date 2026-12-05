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
    configured_email = read("user.email")
    if name_env is None and from_env and (configured_email or "").lower() != from_env.lower():
        return from_env, None           # the e-mail is someone else's: never pair it with the local user.name
    return from_env or configured_email, name_env or read("user.name")


def detect_agent(env: Mapping[str, str]) -> str | None:
    explicit = env.get("DECIGRAPH_AGENT", "").strip()
    if explicit:
        return explicit
    for variable, agent_id in _AGENT_MARKERS:
        if env.get(variable):
            return agent_id
    return None


ENV_ACTOR_MARK = "[env-actor]"


def env_actor_override(actor: Actor, env: Mapping[str, str] | None = None) -> bool:
    """True when DECIGRAPH_ACTOR names ``actor`` while an agent marker is present in the environment.

    That is the shape of an agent shell speaking as a person. Stripping the markers defeats it; it is a tripwire.
    """
    env = os.environ if env is None else env
    explicit = env.get("DECIGRAPH_ACTOR", "").strip()
    if not explicit or detect_agent(env) is None:
        return False
    kind, _, identifier = explicit.partition(":")
    return kind == "human" and bool(identifier) and actor.kind == "human" and actor.id == identifier.lower()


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


def explain_actor(actor: Actor, env: Mapping[str, str] | None = None, *, agent_id: str | None = None) -> str:
    """Why ``current_actor`` returned this actor, and how to run as a person (``decigraph whoami``)."""
    env = os.environ if env is None else env
    explicit = env.get("DECIGRAPH_ACTOR", "").strip()
    if explicit:
        return (f"Set by the DECIGRAPH_ACTOR environment variable ({explicit}); unset it to use your Git identity. "
                "Any process can set it, so only signed commits and `verify_approvals` make it count.")
    if actor.kind == "agent":
        names = [name for name, _ in _AGENT_MARKERS if env.get(name)]
        if agent_id:
            source = f"--as-agent {agent_id} was given"
        elif env.get("DECIGRAPH_AGENT", "").strip():
            source = "DECIGRAPH_AGENT is set in this shell"
        else:
            source = f"{names[0] if names else 'an agent variable'} is set in this shell (coding agents set it in the shells they start)"
        unset = " ".join(f"-u {name}" for name in (names or ["CLAUDECODE"]))
        return (f"Why agent: {source}, so decigraph treats you as an AI agent acting for "
                f"{actor.on_behalf_of or 'your Git user'}. An agent can propose and comment; accept, approve, reject "
                "and deprecate are for people.\n"
                f"To act as a person, run the command yourself in a normal terminal, or: env {unset} decigraph ...\n"
                "(In CI or a script, DECIGRAPH_ACTOR=human:<your e-mail> works too, but any process can set it: "
                "commit authorship, signed commits and `verify_approvals` are what make an approval count.)")
    return ("Why a person: no agent variable is set, so decigraph uses your Git identity "
            "(`git config user.email`; change it with git config user.email you@example.com).")
