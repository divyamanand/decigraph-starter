"""DecisionService: checked, all-or-nothing, journaled actions on the decision graph."""
from __future__ import annotations

import dataclasses
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Iterable

from pydantic import ValidationError

from decigraph import gitio, importer, index_cache, meta_index, overlap, path_index, paths as scope_paths
from decigraph.diagnose import describe_validation_error, unreadable_reason
from decigraph.integrity import content_hash
from decigraph.graph.builder import GraphBuilder
from decigraph.graph.engine import incident_records, record_projections
from decigraph.graph.impact import ImpactReport, Operation, analyze_impact
from decigraph.graph.models import Edge
from decigraph.graph.relationships import RelationType, relationship_spec
from decigraph.graph.repository import JSONEdgeRepository, serialize_edge
from decigraph.graph.validation import GraphValidator, ValidationIssue, ValidationReport
from decigraph.repositories.errors import DecisionAlreadyExists, RepositoryError, RevisionConflict, SchemaTooNew
from decigraph.repositories.filesystem import MarkdownDecisionRepository
from decigraph.repositories.markdown import render_markdown
from decigraph.schema import DECISION_ID_PATTERN, SCHEMA_VERSION, Decision, DecisionQuery, Scope, utc_now
from decigraph.service.actors import Actor, ActorKind
from decigraph.service.errors import (
    GraphRuleViolation, InvalidAction, NotFound, PolicyViolation, RepositoryUnreadable,
)
from decigraph.service.lazy_graph import LazyGraph
from decigraph.service.journal import JournalEvent, JournalRepository, RecordChange, VoteBinding, serialize_event
from decigraph.service.lock import ActionLock
from decigraph.service.policy import RETIRE_VOTE, DecisionPolicy, union_scope
from decigraph.service.results import (
    ActionResult, ApplicableDecision, BulkSignOff, Participant, RelatedDecision, SkippedDecision,
)
from decigraph.service.unit_of_work import UnitOfWork

GraphState = tuple[list[Decision], list[Edge]]

_ID_PREFIX = re.compile(r"^(?:dec_)?([0-9a-f]{4,32})$")
_SHORT_PREFIX = re.compile(r"^(?:dec_)?([0-9a-f]{1,3})$")


def _prefix_problem(reference: str, matches: list) -> str:
    shown = ", ".join(sorted(decision.short_id for decision in matches)[:5])
    more = f" and {len(matches) - 5} more" if len(matches) > 5 else ""
    return (f"id prefix too short (need 4+ characters after dec_) or ambiguous: "
            f"{reference!r} matches {len(matches)} decisions: {shown}{more}")


def alias_matches(decisions: Iterable, reference: str) -> list:
    """Decisions a readable id such as ``ADR-7`` / ``adr-0007`` names (H50): the id an import generated from any
    spelling of it, or an ``id:ADR-0007`` tag. Case and leading zeros are ignored."""
    key = importer.readable_key(reference)
    if key is None:
        return []
    wanted = importer.alias_candidates(key)
    found = []
    for decision in decisions:
        scope = getattr(decision, "scope", None)
        if decision.id in wanted or (scope is not None and any(importer.tag_alias_key(tag) == key for tag in scope.tags)):
            found.append(decision)
    return found


def _alias_problem(reference: str, matches: list) -> str:
    def label(item) -> str:
        return (importer.alias_of(item) if getattr(item, "scope", None) is not None else None) or item.id[:12]
    shown = ", ".join(f"{label(item)} ({item.id[:12]})" for item in matches[:5])
    return (f"{reference!r} is ambiguous: it matches {len(matches)} decisions ({shown}). "
            "Use the dec_ id (see `decigraph list`)")


_WORD = re.compile(r"[a-z0-9]+")
_STOP_WORDS = frozenset(
    "a an and are as at be by for from how in is it of on or that the this to was we what when which who why with".split())
# Fields a proposal may still change, and the subset that stays editable once accepted.
_AMENDABLE = frozenset({"title", "summary", "context", "rationale", "alternatives", "consequences",
                        "scope", "review_by", "sources", "formalization"})
_AMENDABLE_WHEN_ACCEPTED = frozenset({"scope", "review_by"})
_ROLE_BY_ACTION = {
    "propose": "proposer", "approve": "approver", "accept": "approver", "reject": "rejecter",
    "confirm": "confirmer", "supersede": "decider", "deprecate": "retirer", "comment": "commenter",
    "amend": "editor", "correct": "corrector", "implement": "implementer", "link": "linker", "unlink": "linker",
}


def _issue_key(issue: ValidationIssue) -> tuple:
    return (issue.code, issue.decision_ids, issue.edge_id)


def _words(text: str) -> list[str]:
    return _WORD.findall(text.lower())


