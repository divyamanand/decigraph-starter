"""Per-project rules for which actor may perform which action."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import Field, StrictBool, StrictInt, StrictStr, ValidationError, field_validator

from decigraph import paths as scope_paths
from decigraph.schema import Scope, StrictModel
from decigraph.service.actors import Actor, ActorKind
from decigraph.service.errors import InvalidConfig, PolicyViolation

CONFIG_FILENAME = "config.yaml"


class _StrictLoader(yaml.SafeLoader):
    """SafeLoader that refuses a mapping key written twice (YAML itself lets the last one win silently)."""


def _no_duplicate_keys(loader: yaml.SafeLoader, node: yaml.MappingNode, deep: bool = False):
    seen: set = set()
    for key_node, _ in node.value:
        key = loader.construct_object(key_node, deep=True)
        try:
            if key in seen:
                raise yaml.constructor.ConstructorError(
                    None, None, f"duplicate key {key!r} (a key may appear once; the last one would silently win)",
                    key_node.start_mark)
            seen.add(key)
        except TypeError:
            pass
    return yaml.SafeLoader.construct_mapping(loader, node, deep)


_StrictLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _no_duplicate_keys)


def load_yaml(text: str):
    """yaml.safe_load that raises on duplicate keys (they are a config error, never last-wins)."""
    return yaml.load(text, Loader=_StrictLoader)  # noqa: S506 - a SafeLoader subclass

# GitHub logins: 1-39 letters, digits or single hyphens, not starting or ending with a hyphen.
_GITHUB_LOGIN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+$")

_OPEN_TO_ALL = frozenset({"propose", "link", "unlink", "comment", "amend", "implement"})
# "rescope" is changing the scope or review date of an accepted decision.
# "unlink_conflict" is removing a conflicts_with link where either decision is accepted.
_HUMAN_ONLY = frozenset({"approve", "reject", "deprecate", "confirm", "rescope", "unlink_conflict", "correct"})
_AGENT_IF_ALLOWED = frozenset({"accept", "supersede"})


# Deciding actions that a path_approvers rule governs.
_PATH_GOVERNED = frozenset({"accept", "approve", "reject", "deprecate", "supersede", "confirm", "correct", "unlink_conflict"})


class PathApprovers(StrictModel):
    """Who may decide on decisions whose scope touches "path" (a file, folder or glob)."""
    path: StrictStr
    approvers: list[StrictStr]

    @field_validator("path")
    @classmethod
    def _check_path(cls, value: str) -> str:
        if scope_paths.normalize(value) in ("", "."):
            raise ValueError("path_approvers: path must not be empty")
        if not scope_paths.is_inside_repository(value):
            raise ValueError(f"path_approvers: {value!r} must be a path inside the repository")
        return value

    @field_validator("approvers")
    @classmethod
    def _check_approvers(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("path_approvers: approvers must list at least one e-mail address")
        result: list[str] = []
        for entry in value:
            key = entry.strip().lower()
            if not _EMAIL.match(key):
                raise ValueError(f"path_approvers: {entry!r} is not an e-mail address")
            if key not in result:
                result.append(key)
        return result


def union_scope(first: Scope, second: Scope) -> Scope:
    """A scope covering everything either scope covers (used to judge a re-scoping by both ends)."""
    def merged(a: list[str], b: list[str]) -> list[str]:
        return list(dict.fromkeys([*a, *b]))
    return Scope(paths=merged(first.paths, second.paths), components=merged(first.components, second.components),
                 tags=merged(first.tags, second.tags))


def _touches(rule_path: str, pattern: str) -> bool:
    """Could a decision scoped to "pattern" govern files that the rule's path covers?"""
    return scope_paths.may_overlap(rule_path.lower(), pattern.lower())   # case-insensitive: macOS/Windows checkouts


RETIRE_VOTE = "[retire-vote]"       # note prefix of the comment a person records toward a quorum retirement


