"""Derive formal snapshots from canonical decision records, never caller IDs.

The pure projection is not an authorization check. The committed adapter
pins one Git object and checks its journal/approval evidence before export.
External platform review remains separate. Historical local policy replay is pinned to the same ref.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from decigraph.formal_model import Snapshot, DecisionCoverage
from decigraph.schema import Decision
from decigraph.graph.models import Edge
from decigraph.formal_solver import CompileError


def snapshot_from_decisions(decisions, *, hypothetical=None) -> Snapshot:
    """All effective accepted records, even without graph links.

    Historical and proposed decisions do not constrain the effective system.
    Unformalized accepted decisions still contribute incomplete coverage.
    """
    records = list(decisions)
    hypothetical = hypothetical or {}
    if not set(hypothetical) <= {d.id for d in records}:
        raise CompileError("unknown hypothetical decision")
    if len({d.id for d in records}) != len(records):
        raise CompileError("duplicate decision identity")
    symbols, constraints, coverage = {}, [], []
    for decision in sorted(records, key=lambda d: d.id):
        changed = decision.id in hypothetical
        status, formal = hypothetical.get(decision.id, (decision.status, decision.formalization))
        revision = decision.revision + int(changed)
        if status != "accepted":
            continue
        if formal is None:
            coverage.append(DecisionCoverage(decision_id=decision.id, revision=revision,
                                             coverage="unformalized"))
            continue
        # A caller's reviewed label is not a human approval. Agent acceptance
        # and legacy/absent digest bindings cannot establish complete coverage.
        human_bound = (not changed and decision.approval is not None and decision.approval.mode == "human"
                       and any(s.content_hash == decision.text_digest() for s in decision.approvals))
        level = formal.coverage if human_bound else "partial"
        coverage.append(DecisionCoverage(decision_id=decision.id, revision=revision,
                                         coverage=level))
        for symbol in formal.symbols:
            canonical = symbol.model_copy(update={"choices": tuple(sorted(symbol.choices))})
            previous = symbols.get(symbol.name)
            if previous is not None and previous != canonical:
                raise CompileError(f"inconsistent shared symbol declaration: {symbol.name}")
            symbols[symbol.name] = canonical
        constraints.extend(c.bind(decision.id, revision) for c in formal.constraints)
    return Snapshot(decisions=tuple(coverage),
                    symbols=tuple(symbols[name] for name in sorted(symbols)),
                    constraints=tuple(sorted(constraints, key=lambda c: c.id)))


@dataclass(frozen=True)
class CommittedSnapshot:
    commit: str
    snapshot: Snapshot
    decision_hashes: dict[str, str]
    policy_warnings: tuple[str, ...]
    decisions: tuple[Decision, ...] = field(repr=False)
    edges: tuple[Edge, ...] = field(repr=False)

    def provenance(self):
        return {"source": "committed_repository", "commit": self.commit,
                "decision_hashes": dict(self.decision_hashes),
                "journal_integrity": "checked",
                "historical_policy_replay": "checked_with_warnings" if self.policy_warnings else "checked",
                "policy_warning_codes": list(self.policy_warnings),
                "external_authorization": "not_established",
                "authoritative": False}


def read_committed_snapshot(root: str | Path, ref: str = "HEAD",
                            directory: str = ".decisions") -> CommittedSnapshot:
    """Pin ref and check exact record bytes and approval evidence at that ref.

    This is local integrity verification, not an assertion of platform
    authorization or authenticity against a malicious repository owner.
    """
    from decigraph import gitio, review, verify, quorum, approval_evidence
    from decigraph.graph.validation import GraphValidator
    from decigraph.merge_evidence import MergeEvidence
    from decigraph.service.policy import DecisionPolicy

    root = Path(root)
    review.check_ref(ref)
    # Policy and approval replay depend on ancestry that a shallow clone may
    # omit, even when all current decision and journal files are present.
    if gitio.run(root, "rev-parse", "--is-shallow-repository").strip() != "false":
        raise CompileError("shallow repository history cannot establish committed provenance")
    commit = gitio.run(root, "rev-parse", "--verify", f"{ref}^{{commit}}").strip()
    state = review.state_at(root, commit, directory)
    if state.unreadable or state.conflicted or state.stray or state.duplicate_events:
        raise CompileError("repository contains unreadable, conflicted, stray or duplicate journal records")
    if not state.decisions:
        raise CompileError("no committed decision records")
    policy_text = review._config_text(root, commit, directory)
    if policy_text is None:
        if review._config_exists(root, commit, directory):
            raise CompileError("committed policy cannot be read")
        policy = DecisionPolicy()
    else:
        policy = DecisionPolicy.parse(policy_text)
    events = state.hashed_events()
    lookup = approval_evidence.snapshot_lookup(root, directory, commit, states=(state,))
    history = quorum.policy_history(root, directory, commit, defaults_before_first=True)
    evidence = MergeEvidence(lookup, policy.required_approvals, historical_policy=lambda: history)
    titles = {d.id: d.title for d in state.decisions.values()}
    checked = verify.verify_history(events, state.decision_hashes, titles,
                                    state.unreadable, sorted(state.stray), policy.clock_skew,
                                    statuses=review._statuses(state), evidence=evidence)
    issues = [*checked.issues, *verify.approval_issues(state.decisions),
              *verify.edge_issues(state.edges, state.edge_hashes, events, titles),
              *quorum.check_accepted(state.decisions, state.events, policy,
                                     required_at=quorum.required_history(root, directory, commit),
                                     policy_at=history, approval_lookup=lookup,
                                     event_hashes=state.event_hashes).issues]
    replay = review.replay_issues(root, directory, state, policy, ref=commit)
    issues.extend(replay)
    graph = GraphValidator().validate(list(state.decisions.values()), list(state.edges.values()))
    errors = sorted({issue.code for issue in issues if issue.level == "error"} |
                    {issue.code for issue in graph.issues if issue.severity == "error"})
    if errors:
        raise CompileError("committed repository integrity failed: " + ", ".join(errors))
    # A legacy hashless record or an unresolved current record cannot become
    # trusted merely because the general verifier reports it as unverified.
    index = verify.changes_index(events)
    for decision in state.decisions.values():
        if decision.status == "accepted" and verify.check_record(
                events, decision.id, state.decision_hashes.get(decision.id), index) != "ok":
            raise CompileError(f"accepted decision lacks current journal hash evidence: {decision.id}")
    snapshot = snapshot_from_decisions(state.decisions.values())
    return CommittedSnapshot(commit, snapshot,
                             {d.decision_id: state.decision_hashes[d.decision_id] for d in snapshot.decisions},
                             tuple(sorted({issue.code for issue in replay if issue.level == "warning"})),
                             tuple(state.decisions.values()), tuple(state.edges.values()))