class DecisionService:
    """Every caller (CLI, MCP server, editor, CI) goes through this class, never the repositories."""

    def __init__(self, repository_root: str | Path, *, directory_name: str = ".decisions",
                 clock: Callable[[], datetime] = utc_now) -> None:
        self.repository_root = Path(repository_root).expanduser().resolve()
        self.base_dir = self.repository_root / directory_name
        self.decisions = MarkdownDecisionRepository(self.repository_root, directory_name)
        self.edges = JSONEdgeRepository(self.repository_root, directory_name)
        self.journal = JournalRepository(self.base_dir)
        self._builder = GraphBuilder(self.repository_root, self.decisions, self.edges, directory_name=directory_name)
        self._validator = GraphValidator()
        self._clock = clock
        self._lock = ActionLock(self.base_dir)
        self._policy = DecisionPolicy()

    # ------------------------------------------------------------------ lifecycle

    def _check_scope_case(self, scopes: Iterable[Scope]) -> None:
        """Refuse a scope path that differs only in letter case from a tracked path (H45).

        On a case-insensitive checkout ``Services/Billing`` and ``services/billing`` are one folder, but the
        decision's patterns and the path_approvers rules compare text; a case variant would escape both.
        """
        wanted = [scope_paths.normalize(path) for scope in scopes for path in scope.paths]
        wanted = [path for path in wanted if path and not scope_paths.is_glob(path) and path != "."]
        if not wanted:
            return
        try:
            listing = gitio.run(self.repository_root, "ls-files", "-z")
        except gitio.GitError:
            return
        known: dict[str, set[str]] = {}
        for tracked in filter(None, listing.split("\0")):
            parts = tracked.split("/")
            for end in range(1, len(parts) + 1):
                prefix = "/".join(parts[:end])
                known.setdefault(prefix.lower(), set()).add(prefix)
        for path in wanted:
            parts = path.split("/")
            mismatch = False
            fixed: list[str] = []
            for end in range(1, len(parts) + 1):
                prefix = "/".join(parts[:end])
                spellings = known.get(prefix.lower())
                if spellings and prefix not in spellings:
                    mismatch = True
                    fixed.append(sorted(spellings)[0].rsplit("/", 1)[-1])
                else:
                    fixed.append(parts[end - 1])
            if mismatch:
                exact = "/".join(fixed)
                raise InvalidAction(
                    f"Scope path {path!r} differs only in letter case from the tracked path {exact!r}. On a "
                    "case-insensitive checkout they are the same folder, but DeciGraph compares paths as "
                    f"written, so the decision and its path_approvers rules would not agree. Use {exact!r}")

    def propose(self, decision: Decision, *, actor: Actor) -> ActionResult:
        """Save a new decision as proposed, whatever status the input carries."""
        with self._lock:
            before = self._begin("propose", actor)
            self._check_scope_case([decision.scope])
            if before.exists(decision.id):
                raise DecisionAlreadyExists(f"Decision {decision.id} already exists")
            now = self._clock()
            proposed = Decision.model_validate({
                **decision.model_dump(mode="python"),
                "schema_version": SCHEMA_VERSION, "revision": 1, "status": "proposed",
                "proposed_by": actor.label(), "proposed_for": actor.principal(),
                "decided_by": None, "decided_at": None, "approval": None,
                "approvals": [], "created_at": now, "updated_at": now,
            })
            return self._apply("propose", actor, now, before=before, put_decisions=[proposed])

    def propose_many(self, decisions: list[Decision], *, actor: Actor, skip_existing: bool = False,
                     supersedes: list[tuple[str, str]] | None = None) -> ActionResult:
        """Save many new decisions as proposed in one step: one lock, one journal event per decision.

        All or nothing: when any decision is refused (duplicate id, new graph error) nothing is written.
        With ``skip_existing`` a decision whose id already exists (or repeats in the list) is left out
        instead of refused; the result's ``decisions`` holds the ones written. Every decision is saved as
        proposed, whatever status the input carries, exactly as ``propose`` does.

        ``supersedes`` (H50): (superseding, superseded) references, each a dec_ id or a readable id (``ADR-3``, found
        in the batch or the repository). Each pair that resolves, with at least one end among the decisions written,
        becomes a journaled ``supersedes`` edge in the superseding decision's event (neither status changes: an
        import proposes only). A pair that cannot be resolved is a ``import_unresolved_link`` warning.
        """
        with self._lock:
            before = self._begin("propose", actor)
            self._check_scope_case(decision.scope for decision in decisions)
            now = self._clock()
            seen: set[str] = set()
            fresh: list[Decision] = []
            for decision in decisions:
                if decision.id in seen or before.exists(decision.id):
                    if skip_existing:
                        continue
                    raise DecisionAlreadyExists(f"Decision {decision.id} already exists")
                seen.add(decision.id)
                fresh.append(Decision.model_validate({
                    **decision.model_dump(mode="python"),
                    "schema_version": SCHEMA_VERSION, "revision": 1, "status": "proposed",
                    "proposed_by": actor.label(), "proposed_for": actor.principal(),
                    "decided_by": None, "decided_at": None, "approval": None,
                    "approvals": [], "created_at": now, "updated_at": now,
                }))
            if not fresh:
                return ActionResult(action="propose", decisions=[], edges=[], removed_edges=[], event=None, warnings=[])
            # A missing record file does not erase its journal identity.
            # Preflight the entire batch under the action lock before staging
            # any record. A malformed history must also stop bulk creation.
            new_edges, link_warnings = self._import_links(supersedes or [], fresh, before, actor, now)
            fresh_ids = {decision.id for decision in fresh}
            heads = self.journal.previous_hashes([
                *(decision.id for decision in fresh),
                *(end for edge in new_edges for end in (edge.source_id, edge.target_id)),
            ])
            for identifier in fresh_ids:
                if heads[identifier] is not None:
                    raise InvalidAction(f"Cannot create {identifier}: existing journal history; restore the record")
            report = self._validator.validate(fresh, new_edges, known_ids=before.ids | seen)
            if report.errors:
                raise GraphRuleViolation(
                    "propose refused: " + "; ".join(issue.message for issue in report.errors[:5])
                    + (f" (and {len(report.errors) - 5} more)" if len(report.errors) > 5 else ""), list(report.errors))
            unit = UnitOfWork(bulk=True)
            events: list[JournalEvent] = []
            edges_of: dict[str, list[Edge]] = {}
            for edge in new_edges:                                  # the event of the superseding (else the other new) end
                owner = edge.source_id if edge.source_id in fresh_ids else edge.target_id
                edges_of.setdefault(owner, []).append(edge)
            for edge in new_edges:
                unit.write(self.edges.path_for(edge.edge_id), serialize_edge(edge))
            # One creation event per decision, as before. When both endpoints
            # are new, stage the superseded record first so the edge-owning
            # creation event can bind its actual predecessor. Caller result
            # order remains unchanged. All bytes are committed together.
            from graphlib import TopologicalSorter
            dependencies = {decision.id: [] for decision in fresh}
            for edge in new_edges:
                if edge.source_id in fresh_ids and edge.target_id in fresh_ids:
                    dependencies[edge.source_id].append(edge.target_id)
            by_id = {decision.id: decision for decision in fresh}
            for position, identifier in enumerate(TopologicalSorter(dependencies).static_order()):
                decision = by_id[identifier]
                text = render_markdown(decision)
                unit.write(self.decisions.path_for(decision.id), text)
                mine = edges_of.get(decision.id, [])
                ids = list(dict.fromkeys([decision.id, *(end for edge in mine
                                                         for end in (edge.source_id, edge.target_id))]))
                bind_streams = len(ids) > 1 and all(heads[end] is not None for end in ids[1:])
                event = JournalEvent(
                    **({"schema_version": "1.3",
                        "stream_parents": {end: (heads[end],) if heads[end] else () for end in ids}}
                       if bind_streams else {}),
                    timestamp=now + timedelta(microseconds=position), actor=actor, action="propose",
                    decision_ids=ids,
                    edge_ids=[edge.edge_id for edge in mine], prev_hash=None,
                    changes=[RecordChange(record_id=decision.id, kind="decision", change="created",
                                          after_revision=1, after_status="proposed", after_hash=content_hash(text)),
                             *(RecordChange(record_id=edge.edge_id, kind="edge", change="created",
                                            after_hash=content_hash(serialize_edge(edge))) for edge in mine)])
                events.append(event)
                event_text = serialize_event(event)
                unit.write(self.journal.path_for(event), event_text)
                digest = content_hash(event_text)
                for end in event.stream_bindings():
                    heads[end] = digest
            unit.commit()
            warnings: list[ValidationIssue] = list(link_warnings)
            try:
                self._rebuild_graph_index({edge.edge_id: edge for edge in [*before.edges, *new_edges]})
            except Exception as error:
                warnings.append(ValidationIssue(
                    "index_rebuild_failed", "warning",
                    f"propose was saved, but graph.json could not be rebuilt ({error}); it will be rebuilt by the next action"))
            return ActionResult(action="propose", decisions=fresh, edges=new_edges, removed_edges=[],
                                event=events[-1], warnings=warnings)

    def _import_links(self, pairs: list[tuple[str, str]], fresh: list[Decision], before: LazyGraph, actor: Actor,
                      now: datetime) -> tuple[list[Edge], list[ValidationIssue]]:
        """Supersedes edges for an import batch (see ``propose_many``): (new edges, one warning per unresolved pair)."""
        if not pairs:
            return [], []
        fresh_ids = {decision.id for decision in fresh}
        known = before.ids | fresh_ids
        batch_alias: dict[tuple[str, int], set[str]] = {}
        for decision in fresh:
            for tag in decision.scope.tags:
                if (key := importer.tag_alias_key(tag)) is not None:
                    batch_alias.setdefault(key, set()).add(decision.id)

        def resolve(reference: str) -> str | None:
            reference = reference.strip()
            if DECISION_ID_PATTERN.fullmatch(reference):
                return reference if reference in known else None
            found = {importer.readable_to_id(reference)} & known
            if (key := importer.readable_key(reference)) is not None:
                found |= batch_alias.get(key, set()) | (importer.alias_candidates(key) & known)
            return next(iter(found)) if len(found) == 1 else None

        edges: dict[str, Edge] = {}
        warnings: list[ValidationIssue] = []
        existing = {edge.edge_id for edge in before.edges}
        graph = list(before.edges)
        for source_ref, target_ref in pairs:
            source, target = resolve(source_ref), resolve(target_ref)
            if source is None or target is None or source == target or not ({source, target} & fresh_ids):
                if source != target:
                    warnings.append(ValidationIssue(
                        "import_unresolved_link", "warning",
                        f"No supersedes link was recorded between {source_ref!r} and {target_ref!r}: "
                        f"{'one of them is not in the batch or the repository' if source is None or target is None else 'neither is new'}. "
                        "Link them later with `decigraph supersede`.", ()))
                continue
            edge = Edge(source_id=source, relation=RelationType.SUPERSEDES, target_id=target,
                        note="imported: the legacy ADR says so", created_by=actor.label(), created_at=now)
            if edge.edge_id in existing or edge.edge_id in edges:
                continue
            self._refuse_cycle(graph, edge)
            graph.append(edge)
            edges[edge.edge_id] = edge
        return list(edges.values()), warnings

    def accept(self, decision_id: str, *, actor: Actor, expected_revision: int | None = None,
               note: str = "") -> ActionResult:
        """Accept a proposed decision.

        A person's accept is their approval: the decision becomes accepted once the
        project's required number of approvals is reached. An agent's accept (when the
        project allows it) takes effect at once and stays flagged until a human confirms it.
        """
        if actor.kind == ActorKind.HUMAN.value:
            return self._sign_off("accept", decision_id, actor, expected_revision, note)

        def changes(current: Decision, now: datetime) -> dict:
            self._require_status("accept", current, {"proposed"})
            self._refuse_self_approval(current, actor)
            return {"status": "accepted", "decided_by": actor.label(), "decided_at": now,
                    "approval": {"mode": actor.kind}}
        return self._change_decision("accept", decision_id, actor, expected_revision, changes, note)

    def approve(self, decision_id: str, *, actor: Actor, expected_revision: int | None = None,
                note: str = "") -> ActionResult:
        """Add one person's approval. Humans only."""
        return self._sign_off("approve", decision_id, actor, expected_revision, note)

    def reject(self, decision_id: str, *, actor: Actor, reason: str,
               expected_revision: int | None = None) -> ActionResult:
        """Reject a proposed decision. Humans only."""
        def changes(current: Decision, now: datetime) -> dict:
            self._require_reason("reject", reason)
            self._require_status("reject", current, {"proposed"})
            return {"status": "rejected", "decided_by": actor.label(), "decided_at": now,
                    "approval": {"mode": actor.kind}}
        return self._change_decision("reject", decision_id, actor, expected_revision, changes, reason)

    def deprecate(self, decision_id: str, *, actor: Actor, reason: str,
                  expected_revision: int | None = None) -> ActionResult:
        """Retire a decision that is no longer in use. Humans only.

        With ``retire_requires_quorum`` an accepted decision is retired only once ``required_approvals`` distinct
        people have run this; until then each call records one ``[retire-vote]`` comment and the decision stays accepted.
        """
        pending = self._retire_vote(decision_id, actor, reason, expected_revision)
        if pending is not None:
            return pending

        def changes(current: Decision, now: datetime) -> dict:
            self._require_reason("deprecate", reason)
            self._require_status("deprecate", current, {"proposed", "accepted", "rejected"})
            return {"status": "deprecated"}
        return self._change_decision("deprecate", decision_id, actor, expected_revision, changes, reason)

    def retire_votes(self, decision_id: str) -> set[str]:
        """Labels of the people who recorded a retire vote for the decision (``retire_requires_quorum``)."""
        return {event.actor.label() for event in self.journal.list_all()
                if event.action == "comment" and event.note.startswith(RETIRE_VOTE) and event.actor.kind == "human"
                and event.decision_ids[:1] == [decision_id]}

    def _retire_vote(self, decision_id: str, actor: Actor, reason: str,
                     expected_revision: int | None) -> ActionResult | None:
        """The retire step of ``retire_requires_quorum``: a ActionResult when more people are needed, else None."""
        with self._lock:
            before = self._begin("deprecate", actor, decision_id)
            if not (self._policy.retire_requires_quorum and self._policy.required_approvals > 1):
                return None
            current = before.get(decision_id)
            if current.status != "accepted":
                return None
            self._policy.check_scope("deprecate", actor, current.scope)
            self._require_reason("deprecate", reason)
            if expected_revision is not None and current.revision != expected_revision:
                raise RevisionConflict(
                    f"Decision {current.short_id} changed since revision {expected_revision} (now {current.revision}); "
                    "re-read and retry")
            people = self.retire_votes(current.id) | {actor.label()}
            if len(people) >= self._policy.required_approvals:
                return None
            if actor.label() not in self.retire_votes(current.id):
                result = self._apply("comment", actor, self._clock(), before=before,
                                     note=f"{RETIRE_VOTE} {reason.strip()}", about=[current.id])
            else:
                result = ActionResult(action="comment", decisions=[], edges=[], removed_edges=[], event=None, warnings=[])
            result = dataclasses.replace(result, decisions=[current], warnings=list(result.warnings))
            result.warnings.append(ValidationIssue(
                "awaiting_retire_approvals", "warning",
                f"{len(people)} of {self._policy.required_approvals} people have asked to retire this decision "
                "(retire_requires_quorum); it stays accepted until the rest run `decigraph deprecate` too",
                (current.id,)))
            return result

    def confirm(self, decision_id: str, *, actor: Actor) -> ActionResult:
        """A human signs off a decision that an agent accepted on its own."""
        def changes(current: Decision, now: datetime) -> dict:
            self._require_status("confirm", current, {"accepted"})
            approval = current.approval
            if approval is None or approval.mode != "agent":
                raise InvalidAction(f"Decision {current.id} was not accepted by an agent; nothing to confirm")
            if approval.confirmed_by is not None:
                raise InvalidAction(f"Decision {current.id} was already confirmed by {approval.confirmed_by}")
            return {"approval": {"mode": "agent", "confirmed_by": actor.label(), "confirmed_at": now}}
        return self._change_decision("confirm", decision_id, actor, None, changes, "")

    def supersede(self, old_id: str, new: Decision | str, *, actor: Actor, note: str = "") -> ActionResult:
        """Replace an accepted decision.

        "new" is either a new Decision (saved as accepted in the same step) or the ID of
        a decision that is already accepted. The supersedes edge and the old decision's
        status change are written together or not at all. Returns decisions == [new, old].

        When both decisions have a scope and the scopes do not overlap, the result carries a
        ``supersede_scope_mismatch`` warning (a replacement for something else may be a way to retire an
        unrelated decision); ``decigraph review`` reports the same.
        """
        with self._lock:
            before = self._begin("supersede", actor, old_id)
            old = before.get(old_id)
            self._policy.check_scope("supersede", actor, old.scope)
            self._require_status("supersede", old, {"accepted"})
            now = self._clock()
            if isinstance(new, Decision):
                if self._policy.required_approvals > 1:
                    raise PolicyViolation(
                        f"This project needs {self._policy.required_approvals} approvals: propose the replacement, "
                        "collect its approvals, then supersede with its ID")
                if not self._policy.allow_self_approval:
                    raise PolicyViolation(
                        "This project does not let anyone approve their own proposals: propose the replacement, "
                        "have someone else accept it, then supersede with its ID")
                self._policy.check_scope("supersede", actor, new.scope)
                if before.exists(new.id):
                    raise DecisionAlreadyExists(f"Decision {new.id} already exists")
                approvals = []
                if actor.kind == ActorKind.HUMAN.value:
                    approvals = [{"by": actor.label(), "name": actor.name, "at": now, "note": note,
                                  "content_hash": new.text_digest()}]
                replacement = Decision.model_validate({
                    **new.model_dump(mode="python"),
                    "schema_version": SCHEMA_VERSION, "revision": 1, "status": "accepted",
                    "proposed_by": actor.label(), "proposed_for": actor.principal(),
                    "decided_by": actor.label(), "decided_at": now,
                    "approval": {"mode": actor.kind}, "approvals": approvals,
                    "created_at": now, "updated_at": now,
                })
                written = [replacement]
            else:
                replacement = before.get(new)
                self._policy.check_scope("supersede", actor, replacement.scope)
                if replacement.id == old.id:
                    raise InvalidAction("A decision cannot supersede itself")
                self._require_status("supersede with", replacement, {"accepted"})
                written = []
            edge = Edge(source_id=replacement.id, relation=RelationType.SUPERSEDES, target_id=old.id,
                        note=note, created_by=actor.label(), created_at=now)
            self._refuse_cycle(before.edges, edge)
            retired = self._revise(old, now, status="superseded")
            result = self._apply("supersede", actor, now, before=before, put_decisions=[*written, retired],
                                 put_edges=[edge], note=note, about=[replacement.id])
            warnings = list(result.warnings)
            if overlap.supersede_scope_mismatch(old, replacement):
                warnings.append(ValidationIssue(
                    "supersede_scope_mismatch", "warning",
                    f"'{replacement.title}' covers {self._scope_text(replacement)} but '{old.title}' covers "
                    f"{self._scope_text(old)}: the scopes do not overlap. Check that this is a replacement.",
                    (replacement.id, old.id)))
            return dataclasses.replace(result, decisions=[replacement, retired], warnings=warnings)

    @staticmethod
    def _scope_text(decision: Decision) -> str:
        return ", ".join([*decision.scope.paths, *(f"component {c}" for c in decision.scope.components)]) or "nothing"

    def amend(self, decision_id: str, *, actor: Actor, expected_revision: int | None = None,
              note: str = "", **fields: Any) -> ActionResult:
        """Edit a decision's content.

        A proposal can change freely, but any approvals collected so far are dropped,
        because people signed the earlier version (changing only the review date keeps
        them). An accepted decision is fixed: only its scope and review date can move,
        and only a person may move them (use supersede to change what was decided).
        """
        unknown = sorted(set(fields) - _AMENDABLE)
        if unknown or not fields:
            raise InvalidAction("amend takes one or more of: " + ", ".join(sorted(_AMENDABLE))
                                + (f" (not {', '.join(unknown)})" if unknown else ""))

        def changes(current: Decision, now: datetime) -> dict:
            self._require_status("amend", current, {"proposed", "accepted"})
            if current.status == "accepted":
                if set(fields) - _AMENDABLE_WHEN_ACCEPTED:
                    raise InvalidAction(
                        f"Decision {current.id} is accepted; only its scope and review date can change. "
                        "Use supersede to replace what was decided, or `decigraph correct` (a person who may decide) "
                        "to fix a typo or wording in its title, summary, rationale or context")
                # Narrowing a scope can switch a decision off, so it is a deciding action.
                self._policy.check("rescope", actor)
                if isinstance(fields.get("scope"), Scope):
                    self._policy.check_scope("rescope", actor, union_scope(current.scope, fields["scope"]))
            update = {key: (value.model_dump(mode="python") if isinstance(value, Scope) else value)
                      for key, value in fields.items()}
            if current.status == "proposed" and set(fields) - {"review_by"}:
                update["approvals"] = []
            return update

        with self._lock:
            before = self._begin("amend", actor)
            if isinstance(fields.get("scope"), Scope):
                self._check_scope_case([fields["scope"]])
            existing = before.get(decision_id)
            had_approvals, before_scope = len(existing.approvals), existing.scope
            result = self._change_decision("amend", decision_id, actor, expected_revision, changes, note)
            if "scope" in fields and result.event is not None:
                lost = overlap.lost_paths(before_scope.paths, result.decisions[0].scope.paths)
                if lost:
                    result.warnings.append(ValidationIssue(
                        "scope_narrowed", "warning",
                        "The new scope no longer covers: " + ", ".join(lost)
                        + ". Use --add-path to keep the old paths",
                        (result.decisions[0].id,)))
            if had_approvals and not result.decisions[0].approvals:
                result.warnings.append(ValidationIssue(
                    "approvals_reset", "warning",
                    f"The text changed, so {had_approvals} earlier approval(s) were dropped and must be given again",
                    (result.decisions[0].id,)))
            return result

    def correct(self, decision_id: str, *, actor: Actor, reason: str, expected_revision: int | None = None,
                **fields: str) -> ActionResult:
        """Fix a typo or wording in the title, summary, rationale or context of an ACCEPTED decision.

        Humans only, governed by approvers and path_approvers like any deciding action. The journal records a
        ``correct`` event whose note binds the old and the new text digest, so review can tell this from a hand
        edit. Earlier approvals were given for the old text, so they are dropped: with one required approval the
        correcting person becomes the approval for the new text; with more, the decision goes back to proposed
        carrying the corrector's approval until enough people approve the corrected text.
        """
        from decigraph import correction
        self._require_reason("correct", reason)
        unknown = sorted(set(fields) - set(correction.CORRECTABLE_FIELDS))
        if unknown or not fields:
            raise InvalidAction("correct takes one or more of: " + ", ".join(correction.CORRECTABLE_FIELDS)
                                + (f" (not {', '.join(unknown)}; use supersede to change what was decided)"
                                   if unknown else ""))
        with self._lock:
            before = self._begin("correct", actor, decision_id)
            current = before.get(decision_id)
            self._policy.check_scope("correct", actor, current.scope)
            if expected_revision is not None and current.revision != expected_revision:
                raise RevisionConflict(
                    f"Decision {current.short_id} changed since revision {expected_revision} (now {current.revision}); "
                    "re-read and retry")
            self._require_status("correct", current, {"accepted"})
            changed = {key: value for key, value in fields.items() if getattr(current, key) != value}
            if not changed:
                raise InvalidAction("The corrected text is identical to the current text; nothing to correct")
            self._refuse_self_approval(current, actor)
            now = self._clock()
            try:
                retexted = Decision.model_validate({**current.model_dump(mode="python"), **changed})
            except ValidationError as error:
                raise InvalidAction(describe_validation_error(error)) from None
            # H24: a correction is for typos. Bigger or meaning-looking changes need a second person; rewrites are refused.
            assessment = correction.assess(current, retexted)
            if assessment.refused:
                raise InvalidAction(correction.advice_to_supersede(assessment))
            second_approver = assessment.guarded
            reason_text = reason.strip()
            digest = retexted.text_digest()
            signoff = {"by": actor.label(), "name": actor.name, "at": now, "note": f"corrected: {reason_text}",
                       "content_hash": digest}
            update: dict[str, Any] = {**changed, "approvals": [signoff]}
            wording_kept = (not second_approver and self._policy.required_approvals > 1
                            and current.approval is not None and current.approval.mode == "human")
            if wording_kept:
                # H61: a punctuation/typo-only fix does not ask the same people to approve again. The decision stays
                # accepted; every earlier approval is carried to the corrected text with a visible note, and the
                # corrector's own sign-off is added (journaled and hash-chained like any correction).
                carried = []
                for earlier in current.approvals:
                    if earlier.by.lower() == actor.label():
                        continue
                    item = earlier.model_dump(mode="python")
                    item.update(content_hash=digest, note=(f"{earlier.note} | " if earlier.note else "")
                                + f"carried over a wording-only correction by {actor.label()}")
                    carried.append(item)
                signoff["note"] = f"corrected (wording-only): {reason_text}"
                update["approvals"] = [*carried, signoff]
            elif self._policy.required_approvals > 1 or second_approver:
                update.update(status="proposed", decided_by=None, decided_at=None, approval=None)
            elif current.approval is None or current.approval.mode != "human":
                update.update(decided_by=actor.label(), decided_at=now, approval={"mode": "human"})
            try:
                revised = self._revise(current, now, **update)
            except ValidationError as error:
                raise InvalidAction(describe_validation_error(error)) from None
            note = correction.binding_note(("wording-only: " if wording_kept else "") + reason_text,
                                           list(changed), current.text_digest(), revised.text_digest())
            result = self._apply("correct", actor, now, before=before, put_decisions=[revised], note=note)
            if wording_kept:
                result.warnings.append(ValidationIssue(
                    "correction_wording_only", "info",
                    f"Wording-only correction (no word, number or negation changed): '{revised.title}' stays accepted "
                    f"with its {len(revised.approvals)} approvals carried over to the corrected text; the change is "
                    "journaled and shown in review with the old and the new text.", (revised.id,)))
            if revised.status == "proposed":
                needed = max(self._policy.required_approvals, 2 if second_approver else 1)
                have = len(revised.approvals)
                triggers = assessment.triggers()
                lead = "may change the meaning" if assessment.signals else "is larger than a typo fix"
                why = (f"; sent back to proposed because this correction {lead}: " + "; ".join(triggers[:3])
                       if second_approver and triggers else "")
                requires = (f" (the project requires {self._policy.required_approvals}, but a correction that {lead} "
                            "needs a second person)" if needed > self._policy.required_approvals else "")
                how = (f" {needed - have} more approval(s) needed{requires}. The decision stays proposed until "
                       "another person approves it (decigraph approve as a second approver), or supersede it with "
                       "`decigraph supersede`.")
                result.warnings.append(ValidationIssue(
                    "awaiting_approvals", "warning",
                    f"{have} of {needed} approvals recorded for the corrected text{why}.{how}", (revised.id,)))
            return result

    def implement(self, decision_id: str, *, actor: Actor, commits: Iterable[str] = (),
                  pull_requests: Iterable[str] = (), status: str | None = None,
                  notes: str | None = None) -> ActionResult:
        """Record the commits and pull requests that carry out a decision."""
        with self._lock:
            before = self._begin("implement", actor)
            current = before.get(decision_id)
            self._require_status("implement", current, {"proposed", "accepted"})
            existing = current.implementation
            merged = {
                "status": status or (existing.status if existing.status != "not_started" or not (commits or pull_requests)
                                     else "in_progress"),
                "commits": list(dict.fromkeys([*existing.commits, *[c.strip() for c in commits if c and c.strip()]])),
                "pull_requests": list(dict.fromkeys(
                    [*existing.pull_requests, *[p.strip() for p in pull_requests if p and p.strip()]])),
                "notes": existing.notes if notes is None else notes,
            }
            now = self._clock()
            try:
                revised = self._revise(current, now, implementation=merged)
            except ValidationError as error:
                raise InvalidAction(f"Invalid implementation details: {describe_validation_error(error)}") from None
            if revised.implementation == existing:
                return ActionResult(action="implement", decisions=[current], edges=[], removed_edges=[],
                                    event=None, warnings=[])
            return self._apply("implement", actor, now, before=before, put_decisions=[revised])

    def comment(self, decision_id: str, *, actor: Actor, text: str) -> ActionResult:
        """Add a remark to a decision's history without changing the decision."""
        if not isinstance(text, str) or not text.strip():
            raise InvalidAction("A comment needs some text")
        with self._lock:
            before = self._begin("comment", actor)
            current = before.get(decision_id)
            return self._apply("comment", actor, self._clock(), before=before, note=text.strip(), about=[current.id])

    # -------------------------------------------------------------- relationships

    def link(self, source_id: str, relation: RelationType | str, target_id: str, *, actor: Actor,
             note: str = "") -> ActionResult:
        """Relate two existing decisions. Linking an already-linked pair changes nothing."""
        with self._lock:
            before = self._begin("link", actor)
            relation = self._linkable_relation(relation, allow_pending_supersedes=True)
            source = before.get(source_id)
            target = before.get(target_id)
            if source.id == target.id:
                raise InvalidAction("A decision cannot be linked to itself")
            if relation is RelationType.SUPERSEDES and not (source.status == "proposed" and target.status == "accepted"):
                raise InvalidAction(
                    "link supersedes is for a PROPOSED replacement onto an ACCEPTED decision (it records the intent; the "
                    "old decision stays accepted until the replacement is accepted and you run `decigraph supersede OLD "
                    "--with NEW`). To replace a decision now, use supersede() / `decigraph supersede`")
            now = self._clock()
            edge = Edge(source_id=source.id, relation=relation, target_id=target.id,
                        note=note, created_by=actor.label(), created_at=now)
            existing = next((item for item in before.edges if item.edge_id == edge.edge_id), None)
            replaced = ""
            if existing is not None:
                replaced = self._replaceable_waiver(existing, edge, actor, (source, target))
                if not replaced:
                    return ActionResult(action="link", decisions=[], edges=[existing], removed_edges=[],
                                        event=None, warnings=[self._already_linked(existing, (source, target))])
            else:
                self._refuse_cycle(before.edges, edge)
            result = self._apply("link", actor, now, before=before, put_edges=[edge],
                                 note=(f"{note} [replaces a non-counting link: {replaced}]" if replaced else note))
            if self._policy.required_triage and relation.value in ("related_to", "depends_on"):
                # H25: say so when this link will not settle a triage_required finding, instead of looking like it did.
                from decigraph import candidates
                problem = candidates.waiver_problem(relation.value, note, actor, (source, target))
                if problem and candidates.pair_is_candidate(source, target):
                    result.warnings.append(ValidationIssue(
                        "waiver_not_counted", "warning",
                        f"This link does NOT count as a triage waiver: {problem}. `decigraph review` will still report "
                        "the pair as triage_required until a person who proposed neither decision links it "
                        "(related_to with an \"independent: why\" note), or it is linked conflicts_with or superseded.",
                        (source.id, target.id)))
            return result

    BULK_WAIVER_MARK = "[bulk-waiver n="
    BULK_SIGNOFF_MARK = "[bulk: true n="

    def waive_candidate_pairs(self, decision_ids: Iterable[str], *, actor: Actor, note: str,
                              around: str | None = None) -> ActionResult:
        """H41: one human, journaled bulk triage waiver for every candidate-conflict pair AMONG ``decision_ids``.

        One ``link`` event carries a related_to edge per pair, so each pair counts exactly like a person's own
        `decigraph link A related_to B -m "independent: ..."` (review judges it per pair: human, proposed neither
        decision). Pairs the actor proposed one end of are left out; an existing non-counting related_to edge is
        replaced; a pair that is already settled is not touched. Pairs that show up later are not covered.
        """
        from decigraph import candidates
        if actor.kind != ActorKind.HUMAN.value:
            raise PolicyViolation("Only a person can waive triage; an agent's waiver would not count in review")
        if not isinstance(note, str) or not note.strip():
            raise InvalidAction("A bulk triage waiver needs a reason (-m \"independent: why\")")
        with self._lock:
            before = self._begin("link", actor)
            decisions = list({item.id: item for item in (before.get(reference) for reference in decision_ids)}.values())
            accepted = [item.model_copy(update={"status": "accepted"}) for item in decisions]
            pairs: dict[frozenset[str], tuple[Decision, Decision]] = {}
            by_id = {item.id: item for item in decisions}
            around_id = before.get(around).id if around else None
            for item in candidates.heuristic_checker(decisions, accepted, set()):
                if item.code == candidates.CONFLICT_CODE and len(item.decision_ids) == 2:
                    left, right = (by_id[i] for i in item.decision_ids)
                    if around_id is not None and around_id not in (left.id, right.id):
                        continue              # one new decision against its partners: not the partners among themselves
                    pairs[frozenset((left.id, right.id))] = (left, right)
            existing = {edge.edge_id: edge for edge in before.edges}
            creators: dict | None = None                       # edge id -> its newest journal event, read once and only if needed
            escalated = {frozenset((e.source_id, e.target_id)) for e in before.edges
                         if e.relation.value in ("conflicts_with", "supersedes")}
            now = self._clock()
            text = note.strip()
            put: list[Edge] = []
            skipped_own = already = 0
            for left, right in pairs.values():
                if candidates.waiver_problem("related_to", text, actor, (left, right)) is not None:
                    skipped_own += 1
                    continue
                edge = Edge(source_id=left.id, relation=RelationType.RELATED_TO, target_id=right.id, note=text,
                            created_by=actor.label(), created_at=now)
                old = existing.get(edge.edge_id)
                if old is not None and creators is None:
                    creators = candidates._latest_edge_events(self.journal.list_all())
                if old is not None and not self._replaceable_waiver(old, edge, actor, (left, right), creators):
                    already += 1
                    continue
                if old is None and frozenset((left.id, right.id)) in escalated:
                    already += 1
                    continue
                put.append(edge)
            if not put:
                warning = ValidationIssue(
                    "bulk_waiver_empty", "warning",
                    f"Nothing waived: {len(pairs)} candidate pair(s) among the {len(decisions)} decision(s); "
                    f"{skipped_own} proposed by you or by someone you act for, {already} already settled.", ())
                return ActionResult(action="link", decisions=[], edges=[], removed_edges=[], event=None,
                                    warnings=[warning])
            result = self._apply("link", actor, now, before=before, put_edges=put,
                                 note=f"{self.BULK_WAIVER_MARK}{len(put)}] {text}", bulk=len(put) > 50)
            if skipped_own or already:
                result.warnings.append(ValidationIssue(
                    "bulk_waiver_partial", "warning",
                    f"{len(put)} pair(s) waived; {skipped_own} left out because you proposed one of the decisions "
                    f"(someone else has to waive those), {already} were already settled.", ()))
            return result

    def _already_linked(self, existing: Edge, ends) -> ValidationIssue:
        """H54: say who made the existing link and whether it counts, instead of a bare "Nothing to change"."""
        from decigraph import candidates
        relation = existing.relation.value
        touching = [event for event in self.journal.list_all()
                    if any(change.kind == "edge" and change.record_id == existing.edge_id for change in event.changes)]
        creator = max(touching, key=lambda event: (event.timestamp, event.event_id)).actor if touching else None
        who = (creator.label().partition(":")[2] or creator.label()) if creator is not None else (existing.created_by or "someone")
        problem = candidates.waiver_problem(relation, existing.note, creator, ends)
        if relation in ("conflicts_with", "supersedes"):
            verdict = f"which counts (a {relation} link always settles the pair)"
        elif problem is None:
            verdict = "which counts as a triage waiver"
        else:
            verdict = f"which does not count as a triage waiver: {problem}"
        if relation not in ("conflicts_with", "supersedes") and problem is not None:
            # H64: unlinking and linking again yourself would not count either; say who can settle it
            advice = ("Linking it again yourself would not help. Ask a person who proposed neither decision to link it "
                      "(`decigraph link A related_to B -m \"independent: why\"`); an unlink first is only needed to "
                      "replace a link that does count.")
        else:
            advice = "To change the link, `decigraph unlink` it and link again."
        return ValidationIssue(
            "link_unchanged", "info",
            f"Already linked by {who}, {verdict}; nothing changed. {advice}", tuple(item.id for item in ends))

    def _replaceable_waiver(self, existing: Edge, edge: Edge, actor: Actor, ends, latest: dict | None = None) -> str:
        """H41: why ``existing`` (same pair, same relation) does not settle triage although this new link would;
        "" when the existing edge already counts, or the new one would not either (then there is nothing to do)."""
        from decigraph import candidates
        relation = edge.relation.value
        if relation not in ("related_to", "depends_on"):
            return ""
        if candidates.waiver_problem(relation, edge.note, actor, ends) is not None:
            return ""
        if latest is not None:                      # bulk caller: the newest event per edge, read once
            found = latest.get(edge.edge_id)
            creator = found.actor if found is not None else None
        else:
            touching = [event for event in self.journal.list_all()
                        if any(change.kind == "edge" and change.record_id == edge.edge_id for change in event.changes)]
            creator = max(touching, key=lambda event: (event.timestamp, event.event_id)).actor if touching else None
        problem = candidates.waiver_problem(relation, existing.note, creator, ends)
        if problem is None:
            return ""
        return problem + (f"; by {creator.label()}" if creator is not None else "")

    def unlink(self, source_id: str, relation: RelationType | str, target_id: str, *,
               actor: Actor, reason: str = "") -> ActionResult:
        """Remove a relationship. Only the edge has to exist, so dangling edges can be cleaned up.

        "reason" is recorded as the event's note; review treats a reasoned unlink of a conflicts_with link by a
        permitted person as information instead of a warning.
        """
        with self._lock:
            before = self._begin("unlink", actor)
            relation = self._linkable_relation(relation)
            source_id, target_id = (before.expand(value) for value in (source_id, target_id))
            try:
                edge_id = Edge.create(source_id, relation, target_id).edge_id
            except ValidationError:
                edge_id = None
            edge = next((item for item in before.edges if item.edge_id == edge_id), None)
            if edge is None:
                raise NotFound(f"No {relation.value} relationship between {source_id!r} and {target_id!r}")
            ends = [item for identifier in (source_id, target_id)
                    if (item := before.find(identifier)) is not None]
            if relation.value == "conflicts_with" and any(item.status == "accepted" for item in ends):
                self._policy.check("unlink_conflict", actor)
                for item in ends:
                    self._policy.check_scope("unlink_conflict", actor, item.scope)
            result = self._apply("unlink", actor, self._clock(), before=before, remove_edges=[edge],
                                 note=(reason or "").strip())
            if relation.value == "conflicts_with" and any(item.status == "accepted" for item in ends):
                if (reason or "").strip():
                    text = ("Removing a conflict between accepted decisions is reviewed: `decigraph review` reports it as "
                            "conflict_link_unlinked (info) only while neither decision's text changes in the same pull "
                            "request; otherwise as conflict_link_removed (warning).")
                else:
                    text = ("No --reason given: `decigraph review` reports this as conflict_link_removed (a warning that "
                            "fails --fail-on tamper). Record why the decisions no longer conflict with --reason next time.")
                result = dataclasses.replace(result, warnings=[
                    *result.warnings, ValidationIssue("unlink_reviewed", "warning", text, tuple(i.id for i in ends))])
            return result

    # ---------------------------------------------------------------------- reads

    def get(self, decision_id: str) -> Decision:
        decisions, _ = self._load()
        return self._require(decisions, decision_id)

    def list(self, query: DecisionQuery | None = None) -> list[Decision]:
        return self.search(query=query)

    def search(self, text: str | None = None, query: DecisionQuery | None = None) -> list[Decision]:
        """Decisions matching the filters, best text match first.

        The text is split into words; a decision matches when any of them starts a word
        in its title, summary, context, rationale, alternatives, consequences or scope.
        Ranking: more matched words, then matches in more important fields, then newest.
        Without text the order is newest first. The limit is applied last.
        """
        query = query or DecisionQuery()
        words = _words(text or "")
        tokens = [word for word in words if word not in _STOP_WORDS] or words
        decisions, _ = self._load()
        ranked = []
        for decision in decisions:
            if not self._matches_query(decision, query):
                continue
            matched, score = self._text_score(decision, tokens) if tokens else (0, 0)
            if tokens and not matched:
                continue
            ranked.append((matched, score, decision.updated_at, decision))
        ranked.sort(key=lambda item: item[:3], reverse=True)
        return [item[3] for item in ranked[:query.limit]]

    def applicable(self, path: str, *, statuses: Iterable[str] = ("accepted",),
                   decisions: list[Decision] | None = None) -> list[ApplicableDecision]:
        """Decisions whose scope covers this file or folder, most specific first.

        ``decisions`` are the already-loaded records when the caller has them (saves a second read).
        """
        wanted = set(statuses)
        found = self._applicable_fast(path) if wanted == {"accepted"} and decisions is None else None
        if found is None:
            own_load = decisions is None
            tree = (path_index.fingerprint(self.decisions.storage_dir)
                    if own_load and wanted == {"accepted"} else None)
            if own_load:
                decisions, _ = self._load()
            found = []
            for decision in decisions:
                if decision.status not in wanted:
                    continue
                matched = scope_paths.best_match(decision.scope.paths, path)
                if matched is not None:
                    found.append(ApplicableDecision(decision=decision, matched=matched))
            if wanted == {"accepted"} and own_load:
                path_index.PathIndex({d.id: list(d.scope.paths) for d in decisions if d.status == "accepted"}
                                     ).save(self.repository_root, tree)
        found.sort(key=lambda item: (scope_paths.specificity(item.matched), item.decision.updated_at), reverse=True)
        return found

    def _applicable_fast(self, path: str) -> list[ApplicableDecision] | None:
        """``applicable`` for accepted decisions from the path index, or None when it is missing or out of date.

        Only the candidate decisions are read, and each is checked again with the real matcher, so the
        result equals a full scan. Any surprise (a candidate that no longer matches) falls back to the scan.
        """
        index = path_index.PathIndex.load_fresh(self.repository_root, self.decisions.storage_dir)
        if index is None:
            return None
        found = []
        try:
            for identifier in sorted(index.candidates(path)):
                decision = self.decisions.get(identifier)
                if decision is None or decision.status != "accepted" or list(decision.scope.paths) != index.entries[identifier]:
                    return None
                matched = scope_paths.best_match(decision.scope.paths, path)
                if matched is not None:
                    found.append(ApplicableDecision(decision=decision, matched=matched))
        except Exception:
            return None
        return found

    def impact(self, decision_id: str, *, operation: Operation = "change", replacement_id: str | None = None,
               proposed_paths: list[str] | None = None, proposed_components: list[str] | None = None,
               proposed_dependencies: list[str] | None = None) -> ImpactReport:
        """Read-only impact simulation; does not authorize or persist changes."""
        with self._lock:
            decisions, edges = self._load()
            subject = self._require(decisions, decision_id)
            replacement = self._require(decisions, replacement_id).id if replacement_id is not None else None
            scope = None
            if proposed_paths is not None or proposed_components is not None:
                data = subject.scope.model_dump(mode="python")
                if proposed_paths is not None:
                    data["paths"] = proposed_paths
                if proposed_components is not None:
                    data["components"] = proposed_components
                scope = Scope.model_validate(data)
            dependencies = ([self._require(decisions, item).id for item in proposed_dependencies]
                            if proposed_dependencies is not None else None)
            return analyze_impact(decisions, edges, subject.id, operation=operation, replacement_id=replacement,
                                  proposed_scope=scope, proposed_dependencies=dependencies)

    def related(self, decision_id: str, *, relation: RelationType | str | None = None,
                direction: str = "both") -> list[RelatedDecision]:
        """Neighbours of a decision, described from that decision's point of view."""
        if direction not in ("outgoing", "incoming", "both"):
            raise ValueError("direction must be 'outgoing', 'incoming' or 'both'")
        wanted = None if relation is None else RelationType(relation)
        decisions, edges = self._load()
        decision_id = self._require(decisions, decision_id).id
        by_id = {decision.id: decision for decision in decisions}
        found: list[RelatedDecision] = []
        projections = record_projections((), (edge for edge in edges if wanted is None or edge.relation == wanted))
        for edge in incident_records(projections, decision_id, relation=wanted):
            other = by_id.get(edge.target_id if edge.source_id == decision_id else edge.source_id)
            if other is None:
                continue  # dangling edge: reported by validate(), not shown as a neighbour
            spec = relationship_spec(edge.relation)
            if spec.directionality == "undirected":
                seen, label = "undirected", edge.relation.value
            elif edge.source_id == decision_id:
                seen, label = "outgoing", edge.relation.value
            else:
                seen, label = "incoming", spec.reverse_query
            if direction == "both" or seen in (direction, "undirected"):
                found.append(RelatedDecision(decision=other, edge=edge, relation=edge.relation.value,
                                             direction=seen, label=label))
        found.sort(key=lambda item: (item.relation, item.decision.id))
        return found

    def history(self, decision_id: str) -> list[JournalEvent]:
        """Every journaled action that touched this decision, oldest first."""
        decisions, _ = self._load()
        decision_id = self._require(decisions, decision_id).id
        return [event for event in self.journal.list_all() if decision_id in event.decision_ids]

    def participants(self, decision_id: str) -> list[Participant]:
        """Everyone involved in a decision and the roles they played, earliest first.

        The person an agent was working for is listed too, with the role "sponsor".
        """
        decisions, _ = self._load()
        decision_id = self._require(decisions, decision_id).id
        everything = self.journal.list_all()
        return self.people([event for event in everything if decision_id in event.decision_ids],
                           self.known_names(everything))

    @staticmethod
    def known_names(events: Iterable[JournalEvent]) -> dict[str, str]:
        """Display names seen anywhere in the journal, by person ID."""
        return {event.actor.id: event.actor.name for event in events
                if event.actor.kind == ActorKind.HUMAN.value and event.actor.name}

    @staticmethod
    def people(events: Iterable[JournalEvent], names: dict[str, str] | None = None) -> list[Participant]:
        """Participants worked out from a list of journal events."""
        names = names or {}
        seen: dict[str, dict] = {}

        def note(label: str, kind: str, identifier: str, name: str | None, role: str, when: datetime) -> None:
            entry = seen.setdefault(label, {"kind": kind, "id": identifier, "name": name, "roles": set(),
                                            "first": when, "last": when, "actions": 0})
            entry["roles"].add(role)
            entry["name"] = entry["name"] or name
            entry["first"], entry["last"] = min(entry["first"], when), max(entry["last"], when)
            entry["actions"] += 1

        for event in events:
            if event.action == "migrate":
                continue        # a schema migration is bookkeeping: it does not make the migrator a participant
            actor = event.actor
            note(actor.label(), actor.kind, actor.id, actor.name,
                 _ROLE_BY_ACTION.get(event.action, event.action), event.timestamp)
            if actor.kind == ActorKind.AGENT.value and actor.on_behalf_of:
                note(f"human:{actor.on_behalf_of}", "human", actor.on_behalf_of, names.get(actor.on_behalf_of),
                     "sponsor", event.timestamp)
        people = [Participant(label=label, kind=entry["kind"], id=entry["id"], name=entry["name"],
                              roles=tuple(sorted(entry["roles"])), first_at=entry["first"], last_at=entry["last"],
                              actions=entry["actions"])
                  for label, entry in seen.items()]
        people.sort(key=lambda person: (person.first_at, person.label))
        return people

    def get_light(self, reference: str) -> Decision:
        """One decision by full id or unique prefix, reading just that file when the metadata index can name it.

        ``get`` loads every record; a single ``accept`` at 5,000 decisions has to stay under the write budget."""
        ref = reference.strip() if isinstance(reference, str) else reference
        index = meta_index.open_index(self.repository_root, self.decisions.storage_dir)
        if isinstance(ref, str) and index is not None and not index.bad():
            rows = index.refresh()
            wanted = ref if ref.startswith("dec_") else "dec_" + ref
            matches = [identifier for identifier in rows if identifier == wanted] or \
                      ([identifier for identifier in rows if identifier.startswith(wanted)] if len(wanted) >= 8 else [])
            if len(matches) == 1 and (record := self.decisions.read_uncached(matches[0])) is not None:
                return record
        return self.get(reference)

    def resolve(self, reference: str) -> str:
        """The full ID for a full ID or a unique prefix of one (with or without dec_)."""
        return self.get(reference).id

    def accepted_rows(self) -> list:
        return self.rows_with_status(("accepted",))

    def rows_with_status(self, statuses: tuple[str, ...]) -> list:
        """Every decision in one of ``statuses`` with just what the coverage listing reads (id, short_id, status, title, summary, scope).

        From the metadata index when it is usable (no decision file is parsed), else from the full records. A single
        ``accept`` at 5,000 decisions must stay under the write budget, so it must not load every record."""
        index = meta_index.open_index(self.repository_root, self.decisions.storage_dir)
        rows = index.refresh() if index is not None else {}
        if index is None or index.bad():
            return self.list(DecisionQuery(statuses=set(statuses), limit=1_000_000))
        found = []
        for row in rows.values():
            if row.status not in statuses:
                continue
            light = row.as_decision_like()
            light.short_id = row.id[:12]
            found.append(light)
        return found

    def overlaps_for(self, decision: Decision) -> overlap.OverlapReport:
        """Other accepted/proposed decisions sharing this decision's scope, and likely duplicates of its title."""
        from decigraph import candidates
        index = meta_index.open_index(self.repository_root, self.decisions.storage_dir)
        rows = index.refresh() if index is not None else {}
        if index is not None and not index.bad():
            # Pick the few candidates from the metadata (the same predicates, so nothing is missed), then read
            # only those decisions for the ranking.
            first = overlap.find_overlaps([row.as_decision_like() for row in rows.values()], decision.scope.paths,
                                          decision.title, components=decision.scope.components, exclude_id=decision.id, topic_for=decision)
            wanted = {found.decision.id for found in (*first.overlaps, *first.duplicates, *first.superseded)}
            retired_rows = [row.as_decision_like() for row in rows.values()
                            if row.status in candidates.RETIRED_STATUSES and row.id != decision.id]
            wanted |= set(candidates.revival_candidate_ids(decision, retired_rows)) if retired_rows else set()
            decisions = [record for identifier in sorted(wanted)
                         if (record := self.decisions.read_uncached(identifier)) is not None]
        else:
            decisions, _ = self._load()
        return overlap.find_overlaps(decisions, decision.scope.paths, decision.title,
                                     components=decision.scope.components, exclude_id=decision.id,
                                     new=decision, limit=overlap.MAX_OVERLAPS,
                                     skip_retired=self.non_merit_rejections(item.id for item in decisions if item.status == "rejected"))

    def non_merit_rejections(self, rejected_ids: Iterable[str]) -> frozenset[str]:
        """Which of these rejected decisions were rejected as a duplicate or a withdrawal (``reject --duplicate-of`` /
        ``--withdrawn``): no decision against the idea, so a later proposal of it is not a revival. Reads the one event that
        wrote each rejected file (head index), or the whole journal when there is no index."""
        from decigraph import candidates
        from decigraph.service.journal import authoritative_record_entries
        wanted = set(rejected_ids)
        if not wanted:
            return frozenset()
        # A poisoned cache or two incomparable writers must not exempt a
        # rejected decision from the revival rules.
        entries = authoritative_record_entries(self.journal.storage_dir)
        events = []
        for identifier in sorted(wanted):
            entry = entries.get(identifier)
            if entry is not None:
                path = self.journal.storage_dir / entry[0]
                event = JournalEvent.model_validate_json(path.read_text(encoding="utf-8"))
                if any(change.record_id == identifier and change.after_hash == entry[1]
                       for change in event.changes):
                    events.append(event)
        return candidates.not_on_merits(event for event in events
                                        if event.decision_ids and event.decision_ids[0] in wanted)

    def policy(self) -> DecisionPolicy:
        return DecisionPolicy.load(self.base_dir)

    def tamper_warnings(self, ids: Iterable[str] | None = None, *, show: int = 5) -> list[str]:
        """One line for each decision this service has read whose file no longer matches its newest journal event.

        Cheap: the file hashes were taken while reading, and the journal side comes from the head index (see
        ``decigraph.journal_index``). This is a local notice, not a verdict: ``decigraph verify`` and ``review`` decide.
        """
        wanted = None if ids is None else set(ids)
        hashes = {identifier: found for identifier, found in self.decisions.read_hashes.items()
                  if wanted is None or identifier in wanted}
        if not hashes:
            return []
        try:
            bad = sorted(self.journal.mismatched(hashes))
        except Exception:
            return []
        lines = [f"decision {identifier[:12]} does not match its journal: the file was changed outside DeciGraph "
                 "(run `decigraph verify`; do not rely on its text until it is checked)" for identifier in bad[:show]]
        if len(bad) > show:
            lines.append(f"{len(bad) - show} more decisions do not match their journal (run `decigraph verify`)")
        return lines

    def validate(self, *, check_files: bool = False, check_integrity: bool = False) -> ValidationReport:
        """Check the whole graph as it is on disk right now.

        "check_files" adds warnings that depend on today's date and on the working
        tree: decisions past their review date, and scope paths that no longer exist.
        "check_integrity" adds the errors `decigraph verify` reports (hand-edited or deleted records,
        a broken journal chain), so validate and verify cannot disagree.
        """
        decisions, edges = self._load()
        report = self._validate_snapshot(decisions, edges, check_files=check_files)
        if check_integrity:
            from decigraph import review as review_module
            result = review_module.verify_worktree(self.repository_root, self.base_dir.name)
            report.issues.extend(ValidationIssue(issue.code, issue.level, issue.message, tuple(issue.decision_ids))
                                 for issue in result.issues)
            if check_files:
                report.issues.sort(key=lambda item: (item.severity, item.code, item.edge_id or "", item.decision_ids))
        return report

    def _validate_snapshot(self, decisions: list[Decision], edges: list[Edge], *,
                           check_files: bool = False) -> ValidationReport:
        """Validate already captured canonical records without another storage read."""
        report = self._validator.validate(decisions, edges)
        for duplicate, twin in overlap.duplicate_pairs(decisions):
            report.issues.append(ValidationIssue(
                "duplicate_decision", "warning",
                f"Decision '{duplicate.title}' ({duplicate.short_id}) has the same title as accepted decision "
                f"{twin.short_id} and an overlapping scope; consider supersede or comment",
                (duplicate.id, twin.id)))
        if check_files:
            report.issues.extend(self._freshness_issues(decisions, self._clock().date()))
            report.issues.sort(key=lambda item: (item.severity, item.code, item.edge_id or "", item.decision_ids))
        return report

    # -------------------------------------------------------------------- helpers

    def _freshness_issues(self, decisions: list[Decision], today: date) -> list[ValidationIssue]:
        issues = []
        for decision in decisions:
            if decision.status not in ("accepted", "proposed"):
                continue
            if decision.status == "accepted" and decision.review_by is not None and decision.review_by < today:
                issues.append(ValidationIssue(
                    "review_overdue", "warning",
                    f"Decision '{decision.title}' was due for review on {decision.review_by.isoformat()}",
                    (decision.id,)))
            missing = [pattern for pattern in decision.scope.paths
                       if not scope_paths.is_glob(pattern) and scope_paths.normalize(pattern) not in ("", ".")
                       and not (self.repository_root / scope_paths.normalize(pattern)).exists()]
            if missing:
                issues.append(ValidationIssue(
                    "scope_path_missing", "warning" if decision.status == "accepted" else "info",
                    f"Decision '{decision.title}' covers paths that "
                    + ("no longer exist" if decision.status == "accepted" else "do not exist yet")
                    + f": {', '.join(missing)}",
                    (decision.id,)))
        return issues

    @staticmethod
    def _text_score(decision: Decision, tokens: list[str]) -> tuple[int, int]:
        fields = (
            (5, decision.title),
            (4, " ".join([*decision.scope.tags, *decision.scope.components])),
            (3, decision.summary),
            (2, " ".join(decision.scope.paths)),
            (1, " ".join([decision.context, decision.rationale, *decision.consequences,
                          *[f"{option.name} {option.description} {option.rejected_reason}"
                            for option in decision.alternatives]])),
        )
        indexed = [(weight, _words(text)) for weight, text in fields]
        matched = score = 0
        for token in tokens:
            best = max((weight for weight, words in indexed if any(word.startswith(token) for word in words)),
                       default=0)
            if best:
                matched += 1
                score += best
        return matched, score

    @staticmethod
    def _matches_query(decision: Decision, query: DecisionQuery) -> bool:
        if query.statuses and decision.status not in {getattr(s, "value", s) for s in query.statuses}:
            return False
        if query.tags and not set(query.tags).issubset(decision.scope.tags):
            return False
        if query.component and query.component not in decision.scope.components:
            return False
        if query.path:
            wanted = scope_paths.normalize(query.path)
            # Either the decision covers the path asked about, or it lives below that folder.
            if not any(scope_paths.covers(pattern, wanted)
                       or scope_paths.normalize(pattern).startswith(wanted + "/")
                       for pattern in decision.scope.paths):
                return False
        return True

    @staticmethod
    def _withdraws_own_proposal(action: str, actor: Actor, decision: Decision) -> bool:
        """AF5: a person may reject or deprecate a PROPOSAL they made themselves even if they are no longer an approver."""
        if action not in ("reject", "deprecate") or actor.kind != ActorKind.HUMAN.value or decision.status != "proposed":
            return False
        proposer = (decision.proposed_by or "").lower()
        principal = (decision.proposed_for or "").lower()
        if not principal and proposer.startswith("human:"):
            principal = proposer[len("human:"):]
        return proposer == actor.label() or (bool(principal) and principal == actor.principal())

    def _begin(self, action: str, actor: Actor, *references: str, own_withdrawal: bool = False) -> LazyGraph:
        """Start of every write action: permission check, then the graph as a write needs it.

        When the action names decisions that do not exist, "does not exist" is reported
        in preference to a permission refusal: there is nothing to be refused on.
        """
        self._policy = DecisionPolicy.load(self.base_dir)
        try:
            self._policy.check(action, actor)
        except PolicyViolation:
            if references:
                graph = self._open_graph()
                for reference in references:
                    found = graph.get(reference)
                    if own_withdrawal and len(references) == 1 and self._withdraws_own_proposal(action, actor, found):
                        return graph
            raise
        return self._open_graph()

    def _open_graph(self) -> LazyGraph:
        """Every decision id and edge, with decision files opened only when an action asks for them.

        Rules cannot be checked against a partly-readable graph, so a file that does not parse still stops the
        write and is named. The metadata index (``decigraph.meta_index``) tells which files do not parse without
        reading the ones that have not changed; without it (caching off) every file is read, as before.
        """
        index = meta_index.open_index(self.repository_root, self.decisions.storage_dir)
        if index is not None:
            rows = index.refresh()
            edges = None if index.bad() else self._read_edges()
            if edges is not None:
                return LazyGraph(set(rows), edges, self.decisions.read_uncached, self._require)
        decisions, edges = self._load()                    # strict: raises naming every unreadable file
        return LazyGraph({item.id for item in decisions}, edges, self.decisions.read_uncached, self._require,
                         loaded={item.id: item for item in decisions})

    def _read_edges(self) -> list[Edge] | None:
        """All edge files, or None when one does not parse (the strict load then reports it)."""
        edges: list[Edge] = []
        for path in sorted(self.edges.storage_dir.glob("edge_*.json")):
            try:
                record = self.edges.get(path.stem)
            except (RepositoryError, ValueError):
                return None
            if record is not None:
                edges.append(record)
        return edges

    def _rebuild_graph_index(self, edges: dict[str, Edge]) -> None:
        """Regenerate graph.json; from the metadata index when there is one, so no decision file is parsed."""
        index = meta_index.open_index(self.repository_root, self.decisions.storage_dir)
        if index is None:
            self._builder.build()
            return
        rows = index.refresh()
        if index.bad():
            self._builder.build()
            return
        self._builder.build(
            rows={stem: {"title": row.title, "status": row.status, "revision": row.revision} for stem, row in rows.items()},
            edges=list(edges.values()))

    def _load(self) -> GraphState:
        """Read every record.

        Rules cannot be checked against a partly-loaded graph, so any unparseable
        file raises RepositoryUnreadable naming all of them.
        """
        decisions: list[Decision] = []
        edges: list[Edge] = []
        unreadable: list[Path] = []
        too_new: SchemaTooNew | None = None
        reasons: dict[Path, str] = {}
        for repository, pattern, records in (
            (self.decisions, "dec_*.md", decisions),
            (self.edges, "edge_*.json", edges),
        ):
            for path in sorted(repository.storage_dir.glob(pattern)):
                try:
                    record = repository.get(path.stem)
                except SchemaTooNew as error:
                    too_new = too_new or error
                    continue
                except (RepositoryError, ValueError):
                    unreadable.append(path)
                    try:
                        text = path.read_text(encoding="utf-8")
                    except (OSError, UnicodeDecodeError):
                        text = None
                    reasons[path] = unreadable_reason(text, "decision" if pattern.startswith("dec_") else "edge")
                    continue
                if record is not None:
                    records.append(record)
        index_cache.flush(self.repository_root, prune=True)
        if too_new:
            raise too_new
        if unreadable:
            raise RepositoryUnreadable(unreadable, reasons)
        return decisions, edges

    @staticmethod
    def _require(decisions: Iterable[Decision], reference: str) -> Decision:
        """Look up by full ID, or by a unique prefix of at least four hex characters."""
        if isinstance(reference, str):
            reference = reference.strip()
            if DECISION_ID_PATTERN.fullmatch(reference):
                for decision in decisions:
                    if decision.id == reference:
                        return decision
            elif (prefix := _ID_PREFIX.fullmatch(reference)) is not None:
                start = "dec_" + prefix.group(1)
                matches = [decision for decision in decisions if decision.id.startswith(start)]
                if len(matches) == 1:
                    return matches[0]
                if len(matches) > 1:
                    raise InvalidAction(_prefix_problem(reference, matches))
            elif (short := _SHORT_PREFIX.fullmatch(reference)) is not None:
                matches = [decision for decision in decisions if decision.id.startswith("dec_" + short.group(1))]
                if matches:
                    raise InvalidAction(_prefix_problem(reference, matches))
            found = alias_matches(decisions, reference)
            if len(found) == 1:
                return found[0]
            if len(found) > 1:
                raise InvalidAction(_alias_problem(reference, found))
        raise NotFound(f"Decision {reference!r} does not exist")

    def _expand(self, decisions: Iterable[Decision], reference: str) -> str:
        """Full ID when the reference names a known decision; otherwise the text as given."""
        try:
            return self._require(decisions, reference).id
        except NotFound:
            return reference

    def _signoff_changes(self, action: str, actor: Actor, note: str) -> Callable[[Decision, datetime], dict]:
        """The per-decision rules of a person's accept/approve: state, repeat approval, self-approval, approvals needed."""
        def changes(current: Decision, now: datetime) -> dict:
            self._require_status(action, current, {"proposed"})
            if any(signoff.by.lower() == actor.label() for signoff in current.approvals):
                raise InvalidAction(f"{actor.id} has already approved decision {current.id}")
            self._refuse_self_approval(current, actor)
            approvals = [*[signoff.model_dump(mode="python") for signoff in current.approvals],
                         {"by": actor.label(), "name": actor.name, "at": now, "note": note,
                          "content_hash": current.text_digest()}]
            # A decision that is proposed yet already carries an approval was sent back by a guarded `correct`
            # (H24): the corrector's approval alone must not accept the corrected text.
            if len(approvals) < max(self._policy.required_approvals, 2 if current.approvals else 1):
                return {"approvals": approvals}
            return {"approvals": approvals, "status": "accepted", "decided_by": actor.label(),
                    "decided_at": now, "approval": {"mode": "human"}}
        return changes

    def _bulk_note(self, note: str, count: int) -> str:
        """The journal note of a bulk accept/approve: a marker (``[bulk: true n=N]``) review and verify can count, then the
        person's own note. One decision on its own is not a bulk action."""
        return f"{self.BULK_SIGNOFF_MARK}{count}] {note}".rstrip() if count > 1 else note

    def sign_off_many(self, action: str, references: Iterable[str], *, actor: Actor, note: str = "",
                      skip_legacy: Iterable[str] = ()) -> BulkSignOff:
        """H50: one person accepts or approves many proposals in one lock, one unit of work, one event per decision.

        Every decision is judged on its own by the very rules a single ``accept``/``approve`` applies (approvers list,
        ``path_approvers`` for its scope, self-approval, an earlier approval of yours, its state); one that fails is
        SKIPPED with its reason and the rest still go through. People only: an agent's accept is a different, flagged
        act and stays a single-decision command. ``skip_legacy`` names the decisions (full ids) chosen by a rule rather
        than by name: when one of them was imported with a Rejected / Deprecated / Superseded legacy status
        (``legacy-status:`` tag) it is skipped too.
        """
        if action not in ("accept", "approve"):
            raise InvalidAction(f"cannot {action} in bulk")
        if actor.kind != ActorKind.HUMAN.value:
            raise PolicyViolation(f"Only a person can {action} decisions in bulk; an agent {action}s one decision at a "
                                  "time (and its accept stays flagged until a person confirms it)")
        with self._lock:
            before = self._begin(action, actor)
            rule = self._signoff_changes(action, actor, note)
            now = self._clock()
            revised: list[Decision] = []
            skipped: list[SkippedDecision] = []
            seen: set[str] = set()
            rule_chosen = set(skip_legacy)
            for reference in references:
                try:
                    current = before.get(reference)
                except (NotFound, InvalidAction) as error:
                    skipped.append(SkippedDecision(reference, "", str(error)))
                    continue
                if current.id in seen:
                    continue
                seen.add(current.id)
                try:
                    if current.id in rule_chosen and (why := importer.legacy_skip_reason(current)):
                        raise InvalidAction(why)
                    self._policy.check_scope(action, actor, current.scope)
                    revised.append(self._revise(current, now, **rule(current, now)))
                except (PolicyViolation, InvalidAction) as error:
                    skipped.append(SkippedDecision(current.id, current.title, str(error)))
                except ValidationError as error:
                    skipped.append(SkippedDecision(current.id, current.title, describe_validation_error(error)))
            warnings: list[ValidationIssue] = []
            event = None
            if revised:
                try:
                    result = self._apply(action, actor, now, before=before, put_decisions=revised,
                                         note=self._bulk_note(note, len(revised)),
                                         bulk=len(revised) > 20, one_event_each=True)
                    warnings, event = result.warnings, result.event
                except GraphRuleViolation:
                    # A graph rule refused the batch: find which decisions cause it, one by one.
                    kept: list[Decision] = []
                    for decision in revised:
                        try:
                            result = self._apply(action, actor, now, before=before, put_decisions=[decision],
                                                 note=self._bulk_note(note, len(revised)))
                            kept.append(decision)
                            warnings += result.warnings
                            event = result.event
                        except GraphRuleViolation as error:
                            skipped.append(SkippedDecision(decision.id, decision.title, str(error)))
                    revised = kept
            return BulkSignOff(action, revised, skipped, event, warnings)

    def retire_many(self, action: str, references: Iterable[str], *, actor: Actor, reason: str) -> BulkSignOff:
        """One person rejects (proposals) or deprecates (proposed, accepted or rejected decisions) many decisions in one
        lock and one unit of work, one event each. Every decision is judged on its own by the rules of a single
        ``reject``/``deprecate`` (state, ``path_approvers`` for its scope); one that fails is SKIPPED with its reason."""
        if action not in ("reject", "deprecate"):
            raise InvalidAction(f"cannot {action} in bulk")
        allowed = {"proposed"} if action == "reject" else {"proposed", "accepted", "rejected"}
        with self._lock:
            before = self._begin(action, actor)
            self._require_reason(action, reason)
            now = self._clock()
            revised: list[Decision] = []
            skipped: list[SkippedDecision] = []
            seen: set[str] = set()
            for reference in references:
                try:
                    current = before.get(reference)
                except (NotFound, InvalidAction) as error:
                    skipped.append(SkippedDecision(reference, "", str(error)))
                    continue
                if current.id in seen:
                    continue
                seen.add(current.id)
                try:
                    self._policy.check_scope(action, actor, current.scope)
                    self._require_status(action, current, allowed)
                    if (action == "deprecate" and current.status == "accepted" and self._policy.retire_requires_quorum
                            and self._policy.required_approvals > 1):
                        raise InvalidAction(
                            f"retire_requires_quorum: retiring an accepted decision needs {self._policy.required_approvals} "
                            f"people; run `decigraph deprecate {current.short_id} --reason ...` on it by id (each person once)")
                    update = ({"status": "rejected", "decided_by": actor.label(), "decided_at": now,
                               "approval": {"mode": actor.kind}} if action == "reject" else {"status": "deprecated"})
                    revised.append(self._revise(current, now, **update))
                except (PolicyViolation, InvalidAction) as error:
                    skipped.append(SkippedDecision(current.id, current.title, str(error)))
                except ValidationError as error:
                    skipped.append(SkippedDecision(current.id, current.title, describe_validation_error(error)))
            warnings: list[ValidationIssue] = []
            event = None
            if revised:
                result = self._apply(action, actor, now, before=before, put_decisions=revised, note=reason,
                                     bulk=len(revised) > 20, one_event_each=True)
                warnings, event = result.warnings, result.event
            return BulkSignOff(action, revised, skipped, event, warnings)

    def _sign_off(self, action: str, decision_id: str, actor: Actor, expected_revision: int | None,
                  note: str) -> ActionResult:
        """A person approves; the decision is accepted once enough people have."""
        def changes(current: Decision, now: datetime) -> dict:
            return self._signoff_changes(action, actor, note)(current, now)

        with self._lock:
            result = self._change_decision(action, decision_id, actor, expected_revision, changes, note)
            decision = result.decisions[0]
            if decision.status == "proposed":
                needed = self._policy.required_approvals
                result.warnings.append(ValidationIssue(
                    "awaiting_approvals", "warning",
                    f"{len(decision.approvals)} of {needed} approvals recorded; the decision stays proposed",
                    (decision.id,)))
            elif decision.status == "accepted":
                self._pending_supersede_hint(result, decision)
            return result

    def _pending_supersede_hint(self, result: ActionResult, decision: Decision) -> None:
        """H54: a replacement linked `supersedes` while it was proposed retires nothing by itself; say what is left."""
        graph = self._open_graph()                       # lazy: only the decisions an edge points at are opened
        for edge in graph.edges:
            if edge.relation is not RelationType.SUPERSEDES or edge.source_id != decision.id:
                continue
            old = graph.find(edge.target_id)
            if old is not None and old.status == "accepted":
                result.warnings.append(ValidationIssue(
                    "supersede_pending", "warning",
                    f"'{decision.title}' is accepted and is linked as superseding '{old.title}', which is still "
                    f"accepted. Retire it now: decigraph supersede {old.short_id} --with {decision.short_id}",
                    (decision.id, old.id)))

    def may_approve(self, decision: Decision, actor: Actor, policy: DecisionPolicy | None = None) -> bool:
        """Could this actor approve this proposed decision right now? (Never your own proposal; used by `status`.)

        Answers from the approvers list, path_approvers, agent rules, authorship and earlier sign-offs, without
        writing anything. Cheap enough to ask once per proposal.
        """
        policy = policy or self._policy
        if decision.status != "proposed":
            return False
        label = actor.label()
        if any(signoff.by.lower() == label for signoff in decision.approvals):
            return False
        proposer = (decision.proposed_by or "").lower()
        principal = (decision.proposed_for or "").lower()
        if not principal and proposer.startswith("human:"):
            principal = proposer[len("human:"):]
        if proposer == label or (principal and principal == actor.principal()):
            return False
        try:
            policy.check("accept", actor)
            policy.check_scope("accept", actor, decision.scope)
        except PolicyViolation:
            return False
        return True

    def _refuse_self_approval(self, decision: Decision, actor: Actor) -> None:
        """Refuse when the actor is, or acts for the same person as, the proposer."""
        if self._policy.allow_self_approval:
            return
        proposer = (decision.proposed_by or "").lower()
        proposer_principal = (decision.proposed_for or "").lower()
        if not proposer_principal and proposer.startswith("human:"):
            proposer_principal = proposer[len("human:"):]          # records written before proposed_for existed
        if proposer == actor.label() or (proposer_principal and proposer_principal == actor.principal()):
            raise PolicyViolation(
                "This project does not let anyone approve their own proposals (allow_self_approval is false). "
                "Fix: ask another person listed under approvers to run the same command")

    def _change_decision(self, action: str, decision_id: str, actor: Actor, expected_revision: int | None,
                         changes: Callable[[Decision, datetime], dict], note: str) -> ActionResult:
        """Shared shape of every single-decision action.

        Checks run in a fixed order: permission, load, existence, revision, then the
        action's own state rules (inside "changes", which raises InvalidAction).
        """
        with self._lock:
            before = self._begin(action, actor, decision_id, own_withdrawal=True)
            current = before.get(decision_id)
            if not self._withdraws_own_proposal(action, actor, current):
                self._policy.check_scope(action, actor, current.scope)
            if expected_revision is not None and current.revision != expected_revision:
                raise RevisionConflict(
                    f"Decision {current.short_id} changed since revision {expected_revision} (now {current.revision}); "
                    "re-read and retry")
            now = self._clock()
            update = changes(current, now)
            try:
                revised = self._revise(current, now, **update)
            except ValidationError as error:
                raise InvalidAction(describe_validation_error(error)) from None
            return self._apply(action, actor, now, before=before, put_decisions=[revised], note=note)

    @staticmethod
    def _revise(current: Decision, now: datetime, **changes) -> Decision:
        """A validated copy with the changes applied and the revision bumped."""
        return Decision.model_validate({
            **current.model_dump(mode="python"), **changes,
            "schema_version": SCHEMA_VERSION, "revision": current.revision + 1,
            # Never move backwards: the record may come from a machine whose clock runs ahead.
            "updated_at": max(now, current.updated_at),
        })

    @staticmethod
    def _require_status(action: str, decision: Decision, allowed: set[str]) -> None:
        if decision.status not in allowed:
            fix = ""
            if action == "correct":
                fix = (" Fix: change a proposal with `decigraph amend`; an accepted decision is the only one `correct` "
                       "can fix; a rejected, deprecated or superseded one is history, so record a new decision "
                       "(`decigraph propose`) instead")
            raise InvalidAction(
                f"Cannot {action} decision {decision.id}: it is {decision.status} "
                f"(allowed from: {', '.join(sorted(allowed))}).{fix}")

    @staticmethod
    def _linkable_relation(relation: RelationType | str, *, allow_pending_supersedes: bool = False) -> RelationType:
        try:
            relation = relation if isinstance(relation, RelationType) else RelationType(relation)
        except ValueError:
            known = ", ".join(item.value for item in RelationType if item is not RelationType.SUPERSEDES)
            raise InvalidAction(f"Unknown relationship type {relation!r}; use one of: {known}") from None
        if relation is RelationType.SUPERSEDES and not allow_pending_supersedes:
            # The edge and the old decision's status must change together.
            raise InvalidAction("supersedes relationships are managed only through supersede()")
        return relation

    def _refuse_cycle(self, edges: list[Edge], candidate: Edge) -> None:
        """Explicit check: the before/after diff alone can miss a second cycle in one relation."""
        path = self._validator.would_create_cycle(edges, candidate)
        if path:
            relation = candidate.relation.value
            message = f"This would create a cycle in the {relation} graph: " + " -> ".join(path)
            raise GraphRuleViolation(message, [ValidationIssue(
                code=f"{relation}_cycle", severity="error", message=message,
                decision_ids=tuple(path[:-1]), edge_id=candidate.edge_id, cycle_path=tuple(path))])

    @staticmethod
    def _require_reason(action: str, reason: str) -> None:
        if not isinstance(reason, str) or not reason.strip():
            raise InvalidAction(f'--reason "why" is required to {action} a decision (decigraph {action} ... --reason "typo")')

    def _apply(self, action: str, actor: Actor, now: datetime, *, before: LazyGraph,
               put_decisions: Iterable[Decision] = (), put_edges: Iterable[Edge] = (),
               remove_edges: Iterable[Edge] = (), note: str = "", about: Iterable[str] = (),
               bulk: bool = False, one_event_each: bool = False) -> ActionResult:
        """The one write path: check the proposed state, then commit records + journal together.

        "about" names decisions the action concerns without changing them.
        """
        put_decisions, put_edges, remove_edges = list(put_decisions), list(put_edges), list(remove_edges)
        from decigraph.identity import ENV_ACTOR_MARK, env_actor_override
        if env_actor_override(actor) and ENV_ACTOR_MARK not in note:
            note = f"{note} {ENV_ACTOR_MARK}".strip()
        old_edges = {edge.edge_id: edge for edge in before.edges}
        new_edges = {**old_edges, **{edge.edge_id: edge for edge in put_edges}}
        for edge in remove_edges:
            new_edges.pop(edge.edge_id, None)

        # Only the decisions this action touches can gain or lose a problem: the ones it writes and the ends of the
        # edges it adds or removes. Everything else is unchanged, so its problems are neither new nor fixed.
        touched = dict.fromkeys([decision.id for decision in put_decisions]
                                + [end for edge in (*put_edges, *remove_edges) for end in (edge.source_id, edge.target_id)])
        old_decisions = {identifier: found for identifier in touched if (found := before.find(identifier)) is not None}
        new_decisions = {**old_decisions, **{decision.id: decision for decision in put_decisions}}

        # Refuse anything that adds a *new* error. Problems that were already there
        # (e.g. from a messy merge) must not block unrelated work.
        before_report = self._validator.validate(list(old_decisions.values()), before.edges, known_ids=before.ids)
        after_report = self._validator.validate(list(new_decisions.values()), list(new_edges.values()),
                                                known_ids=before.ids | set(new_decisions))
        new_errors = after_report.new_errors_since(before_report)
        if new_errors:
            raise GraphRuleViolation(
                f"{action} refused: " + "; ".join(issue.message for issue in new_errors), new_errors)
        known_warnings = {_issue_key(issue) for issue in before_report.warnings}
        warnings = [issue for issue in after_report.warnings if _issue_key(issue) not in known_warnings]

        # Render every file first: after_hash is the hash of exactly these bytes.
        decision_texts = {decision.id: render_markdown(decision) for decision in put_decisions}
        edge_texts = {edge.edge_id: serialize_edge(edge) for edge in put_edges}

        changes: list[RecordChange] = []
        for decision in put_decisions:
            previous = old_decisions.get(decision.id)
            vote = None
            if actor.kind == "human" and action in {"approve", "accept", "correct", "supersede"}:
                signoff = next((s for s in decision.approvals if s.by.lower() == actor.label() and s.at == now), None)
                if signoff is not None and decision.status in {"proposed", "accepted"}:
                    wording = action == "correct" and previous is not None and previous.status == decision.status == "accepted" \
                        and note.startswith("wording-only: ")
                    vote = VoteBinding(digest=decision.text_digest(), at=signoff.at,
                                       before_text=previous.text_fields() if wording else None,
                                       after_text=decision.text_fields() if wording else None)
            changes.append(RecordChange(
                record_id=decision.id, kind="decision", change="updated" if previous else "created",
                before_revision=previous.revision if previous else None, after_revision=decision.revision,
                before_status=previous.status if previous else None, after_status=decision.status,
                after_hash=content_hash(decision_texts[decision.id]), vote=vote,
            ))
        for edge in put_edges:
            changes.append(RecordChange(record_id=edge.edge_id, kind="edge",
                                        change="updated" if edge.edge_id in old_edges else "created",
                                        after_hash=content_hash(edge_texts[edge.edge_id])))
        for edge in remove_edges:
            changes.append(RecordChange(record_id=edge.edge_id, kind="edge", change="deleted"))

        touched_edges = [*put_edges, *remove_edges]
        decision_ids = list(dict.fromkeys(
            [decision.id for decision in put_decisions] + list(about)
            + [endpoint for edge in touched_edges for endpoint in (edge.source_id, edge.target_id)]))
        # The per-decision chain hangs off the event's primary decision (decision_ids[0]).
        # The action lock is held, so no other writer can slip an event in before ours.
        events: list[JournalEvent] = []
        if one_event_each:
            # Bulk accept/approve: exactly the event a single action would write, once per decision.
            heads = self.journal.previous_hashes(decision.id for decision in put_decisions)
            for position, decision in enumerate(put_decisions):
                events.append(JournalEvent(
                    timestamp=now + timedelta(microseconds=position), actor=actor, action=action,
                    decision_ids=[decision.id], note=note, prev_hash=heads[decision.id],
                    changes=[change for change in changes if change.record_id == decision.id]))
        else:
            # Bind all participating streams for ordinary relationship updates
            # as well as multi-record lifecycle transactions. A dangling-edge
            # cleanup can reference an endpoint that never had a journal;
            # do not manufacture a root for that endpoint.
            lifecycle_binding = len(decision_ids) > 1 and (action == "supersede" or len(put_decisions) > 1)
            relationship_binding = len(decision_ids) > 1 and bool(touched_edges) and not put_decisions
            heads = self.journal.previous_hashes(
                decision_ids if lifecycle_binding or relationship_binding else decision_ids[:1])
            bind_streams = lifecycle_binding or (relationship_binding and all(heads.values()))
            created = {change.record_id for change in changes
                       if change.kind == "decision" and change.change == "created"}
            for identifier in created:
                if heads.get(identifier) is not None:
                    raise InvalidAction(f"Cannot create {identifier}: existing journal history; restore the record")
            if bind_streams:
                for identifier, head in heads.items():
                    if (head is None) != (identifier in created):
                        raise InvalidAction(f"Cannot bind supersession stream {identifier}: missing or unexpected history")
            events.append(JournalEvent(
                **({"schema_version": "1.3",
                    "stream_parents": {identifier: (head,) if head else () for identifier, head in heads.items()}}
                   if bind_streams else {}),
                timestamp=now, actor=actor, action=action, decision_ids=decision_ids,
                edge_ids=[edge.edge_id for edge in touched_edges], changes=changes, note=note,
                prev_hash=heads.get(decision_ids[0]) if decision_ids else None,
            ))
        event = events[-1]

        unit = UnitOfWork(bulk=bulk)
        for decision in put_decisions:
            unit.write(self.decisions.path_for(decision.id), decision_texts[decision.id])
        for edge in put_edges:
            unit.write(self.edges.path_for(edge.edge_id), edge_texts[edge.edge_id])
        for edge in remove_edges:
            unit.delete(self.edges.path_for(edge.edge_id))
        for item in events:
            unit.write(self.journal.path_for(item), serialize_event(item))
        unit.commit()

        # The records and the journal are saved at this point. graph.json is only a
        # generated cache, so a failure to rebuild it is reported, not raised.
        try:
            self._rebuild_graph_index(new_edges)
        except Exception as error:
            warnings.append(ValidationIssue(
                "index_rebuild_failed", "warning",
                f"{action} was saved, but graph.json could not be rebuilt ({error}); "
                "it will be rebuilt by the next action"))
        return ActionResult(
            action=action, decisions=put_decisions, edges=put_edges,
            removed_edges=[edge.edge_id for edge in remove_edges], event=event, warnings=warnings,
        )