class DecisionPolicy(StrictModel):
    allow_agent_accept: StrictBool = True
    required_approvals: Annotated[StrictInt, Field(ge=1, le=20)] = 1
    approvers: list[str] = Field(default_factory=list)
    allow_self_approval: StrictBool = True
    # Count an approval only when the platform confirms it (enforced by the pull-request check).
    verify_approvals: StrictBool = False
    # Candidate-conflict check run by `decigraph review` (see candidates.py): the built-in heuristic, or off.
    candidate_check: Literal["heuristic", "off"] = "heuristic"
    # `decigraph review` fails (error triage_required) when a new or newly accepted decision has an unresolved
    # candidate conflict with an accepted one: link the pair (conflicts_with, supersedes, depends_on, related_to
    # with a note such as "independent: ...") to resolve it.
    required_triage: StrictBool = False
    # Retiring (deprecating) an ACCEPTED decision needs required_approvals distinct people, like accepting it did.
    # Off (default): one approver may deprecate alone and `decigraph review` warns (retired_below_quorum); on: the
    # service collects the people first and review makes a lone retirement an error.
    retire_requires_quorum: StrictBool = False
    # Minutes an event may be dated before the event it follows before that counts as backdating (H31). Colleagues'
    # clocks differ; within this window the finding is info (event_clock_skew), beyond it event_out_of_order /
    # chain_broken stay errors.
    clock_skew_tolerance_minutes: Annotated[StrictInt, Field(ge=0, le=1440)] = 5
    # Seconds a writer waits for the repository write lock (DECIGRAPH_LOCK_TIMEOUT overrides it).
    lock_timeout_seconds: Annotated[float, Field(gt=0, le=3600)] = 60.0
    identities: dict[StrictStr, StrictStr] = Field(default_factory=dict)
    # To decide on a decision whose scope touches a rule's path, the actor must be listed for every such rule.
    path_approvers: list[PathApprovers] = Field(default_factory=list)
    # Component name -> repository paths it lives in, so a decision scoped only by component is judged by the
    # path rules of those paths.
    component_paths: dict[StrictStr, list[StrictStr]] = Field(default_factory=dict)
    # Who may decide on a decision whose scope cannot be placed under any path (tags only, or an unmapped
    # component) while path_approvers are in force. Empty: the actor must be listed for every rule.
    lead_approvers: list[StrictStr] = Field(default_factory=list)

    @field_validator("component_paths")
    @classmethod
    def _check_component_paths(cls, value: dict[str, list[str]]) -> dict[str, list[str]]:
        for component, locations in value.items():
            for location in locations:
                if scope_paths.normalize(location) in ("", ".") or not scope_paths.is_inside_repository(location):
                    raise ValueError(
                        f"component_paths: {location!r} (for {component}) must be a path inside the repository")
        return value

    @field_validator("lead_approvers")
    @classmethod
    def _check_leads(cls, value: list[str]) -> list[str]:
        result: list[str] = []
        for entry in value:
            key = entry.strip().lower()
            if not _EMAIL.match(key):
                raise ValueError(f"lead_approvers: {entry!r} is not an e-mail address")
            if key not in result:
                result.append(key)
        return result

    # Authorship (see authorship.py). The committer e-mail is never trusted; identity is bound to the commit AUTHOR.
    # author_aliases: git author e-mail -> the person (journal identity e-mail) it may speak for, for noreply
    # addresses, second e-mails and rewritten authors. trusted_committers: e-mails (bots) whose commits may carry
    # events of anyone. require_signed_commits: every commit that adds a journal event must have a good signature.
    author_aliases: dict[StrictStr, StrictStr] = Field(default_factory=dict)
    trusted_committers: list[StrictStr] = Field(default_factory=list)
    require_signed_commits: StrictBool = False
    # signing_keys: person e-mail -> the key fingerprints / key ids / signer e-mails whose good signature speaks for
    # that person. With require_signed_commits the signer of a commit must be one of its author's keys
    # (signer_mismatch); a good signature by a person's key also vouches for that person's events in anyone's commit.
    signing_keys: dict[StrictStr, list[StrictStr]] = Field(default_factory=dict)
    # codeowner_teams (H63): CODEOWNERS team entry ('@org/team') -> the GitHub logins of its members. Used when the
    # team's members cannot be read from GitHub (the default Actions token may not), so a team owner of the policy
    # file can still approve onboarding (policy_change_approved) and a team owner of .decisions/ can still count.
    # Read from the BASE branch; adding a member in a pull request needs a CODEOWNER approval like any widening.
    codeowner_teams: dict[StrictStr, list[StrictStr]] = Field(default_factory=dict)

    @field_validator("codeowner_teams", mode="before")
    @classmethod
    def _normalise_teams(cls, value):
        message = "codeowner_teams must map '@org/team' to a list of GitHub logins"
        if not isinstance(value, dict):
            raise ValueError(message)
        result: dict[str, list[str]] = {}
        for team, members in value.items():
            if isinstance(members, str):
                members = [members]
            if not isinstance(team, str) or not isinstance(members, list) or not all(isinstance(m, str) for m in members):
                raise ValueError(message)
            key = team.strip().lower()
            if not re.match(r"^@[\w.-]+/[\w.-]+$", key):
                raise ValueError(f"codeowner_teams: {team!r} must look like '@org/team'")
            logins = []
            for member in members:
                login = member.strip().lstrip("@")
                if not _GITHUB_LOGIN.match(login):
                    raise ValueError(f"codeowner_teams: {member!r} is not a valid GitHub login")
                if login.lower() not in logins:
                    logins.append(login.lower())
            result[key] = logins
        return result

    @field_validator("signing_keys", mode="before")
    @classmethod
    def _normalise_signing_keys(cls, value):
        if not isinstance(value, dict):
            raise ValueError("signing_keys must map person e-mail addresses to lists of key fingerprints or signer e-mails")
        result: dict[str, list[str]] = {}
        for email, keys in value.items():
            if isinstance(keys, str):
                keys = [keys]
            if not isinstance(email, str) or not isinstance(keys, list) or not all(isinstance(k, str) for k in keys):
                raise ValueError("signing_keys must map person e-mail addresses to lists of key fingerprints or signer e-mails")
            person = email.strip().lower()
            if not _EMAIL.match(person):
                raise ValueError(f"signing_keys: {email!r} must be an e-mail address")
            cleaned = [k.strip().lower().replace(" ", "") for k in keys if k.strip()]
            if not cleaned:
                raise ValueError(f"signing_keys: {email!r} lists no keys")
            result[person] = list(dict.fromkeys(cleaned))
        return result

    @field_validator("author_aliases", mode="before")
    @classmethod
    def _normalise_aliases(cls, value):
        if not isinstance(value, dict):
            raise ValueError("author_aliases must map git author e-mail addresses to person e-mail addresses")
        result: dict[str, str] = {}
        for email, person in value.items():
            if not isinstance(email, str) or not isinstance(person, str):
                raise ValueError("author_aliases must map e-mail addresses to e-mail addresses")
            key, person = email.strip().lower(), person.strip().lower()
            if not _EMAIL.match(key) or not _EMAIL.match(person):
                raise ValueError(f"author_aliases: {email!r} -> {person!r} must be e-mail addresses")
            result[key] = person
        return result

    @field_validator("trusted_committers")
    @classmethod
    def _normalise_trusted(cls, value: list[str]) -> list[str]:
        result: list[str] = []
        for entry in value:
            key = entry.strip().lower()
            if not _EMAIL.match(key):
                raise ValueError(f"trusted_committers: {entry!r} is not an e-mail address")
            if key not in result:
                result.append(key)
        return result

    def persons_for(self, email: str | None) -> set[str]:
        """Every person identity a commit author with this e-mail may speak for (itself, its alias, same-login e-mails)."""
        key = (email or "").strip().lower()
        if not key:
            return set()
        found = {key}
        if key in self.author_aliases:
            found.add(self.author_aliases[key])
        login = self.identities.get(key)
        if login:
            found.update(other for other, other_login in self.identities.items() if other_login == login)
        return found

    def is_mapped(self, person: str) -> bool:
        """Is this person known to the identity maps (identities or author_aliases, either side)?"""
        person = person.strip().lower()
        return (person in self.identities or person in self.author_aliases
                or person in self.author_aliases.values())

    def is_alias_mapped(self, person: str) -> bool:
        """Does author_aliases name this person (as an author address or as the person it maps to)?"""
        person = person.strip().lower()
        return person in self.author_aliases or person in self.author_aliases.values()

    def keys_for(self, persons) -> set[str]:
        """Every signing key listed for any of these person e-mails."""
        return {key for person in persons for key in self.signing_keys.get(person, ())}

    def is_trusted_committer(self, email: str | None) -> bool:
        return (email or "").strip().lower() in self.trusted_committers

    @field_validator("candidate_check", mode="before")
    @classmethod
    def _yaml_off(cls, value):
        # YAML 1.1 reads a bare `off` as False.
        return "off" if value is False else value

    @field_validator("path_approvers")
    @classmethod
    def _unique_paths(cls, value: list[PathApprovers]) -> list[PathApprovers]:
        seen: set[str] = set()
        for rule in value:
            key = scope_paths.normalize(rule.path).lower()
            if key in seen:
                raise ValueError(f"path_approvers: {rule.path!r} is listed more than once")
            seen.add(key)
        return value

    @field_validator("identities", mode="before")
    @classmethod
    def _normalise_identities(cls, value):
        if not isinstance(value, dict):
            raise ValueError("identities must map git e-mail addresses to GitHub logins")
        result: dict[str, str] = {}
        for email, login in value.items():
            if not isinstance(email, str) or not isinstance(login, str):
                raise ValueError("identities must map git e-mail addresses to GitHub logins (quote numeric names)")
            key, login = email.strip().lower(), login.strip()
            if not _EMAIL.match(key):
                raise ValueError(f"identities: {email!r} is not an e-mail address")
            if not _GITHUB_LOGIN.match(login):
                raise ValueError(f"identities: {login!r} is not a valid GitHub login")
            if result.get(key, login) != login:
                raise ValueError(f"identities: {key} is mapped to more than one login")
            result[key] = login
        return result

    def github_login(self, email: str | None) -> str | None:
        """The GitHub login mapped to this git e-mail, or None when the e-mail is unmapped."""
        return self.identities.get((email or "").strip().lower())

    def unmapped_emails(self, emails) -> list[str]:
        """The distinct, lowercased e-mails among "emails" that have no GitHub login, sorted."""
        return sorted({e.strip().lower() for e in emails if e and e.strip()} - set(self.identities))

    @classmethod
    def parse(cls, text: str) -> "DecisionPolicy":
        """Settings from the text of a config.yaml; raises InvalidConfig when they cannot be used."""
        try:
            payload = load_yaml(text)
            if payload is None:
                return cls()
            if not isinstance(payload, dict):
                raise ValueError("the file must contain key: value settings")
            return cls.model_validate(payload)
        except (yaml.YAMLError, ValidationError, ValueError) as exc:
            raise InvalidConfig(f"Invalid settings in {CONFIG_FILENAME}: {exc}") from exc

    def _changes(self, new: "DecisionPolicy") -> list[tuple[bool, str]]:
        """(needs_owner_approval, sentence) for each loosening or identity widening that "new" makes.

        needs_owner_approval is True for onboarding-type changes (a wider approvers list or path rule, new
        identities, aliases or trusted committers): they are not a hard weakening when a CODEOWNER of the
        policy file verifiably approved the pull request. The other entries are always a weakening.
        """
        found: list[tuple[bool, str]] = []
        if new.required_approvals < self.required_approvals:
            found.append((False, f"required_approvals lowered from {self.required_approvals} to {new.required_approvals}"))
        old_listed = {entry.strip().lower() for entry in self.approvers}
        new_listed = {entry.strip().lower() for entry in new.approvers}
        if old_listed and not new_listed:
            found.append((False, "approvers emptied, so everyone may decide"))
        elif old_listed and new_listed - old_listed:
            found.append((True, "approvers widened by " + ", ".join(sorted(new_listed - old_listed))))
        if new.clock_skew_tolerance_minutes > self.clock_skew_tolerance_minutes:
            found.append((False, f"clock_skew_tolerance_minutes raised from {self.clock_skew_tolerance_minutes} "
                                 f"to {new.clock_skew_tolerance_minutes}"))
        if new.allow_self_approval and not self.allow_self_approval:
            found.append((False, "allow_self_approval turned on"))
        if new.allow_agent_accept and not self.allow_agent_accept:
            found.append((False, "allow_agent_accept turned on"))
        if self.verify_approvals and not new.verify_approvals:
            found.append((False, "verify_approvals turned off"))
        if self.require_signed_commits and not new.require_signed_commits:
            found.append((False, "require_signed_commits turned off"))
        if self.required_triage and not new.required_triage:
            found.append((False, "required_triage turned off"))
        if self.retire_requires_quorum and not new.retire_requires_quorum:
            found.append((False, "retire_requires_quorum turned off"))
        if self.candidate_check != "off" and new.candidate_check == "off":
            found.append((False, "candidate_check turned off"))
        new_rules = {scope_paths.normalize(rule.path): rule for rule in new.path_approvers}
        for rule in self.path_approvers:
            kept = new_rules.get(scope_paths.normalize(rule.path))
            if kept is None:
                found.append((False, f"path_approvers rule for {rule.path} removed"))
            elif set(kept.approvers) - set(rule.approvers):
                found.append((True, f"path_approvers for {rule.path} widened by "
                              + ", ".join(sorted(set(kept.approvers) - set(rule.approvers)))))
        old_map = {key: {scope_paths.normalize(x) for x in places} for key, places in self.component_paths.items()}
        new_map = {key: {scope_paths.normalize(x) for x in places} for key, places in new.component_paths.items()}
        for key, places in old_map.items():
            if key not in new_map:
                found.append((False, f"component_paths entry for {key} removed"))
            elif new_map[key] != places:
                found.append((False, f"component_paths for {key} changed"))
        for person, keys in self.signing_keys.items():
            kept = new.signing_keys.get(person)
            if kept is None:
                found.append((False, f"signing_keys for {person} removed"))
            elif set(keys) - set(kept):
                found.append((False, f"signing_keys for {person} lost " + ", ".join(sorted(set(keys) - set(kept)))))
        if self.lead_approvers:
            if not new.lead_approvers:
                found.append((False, "lead_approvers emptied"))
            elif set(new.lead_approvers) - set(self.lead_approvers):
                found.append((True, "lead_approvers widened by "
                              + ", ".join(sorted(set(new.lead_approvers) - set(self.lead_approvers)))))
        return found

    @property
    def clock_skew(self) -> "timedelta":
        from datetime import timedelta
        return timedelta(minutes=self.clock_skew_tolerance_minutes)

    def config_warnings(self) -> list[str]:
        """Settings that are legal but weaken the rules in a way people tend to miss."""
        return [text for code, text in self.diagnostics() if code == "approvers_empty"]

    def diagnostics(self) -> list[tuple[str, str]]:
        """(finding code, text) for settings that are legal but will fail at the first approval, or weaken the rules."""
        found: list[tuple[str, str]] = []
        if not self.approvers and self.required_approvals > 1:
            found.append(("approvers_empty",
                f"approvers is empty but required_approvals is {self.required_approvals}: anyone can approve, so one "
                "person using two e-mail addresses satisfies the quorum. List the approvers (and set "
                "verify_approvals with identities)."))
        listed = {entry.strip().lower() for entry in self.approvers}
        if listed:
            for rule in self.path_approvers:
                outside = sorted({entry.strip().lower() for entry in rule.approvers} - listed)
                if outside:
                    found.append(("path_approver_not_listed",
                        f"the path_approvers rule for {rule.path} lists {', '.join(outside)}, who "
                        f"{'is' if len(outside) == 1 else 'are'} not in approvers, so "
                        "they can never approve (a person must be in approvers AND in the rule). Add them to "
                        "approvers, or remove them from the rule."))
        if self.verify_approvals:
            mapped = {key.strip().lower() for key in self.identities}
            missing = sorted(listed - mapped)
            if missing:
                found.append(("approver_without_identity",
                    f"verify_approvals is on but {', '.join(missing)} {'has' if len(missing) == 1 else 'have'} no GitHub "
                    "login under identities, so an approval by them can never be verified (it fails as identity_unmapped "
                    "at the first approval). Add identities: {<e-mail>: <github-login>} in .decisions/config.yaml."))
        return found

    def weakened_by(self, new: "DecisionPolicy") -> list[str]:
        """What "new" loosens compared with this policy, one sentence per setting."""
        return [text for _, text in self._changes(new)]

    def hard_weakenings(self, new: "DecisionPolicy") -> list[str]:
        """Loosenings that no owner approval excuses."""
        return [text for onboarding, text in self._changes(new) if not onboarding]

    def onboarding_changes(self, new: "DecisionPolicy") -> list[str]:
        """Widenings that a verified owner approval turns into a normal, reviewed change: more approvers, more identities."""
        found = [text for onboarding, text in self._changes(new) if onboarding]
        for attribute in ("identities", "author_aliases"):
            old_map, new_map = getattr(self, attribute), getattr(new, attribute)
            added = sorted(key for key, value in new_map.items() if old_map.get(key) != value)
            if added:
                found.append(f"{attribute} added or changed for " + ", ".join(added))
        for person, keys in new.signing_keys.items():
            added_keys = sorted(set(keys) - set(self.signing_keys.get(person, ())))
            if added_keys:
                found.append(f"signing_keys for {person} widened by " + ", ".join(added_keys))
        for team, members in new.codeowner_teams.items():
            added_members = sorted(set(members) - set(self.codeowner_teams.get(team, ())))
            if added_members:
                found.append(f"codeowner_teams for {team} widened by " + ", ".join(added_members))
        added_trusted = sorted(set(new.trusted_committers) - set(self.trusted_committers))
        if added_trusted:
            found.append("trusted_committers widened by " + ", ".join(added_trusted))
        return found

    def strengthening_only(self, new: "DecisionPolicy") -> bool:
        """True when "new" differs only by tightening rules (nothing loosened, no identity or alias changes)."""
        if self._changes(new) or self.onboarding_changes(new):
            return False
        return True

    @classmethod
    def load(cls, base_dir: Path) -> "DecisionPolicy":
        """Read config.yaml from the .decisions directory; defaults apply if it is missing."""
        path = Path(base_dir) / CONFIG_FILENAME
        if not path.exists():
            return cls()
        try:
            payload = load_yaml(path.read_text(encoding="utf-8"))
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
                "unlink_conflict": "remove a conflicts_with link on",
                "correct": "correct the wording of"}.get(action, action)
        if actor.kind == ActorKind.HUMAN.value:
            if not self.is_approver(actor):
                raise PolicyViolation(
                    f"{actor.id} is not listed under approvers in {CONFIG_FILENAME}, so cannot {verb} decisions"
                    + (f". Fix: ask one of the approvers to run it, or add {actor.id} to approvers in an onboarding "
                       "pull request that a CODEOWNER approves (docs/pm-guide.md, 'When approvals are stuck')"
                       if action == "correct" else ""))
            return
        if action in _HUMAN_ONLY:
            raise PolicyViolation(f"Only a human may {verb} an accepted decision; {actor.label()} is an agent"
                                  if action == "rescope" else
                                  f"Only a human may {verb} an accepted decision (conflicts_with links on accepted "
                                  f"decisions are protected); {actor.label()} is an agent"
                                  if action == "unlink_conflict" else
                                  f"Only a human may {action} a decision; {actor.label()} is an agent"
                                  + (". Fix: ask a person listed under approvers to run `decigraph correct`"
                                     if action == "correct" else ""))
        if not self.allow_agent_accept:
            raise PolicyViolation(f"Agents may not {action} decisions in this project (allow_agent_accept is false)")
        if self.required_approvals > 1:
            raise PolicyViolation(
                f"This project needs {self.required_approvals} human approvals, so an agent cannot {action} a decision")
        if not self.is_approver(actor):
            raise PolicyViolation(
                f"Only the approvers listed in {CONFIG_FILENAME} may {action} decisions, "
                f"and {actor.label()} is not acting for one of them")

    def _mapped(self, component: str) -> list[str]:
        """The paths a component lives in; component names match regardless of letter case."""
        found = self.component_paths.get(component)
        if found is None:
            wanted = component.lower()
            found = next((places for name, places in self.component_paths.items() if name.lower() == wanted), None)
        return list(found or [])

    def _placed(self, scope: Scope) -> list[str]:
        """The repository paths a scope can be placed at (its own paths plus those of its mapped components)."""
        locations = list(scope.paths)
        for component in scope.components:
            locations.extend(self._mapped(component))
        return locations

    def required_lists(self, scope: Scope) -> list[tuple[str, list[str]]]:
        """(label, approvers) pairs the actor must appear in to decide on "scope"; empty when no path rule applies."""
        if not self.path_approvers:
            return []
        locations = list(scope.paths)
        unplaced = False
        for component in scope.components:
            mapped = self._mapped(component)
            if mapped:
                locations.extend(mapped)
            else:
                unplaced = True
        if not scope.paths and not scope.components and scope.tags:
            unplaced = True
        found = [(rule.path, rule.approvers) for rule in self.path_approvers
                 if any(_touches(rule.path, place) for place in locations)]
        if unplaced:
            if self.lead_approvers:
                found.append(("lead_approvers", self.lead_approvers))
            else:
                found.extend((rule.path, rule.approvers) for rule in self.path_approvers
                             if (rule.path, rule.approvers) not in found)
        return found

    def check_scope(self, action: str, actor: Actor, scope: Scope) -> None:
        """Raise PolicyViolation unless "actor" is listed for every path rule the scope reaches.

        Paths are normalised and matched as patterns; a component-only scope goes through component_paths;
        a scope that cannot be placed (tags only, unmapped component) needs lead_approvers.
        """
        if action not in _PATH_GOVERNED | {"rescope"}:
            return
        identifier = (actor.id if actor.kind == ActorKind.HUMAN.value else actor.on_behalf_of or "").lower()
        for label, entries in self.required_lists(scope):
            if identifier not in entries:
                who = identifier or actor.label()
                if label == "lead_approvers":
                    raise PolicyViolation(
                        f"{who} is not one of the lead_approvers in {CONFIG_FILENAME} (path_approvers are in force), and this decision's scope "
                        f"cannot be placed under any path (tags only, or a component missing from component_paths), "
                        f"so only the lead approvers may {action} it. Fix: map the component under component_paths, "
                        f"scope the decision to a path, or add {who} to lead_approvers in an onboarding pull "
                        "request that a CODEOWNER approves (docs/pm-guide.md, 'When approvals are stuck')")
                unmapped = [c for c in scope.components if not self._mapped(c)]
                if unmapped and not any(_touches(label, place) for place in self._placed(scope)):
                    # The rule is on the list only because the scope cannot be placed, not because it touches it.
                    raise PolicyViolation(
                        f"{who} is not an approver for the path_approvers rule '{label}' in {CONFIG_FILENAME}. "
                        f"This decision's scope names component(s) {', '.join(unmapped)} that are missing from "
                        f"component_paths, so it cannot be placed under a path and every path rule applies (no "
                        f"lead_approvers are set). Fix: map the component under component_paths, scope the decision to "
                        f"a path, set lead_approvers, or add {who} to that rule's approvers in an onboarding pull "
                        "request that a CODEOWNER approves (docs/pm-guide.md, 'When approvals are stuck')")
                blocking = [other for other, others in self.required_lists(scope)
                            if other != "lead_approvers" and identifier not in others]
                if not scope.paths and not scope.components and scope.tags:
                    names = ", ".join(f"'{other}'" for other in blocking)
                    raise PolicyViolation(
                        f"{who} cannot {action} this decision: it has no path or component (tags only), so it cannot be "
                        f"placed under any path_approvers rule and the rule is 'one of the lead_approvers, or, when "
                        f"lead_approvers is not set, a person listed in every path_approvers rule' in {CONFIG_FILENAME}"
                        f" ({who} is missing from {names}). Fix: ask one of the lead_approvers (set lead_approvers "
                        "first if there are none), scope the decision to a path, or add "
                        f"{who} in an onboarding pull request that a CODEOWNER approves "
                        "(docs/pm-guide.md, 'When approvals are stuck')")
                if len(blocking) > 1 or len(self.required_lists(scope)) > 1:
                    names = ", ".join(f"'{other}'" for other in blocking)
                    lead = (f"one of the lead_approvers ({', '.join(self.lead_approvers)})" if self.lead_approvers
                            else "a lead approver (set lead_approvers in config.yaml first)")
                    raise PolicyViolation(
                        f"{who} is not an approver for the path_approvers rule(s) {names} in {CONFIG_FILENAME}, so "
                        f"cannot {action} a decision whose scope touches {', '.join(blocking)}. This decision cuts "
                        f"across several rules and the person deciding must be listed for every one of them. Fix: "
                        f"ask someone listed for all of them, or, if it is a cross-cutting decision, scope it by tag "
                        f"only (no --path, no component) so that {lead} can decide it, or add {who} to the rules' "
                        "approvers in an onboarding pull request that a CODEOWNER approves "
                        "(docs/pm-guide.md, 'When approvals are stuck')")
                raise PolicyViolation(
                    f"{who} is not an approver for the path_approvers rule '{label}' in {CONFIG_FILENAME}, so cannot "
                    f"{action} a decision whose scope touches {label}. Fix: ask one of its approvers to do it, or "
                    f"add {who} to that rule's approvers in an onboarding pull request that a CODEOWNER approves "
                    "(docs/pm-guide.md, 'When approvals are stuck')")

    def check_paths(self, action: str, actor: Actor, decision_paths: list[str]) -> None:
        """Raise PolicyViolation unless "actor" is listed for every path_approvers rule the paths touch."""
        self.check_scope(action, actor, Scope(paths=list(decision_paths)))
