"""Integrity checks on decision files against the journal. Pure functions: no Git, no disk.

Journal schema 1.1 records, for every decision file an event wrote, the content hash of
that file (``after_hash``). The newest event that wrote a decision must name the hash the
file has now; anything else means the file was edited by hand or the journal was altered.

Events written before schema 1.1 ("legacy", schema_version 1.0) carry no hashes. They are
never failures: they are skipped and counted as unverified.
"""
from __future__ import annotations

import re

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from decigraph.service.journal import JournalEvent, RecordChange
from decigraph.graph.journal import ChainTopology, HashLineage, kept_event_ids


SETTLED_TEXT = ("`decigraph repair` already recorded this merge as settled (journaled merge events); the note "
                "stays as history and needs no action.")


@dataclass(frozen=True)
class Issue:
    code: str
    level: str  # "error" or "warning"
    message: str
    decision_ids: tuple[str, ...] = ()
    path: str | None = None


@dataclass(frozen=True)
class HashedEvent:
    """A journal event together with the content hash of its own file."""
    event: JournalEvent
    file_hash: str

    @property
    def primary(self) -> str | None:
        return self.event.decision_ids[0] if self.event.decision_ids else None

    @property
    def legacy(self) -> bool:
        return self.event.schema_version == "1.0"


def causal_snapshot(events: list[HashedEvent]):
    from decigraph.graph.causal_journal import CausalEvent, CausalJournal
    return CausalJournal(CausalEvent(item.file_hash, item.event.event_id,
        item.event.stream_bindings()) for item in events)


def causal_group(group: list[HashedEvent], primary: str):
    from decigraph.graph.causal_journal import CausalEvent, CausalJournal
    return CausalJournal(CausalEvent(item.file_hash, item.event.event_id,
        {primary: item.event.parents_for(primary)}) for item in group)


def ordered(events: list[HashedEvent]) -> list[HashedEvent]:
    """Causal order for unambiguous primary chains.

    Interleaving between unrelated streams is for presentation only. The
    existing fork-specific verifier is retained during the migration; it must
    be replaced with explicit multi-parent evidence before merge readiness.
    Malformed groups remain available to the diagnostics below.
    """
    from decigraph.graph.causal_journal import CausalHistoryError

    result = sorted(events, key=lambda item: (item.event.timestamp, item.event.event_id))
    if any(item.event.stream_parents is not None for item in events):
        try:
            graph = causal_snapshot(events)
            by_hash = {item.file_hash: item for item in events}
            return [by_hash[digest] for digest in graph.ordered_hashes(
                key=lambda digest: (by_hash[digest].event.timestamp, by_hash[digest].event.event_id))]
        except CausalHistoryError:
            return result  # diagnostics independently reject malformed topology
    positions: dict[str, list[int]] = {}
    for index, item in enumerate(result):
        if item.primary:
            positions.setdefault(item.primary, []).append(index)
    for primary, slots in positions.items():
        if len(slots) < 2:
            continue
        group = [result[index] for index in slots]
        # The common case is already a complete linear chain. Prove that
        # directly from exact hashes and unique event identities; don't build
        # thousands of tiny graphs just to reproduce the same ordering.
        if (all(item.event.join_parents is None for item in group)
                and group[0].event.prev_hash is None
                and len({item.file_hash for item in group}) == len(group)
                and len({item.event.event_id for item in group}) == len(group)
                and all(child.event.prev_hash == parent.file_hash
                        for parent, child in zip(group, group[1:]))):
            continue
        try:
            graph = causal_group(group, primary)
            if len(graph.heads(primary)) != 1:
                continue
        except CausalHistoryError:
            continue
        by_hash = {item.file_hash: item for item in group}
        for index, digest in zip(slots, graph.ordered_hashes()):
            result[index] = by_hash[digest]
    return result


def decision_change(event: JournalEvent, decision_id: str) -> RecordChange | None:
    return next((c for c in event.changes if c.kind == "decision" and c.record_id == decision_id), None)


def events_changing(events: list[HashedEvent], decision_id: str) -> list[HashedEvent]:
    """Events that wrote this decision's file, oldest first."""
    return [item for item in ordered(events) if decision_change(item.event, decision_id) is not None]


def changes_index(events: list[HashedEvent]) -> dict[str, list[HashedEvent]]:
    """decision id -> the events that wrote its file, oldest first: ``events_changing`` for every decision in one pass."""
    index: dict[str, list[HashedEvent]] = {}
    for item in ordered(events):
        for decision_id in dict.fromkeys(c.record_id for c in item.event.changes if c.kind == "decision"):
            index.setdefault(decision_id, []).append(item)
    return index


def recorded_hash(events: list[HashedEvent], decision_id: str, index: dict[str, list[HashedEvent]] | None = None) -> str | None:
    """The after_hash of the newest event that wrote the decision and recorded one (legacy events have none)."""
    writers = index.get(decision_id, []) if index is not None else events_changing(events, decision_id)
    for item in reversed(writers):
        change = decision_change(item.event, decision_id)
        if change is not None and change.after_hash:
            return change.after_hash
    return None


def check_record(events: list[HashedEvent], decision_id: str, current_hash: str | None,
                 index: dict[str, list[HashedEvent]] | None = None) -> str:
    """Compare a decision file with the events that wrote it.

    Returns 'unjournaled' (no event wrote it), 'unverified' (only legacy events, no hash to
    compare), 'ok' or 'mismatch'.
    """
    if not (index.get(decision_id) if index is not None else events_changing(events, decision_id)):
        return "unjournaled"
    expected = recorded_hash(events, decision_id, index)
    if expected is None:
        return "unverified"
    return "ok" if expected == current_hash else "mismatch"


DEFAULT_SKEW = timedelta(minutes=5)


def check_chain(base_events: list[HashedEvent], new_events: list[HashedEvent],
                skew: timedelta = DEFAULT_SKEW, *, enforce_clock: bool = False) -> list[Issue]:
    """The new events must hang off each decision's existing events: the chain is a DAG over ``prev_hash``.

    Each event's ``prev_hash`` is the file hash of an earlier event of its primary decision
    (``decision_ids[0]``; an event naming several decisions chains only under the first, a known gap).
    ``base_events`` is what was already there; for a whole-history check pass [] and all events.

    Rules, per decision, over base and new events together ordered by (timestamp, file name):
    the first event has no ``prev_hash`` and no event is older than it; every other event's ``prev_hash`` names
    an existing, earlier event of that decision (a legacy event may sort later) and following ``prev_hash`` never loops. Forks are allowed (two events
    with the same ``prev_hash``: what merging two branches that both added events looks like, however their
    events interleave in time); dangling references, cycles and a missing ``prev_hash`` after the first event
    are errors.

    Issues: ``chain_broken`` (error) for an insert, a reorder, a missing link or a rewrite, and
    ``chain_forked`` (info) for an event that shares its ``prev_hash`` with an earlier one.
    Legacy (schema 1.0) events carry no chain; the event after one links to its file.

    Clock skew (H31): two honest colleagues' clocks may differ by minutes, so an event dated up to ``skew`` before
    the event it follows is not a broken chain: it is ``event_clock_skew`` (info). Backdating beyond ``skew``
    stays ``chain_broken`` (error).
    """
    issues: list[Issue] = []
    seen: set[str] = set()
    by_primary: dict[str, list[HashedEvent]] = {}
    for item in ordered([*base_events, *new_events]):
        if item.event.event_id not in seen:
            seen.add(item.event.event_id)
            for stream in item.event.stream_bindings():
                by_primary.setdefault(stream, []).append(item)
    if any(item.event.stream_parents is not None for item in [*base_events, *new_events]):
        from decigraph.graph.causal_journal import CausalHistoryError
        try:
            causal_snapshot([*base_events, *new_events])
        except CausalHistoryError as error:
            identifier = next((item.primary for item in new_events if item.primary), "journal")
            issues.append(Issue("chain_broken", "error", str(error), (identifier,)))
            return issues
    new_ids = {item.event.event_id for item in new_events}
    forked_reported: set[str] = set()
    relinked = {}   # primary -> timestamp of the newest relink: a fork it joins is settled
    for primary, group in by_primary.items():
        stamps = [item.event.timestamp for item in group if item.event.action == RELINK]
        if stamps:
            relinked[primary] = max(stamps)
    for primary, group in by_primary.items():
        if not any(item.event.event_id in new_ids for item in group):
            continue
        # Even an unresolved fork must be inspected parent before child. The
        # presentation order deliberately leaves forks unordered, and clocks
        # can place a child before its parent there.
        positions = {item.file_hash: index for index, item in enumerate(group)}
        if any(positions.get(parent, -1) > index for index, item in enumerate(group)
               for parent in item.event.parents_for(primary)):
            from decigraph.graph.causal_journal import CausalHistoryError
            try:
                topology_graph = causal_group(group, primary)
                by_hash = {item.file_hash: item for item in group}
                group = [by_hash[digest] for digest in topology_graph.ordered_hashes()]
            except CausalHistoryError:
                pass  # Preserve the diagnostic path for malformed histories.
        if any(item.event.join_parents is not None or item.event.stream_parents is not None for item in group):
            # Explicit joins settle a fork by topology, not by a timestamp
            # comparison. Keep the legacy diagnostic path for old histories.
            from decigraph.graph.causal_journal import CausalHistoryError
            try:
                graph = causal_group(group, primary)
            except CausalHistoryError as error:
                issues.append(Issue("chain_broken", "error", str(error), (primary,)))
                continue
            by_hash = {item.file_hash: item for item in group}
            for item in group:
                if item.event.event_id not in new_ids:
                    continue
                for parent in item.event.parents_for(primary):
                    difference = by_hash[parent].event.timestamp - item.event.timestamp
                    if enforce_clock and difference > skew:
                        issues.append(Issue("chain_broken", "error",
                            f"Journal event {item.event.event_id} predates a causal parent beyond allowed clock skew.", (primary,)))
                    elif difference > timedelta(0):
                        issues.append(_skew_issue(item.event.event_id, item, primary))
            if len(graph.heads(primary)) > 1:
                issues.append(Issue("chain_forked", "info",
                    "Journal has multiple causal heads; run decigraph repair to resolve the fork.", (primary,)))
            continue
        position = {item.file_hash: index for index, item in reversed(list(enumerate(group)))}
        topology = ChainTopology(group, position)
        first_with_prev: dict[str, int] = {}
        for index, item in enumerate(group):
            prev, name = item.event.prev_hash, item.event.event_id
            fork_of = first_with_prev.get(prev) if prev else None
            if prev and prev not in first_with_prev:
                first_with_prev[prev] = index
            if item.legacy or name not in new_ids:
                continue
            if not prev:
                if index == 0:
                    continue
                reaching = topology.earlier_reaching(index)
                if all(item.event.timestamp - earlier.event.timestamp <= skew and before in reaching
                       for before, earlier in enumerate(group[:index])):
                    issues.append(_skew_issue(name, item, primary))
                    continue
                detail = "it claims to be the first event of this decision, but earlier events exist"
            elif prev not in position:
                detail = "its prev_hash does not name any event of this decision"
            elif index in topology.cyclic_nodes:
                detail = "its prev_hash leads back to itself (a cyclic link)"
            elif enforce_clock and not group[position[prev]].legacy and (
                    group[position[prev]].event.timestamp - item.event.timestamp > skew):
                # Preserve the review-time anti-backdating policy separately
                # from structural ancestry. A local clock reset is not a cycle.
                detail = "its timestamp predates its causal predecessor beyond the allowed clock skew"
            elif position[prev] > index and not group[position[prev]].legacy:
                if group[position[prev]].event.timestamp - item.event.timestamp <= skew:
                    issues.append(_skew_issue(name, item, primary))
                    continue
                detail = "its prev_hash names an event that is not earlier than it (a reordered or backdated link)"
            elif fork_of is not None:
                if primary in relinked and relinked[primary] > item.event.timestamp:
                    continue
                if primary in forked_reported:
                    continue                  # H54: once per decision, however many branches were merged
                forked_reported.add(primary)
                if any(other.event.action == MERGE and other.event.timestamp >= item.event.timestamp
                       for other in group):
                    issues.append(Issue(
                        "chain_forked", "info",
                        f"Journal event {name} ({item.event.action}) branches off the same earlier event as another "
                        "event of this decision. That is normal after merging branches that both changed it. "
                        f"{SETTLED_TEXT}", (primary,)))
                    continue
                issues.append(Issue(
                    "chain_forked", "info",
                    f"Journal event {name} ({item.event.action}) branches off the same earlier event as another "
                    "event of this decision. That is normal after merging branches that both changed it, and it is "
                    "shown once per decision. It stays until the merge is settled: run `decigraph repair` if the "
                    "merged file no longer matches the newest event, or `decigraph repair --acknowledge` to record "
                    "that the merge needs no repair (it appends one journaled relink event; then the note goes away).",
                    (primary,)))
                continue
            else:
                if group[position[prev]].event.timestamp > item.event.timestamp:
                    issues.append(_skew_issue(name, item, primary))
                continue
            issues.append(Issue(
                "chain_broken", "error",
                f"Journal event {name} ({item.event.action}) breaks this decision's journal chain: {detail}. "
                "An event was inserted, reordered, removed or hand-written.", (primary,)))
    return issues


def _skew_issue(name: str, item: HashedEvent, primary: str) -> Issue:
    return Issue(
        "event_clock_skew", "info",
        f"Journal event {name} ({item.event.action}) is dated before a causal predecessor. "
        "Local ancestry is hash-based; PR review separately enforces the configured clock-skew policy.",
        (primary,))


RELINK = "relink"


def check_relinks(events: list[HashedEvent], only: set[str] | None = None) -> list[Issue]:
    """A ``relink`` event (written by ``decigraph repair``) is only valid on a decision whose chain really forked.

    It must name, as its recorded file hash, the file one of the forked branches wrote: the decision needs at least
    two "leaf" events (ordinary events no other ordinary event follows) that wrote different files, and the relink's
    hash must be one of them. Anything else is ``relink_unjustified`` (error): a relink cannot bless a hand edit.
    ``only`` limits the check to those event ids (the new events of a review).
    """
    by_primary = group_by_primary(events)
    issues: list[Issue] = []
    for primary, group in by_primary.items():
        relinks = [item for item in group if item.event.action == RELINK
                   and (only is None or item.event.event_id in only)]
        if not relinks:
            continue
        leaf_hashes = set(fork_tips(group, primary))
        for item in relinks:
            change = decision_change(item.event, primary)
            target = change.after_hash if change is not None else None
            if item.event.join_parents is not None:
                by_hash = {entry.file_hash: entry for entry in group}
                lineage = HashLineage(by_hash, stream=primary)
                versions = [_nearest_write(lineage, by_hash.get(parent), primary)
                            for parent in item.event.join_parents]
                selected = _nearest_write(lineage, by_hash.get(item.event.prev_hash), primary)
                if (any(version is None for version in versions) or selected is None
                        or target != selected.after_hash or change.after_status != selected.after_status
                        or change.after_revision != selected.after_revision):
                    why = "the selected parent does not prove the recorded version"
                elif any(version.after_status != selected.after_status for version in versions) and item.event.actor.kind != "human":
                    why = "only a human may resolve competing status outcomes"
                elif ("rejected" in {version.after_status for version in versions}
                      and selected.after_status in LIVE_STATUSES
                      and not _KEPT_OVER_REJECTION.search(item.event.note or "")):
                    why = "overruling a rejection requires an explicit recorded choice"
                else:
                    continue
            elif len(leaf_hashes) < 2:
                why = "the decision's journal chain never forked, so there was nothing to re-link"
            elif target not in leaf_hashes:
                why = "the file it records is not the file any of the forked branches wrote"
            else:
                continue
            issues.append(Issue(
                "relink_unjustified", "error",
                f"Journal event {item.event.event_id} (relink) is not justified: {why}. "
                "A relink only chooses between versions the branches wrote; it cannot approve a hand edit.",
                (primary,)))
    return issues


MERGE = "merge"


def merge_note(parent_hashes: list[str]) -> str:
    return "merged by the git merge driver: " + " + ".join(sorted(parent_hashes))


def resolved_merge_parents(group: list[HashedEvent], decision_id: str, *, evidence=None, local_event_id=None) -> dict[str, tuple[str, ...]]:
    """Resolve structurally admissible merge inputs to event identities, never raw note strings.

    Predecessor links establish causality independently of clock order. A merge
    cannot depend on itself, a descendant, or a writer that depends on an as-yet
    unproved merge. Resolve earlier proofs before later ones. This establishes
    topology, not the correctness of the merged file's content.
    """
    merges = {item.event.event_id: item for item in group if item.event.action == MERGE}
    if not merges:
        return {}
    by_hash = {item.file_hash: item for item in group}
    by_id = {item.event.event_id: item for item in group}
    if len(by_hash) != len(group) or len(by_id) != len(group):
        return {}                      # ambiguous journal identities are never evidence
    if any(item.event.content_parent(decision_id) and item.event.content_parent(decision_id) not in by_hash for item in group):
        return {}
    import networkx as nx

    graph = nx.DiGraph()
    graph.add_nodes_from(by_id)
    graph.add_edges_from((item.event.event_id, by_hash[item.event.content_parent(decision_id)].event.event_id)
                         for item in group if item.event.content_parent(decision_id))
    if not nx.is_directed_acyclic_graph(graph):
        return {}
    lineage = HashLineage(by_hash, stream=decision_id)
    writers: dict[str, list[str]] = {}
    for item in group:
        change = decision_change(item.event, decision_id)
        if item.event.action != RELINK and change is not None and change.after_hash:
            writers.setdefault(change.after_hash, []).append(item.event.event_id)
    resolved: dict[str, tuple[str, ...]] = {}
    pending = dict(merges)
    while pending:
        grew = False
        for identifier, item in list(pending.items()):
            claimed = item.event.note.removeprefix("merged by the git merge driver: ").split(" + ")
            change = decision_change(item.event, decision_id)
            if (item.event.note != merge_note(claimed) or len(claimed) < 2 or len(set(claimed)) != len(claimed)
                    or change is None or not change.after_hash or change.after_hash in claimed):
                continue
            # The named predecessor must itself descend only from established merges.
            if nx.descendants(graph, identifier) & pending.keys():
                continue
            predecessor = by_hash.get(item.event.content_parent(decision_id) or "")
            parent = next((ancestor for ancestor in lineage.from_record(predecessor)
                           if (c := decision_change(ancestor.event, decision_id)) is not None and c.after_hash), None)
            if parent is None or parent.event.action == RELINK:
                continue
            parent_write = decision_change(parent.event, decision_id).after_hash
            if parent_write not in claimed:
                continue
            blocked = nx.ancestors(graph, identifier) | {identifier}
            inputs: list[str] = []
            for digest in claimed:
                candidates = [writer for writer in writers.get(digest, [])
                              if writer not in blocked and writer not in pending
                              and not (nx.descendants(graph, writer) & pending.keys())]
                if digest == parent_write:
                    # The event's own predecessor resolves its input unambiguously.
                    candidates = [parent.event.event_id] if parent.event.event_id in candidates else []
                else:
                    # If the same bytes were written repeatedly along one branch,
                    # only the causally latest writer is a candidate.
                    candidates = [writer for writer in candidates if not any(
                        other != writer and nx.has_path(graph, other, writer) for other in candidates)]
                if not candidates:
                    break
                if len(candidates) > 1:
                    # Repair records one merge event per branch with the same
                    # output. Those are equivalent only if their validated input
                    # identities agree; unrelated writers are ambiguous.
                    if not all(writer in resolved for writer in candidates) or len({
                            resolved[writer] for writer in candidates}) != 1:
                        break
                inputs.extend(candidates)
            else:
                # Distinct input versions must originate from genuinely forked
                # branches, not two writes on one causal chain.
                if any(nx.has_path(graph, left, right) or nx.has_path(graph, right, left)
                       for index, left in enumerate(inputs) for right in inputs[index + 1:]):
                    continue
                common = set.intersection(*(nx.descendants(graph, writer) | {writer} for writer in inputs))
                if not common:
                    continue
                if evidence is not None:
                    # A unique latest common record version is required for a
                    # three-way replay; a timestamp cannot establish ancestry.
                    common_writes = {node: c.after_hash for node in common
                                     if (c := decision_change(by_id[node].event, decision_id)) is not None
                                     and c.after_hash}
                    # The common ancestry subgraph is closed under predecessors.
                    # Propagate coverage once instead of comparing every write pair.
                    covered, bases = set(), set()
                    common_graph = graph.subgraph(common)
                    for node in nx.topological_sort(common_graph):
                        if node not in covered and node in common_writes:
                            bases.add(common_writes[node])
                        if node in covered or node in common_writes:
                            covered.update(common_graph.successors(node))
                    if len(bases) != 1 or not evidence(decision_id, tuple(claimed), next(iter(bases)), change.after_hash,
                                                       item.event, change, current=identifier == local_event_id):
                        continue
                if item.event.join_parents is not None:
                    # Notes cannot silently supply or discard ancestry. Each
                    # explicitly named tip must resolve to a proved input writer.
                    actual = set()
                    for tip in item.event.join_parents:
                        writer = next((ancestor for ancestor in lineage.from_record(by_hash.get(tip))
                                       if (c := decision_change(ancestor.event, decision_id)) is not None
                                       and c.after_hash), None)
                        if writer is None:
                            break
                        actual.add(writer.event.event_id)
                    else:
                        if actual == set(inputs) and len(actual) == len(item.event.join_parents):
                            parents = tuple(sorted(inputs))
                            graph.add_edges_from((identifier, writer) for writer in parents)
                            resolved[identifier] = parents
                            del pending[identifier]
                            grew = True
                    continue
                parents = tuple(sorted(inputs))
                graph.add_edges_from((identifier, writer) for writer in parents)
                resolved[identifier] = parents
                del pending[identifier]
                grew = True
        if not grew:
            break
    return resolved


def check_merges(events: list[HashedEvent], only: set[str] | None = None, *, evidence=None) -> list[Issue]:
    """Reject unsupported, ambiguous or cyclic claims of merge ancestry."""
    issues: list[Issue] = []
    for primary, group in group_by_primary(events).items():
        merges = [item for item in group if item.event.action == MERGE and (only is None or item.event.event_id in only)]
        if not merges:
            continue
        resolved = resolved_merge_parents(group, primary, evidence=evidence)
        for item in merges:
            if item.event.event_id not in resolved:
                issues.append(Issue(
                    "merge_unjustified", "error",
                    f"Journal event {item.event.event_id} (merge) is not justified: its claimed input versions "
                    "do not resolve to distinct, causally consistent branch writes with a verified output. A merge event only records "
                    "what the git merge driver combined.", (primary,)))
    return issues


def verified_local_merge(group: list[HashedEvent], decision_id: str, output_hash: str,
                         parents: list[str], evidence) -> bool:
    """Validate an uncommitted driver note with the same proof as a journaled merge."""
    if evidence is None or any(not isinstance(parent, str) for parent in parents):
        return False
    tips = fork_tips(group, decision_id)
    # A flattened local note can also name earlier stages; only actual open
    # versions can participate, and their union must reproduce the output.
    parents = sorted(set(parents) & tips.keys())
    if len(parents) < 2:
        return False
    output = evidence.lookup(decision_id, output_hash)
    if output is None:
        return False
    first = next(item for item in group if item.file_hash == tips[parents[0]].event_hash)
    event = JournalEvent(timestamp=max(item.event.timestamp for item in group), actor=first.event.actor,
                         action=MERGE, decision_ids=[decision_id], note=merge_note(parents),
                         prev_hash=first.file_hash, changes=[RecordChange(
                             record_id=decision_id, kind="decision", change="updated", after_hash=output_hash,
                             after_status=output.status, after_revision=output.revision)])
    from decigraph.integrity import content_hash
    from decigraph.service.journal import serialize_event
    synthetic = HashedEvent(event, content_hash(serialize_event(event)))
    return event.event_id in resolved_merge_parents([*group, synthetic], decision_id, evidence=evidence, local_event_id=event.event_id)


def _nearest_write(lineage: HashLineage, item: HashedEvent | None, decision_id: str) -> RecordChange | None:
    """Find the nearest actual record write; hashless events inherit their predecessor."""
    for ancestor in lineage.from_record(item):
        change = decision_change(ancestor.event, decision_id)
        if change is not None and change.after_hash:
            return change
    return None


@dataclass(frozen=True)
class Tip:
    status: str | None
    event_hash: str        # file hash of the unfollowed event a merge/relink must chain to


def fork_tips(group: list[HashedEvent], decision_id: str) -> dict[str, Tip]:
    """after_hash -> Tip for each open end of the decision's chain (ordinary events nothing follows).

    An end that wrote no file (a ``comment``) passes through to the version it follows, so adding a comment to one
    branch does not hide that branch's file version from a merge.
    """
    ordinary = [item for item in group if item.event.action != RELINK]
    # For new resolution histories the actual open ends include settled
    # relinks; retain the old projection only for old proof records.
    if any(item.event.join_parents is not None for item in group):
        ordinary = group
    followed = {parent for item in ordinary for parent in item.event.parents_for(decision_id)}
    by_hash = {item.file_hash: item for item in ordinary}
    lineage = HashLineage(by_hash, stream=decision_id)
    tips: dict[str, Tip] = {}
    # Malformed duplicate hashes retain the original start-record semantics.
    nearest = None
    if len(by_hash) == len(ordinary):
        nearest = lineage.nearest_values({key: change for key, item in by_hash.items()
                                        if (change := decision_change(item.event, decision_id)) is not None
                                        and change.after_hash})
    for item in ordinary:
        if item.file_hash in followed:
            continue
        change = nearest.get(item.file_hash) if nearest is not None else _nearest_write(lineage, item, decision_id)
        if change is not None and change.after_hash:
            tips.setdefault(change.after_hash, Tip(change.after_status, item.file_hash))
    return tips


def group_by_primary(events: list[HashedEvent]) -> dict[str, list[HashedEvent]]:
    groups: dict[str, list[HashedEvent]] = {}
    for item in ordered(events):
        for stream in item.event.stream_bindings():
            groups.setdefault(stream, []).append(item)
    return groups


def has_fork(group: list[HashedEvent], stream: str | None = None) -> bool:
    if stream is None:
        common = set.intersection(*(set(item.event.stream_bindings()) for item in group)) if group else set()
        if not common:
            return False
        return any(has_fork(group, identifier) for identifier in common)
    prevs = [parent for item in group for parent in item.event.parents_for(stream)]
    return len(set(prevs)) < len(prevs)


def stray_message(path: str) -> str:
    return (f"{path} is not a decision, edge or journal record, but it sits where records live. DeciGraph ignores it "
            "(list, why and the edit hook cannot see it), so a decision parked there stops governing anything. "
            "Decisions are `decisions/dec_<id>.md` directly in that folder, events `journal/*.json`, edges "
            "`graph/edges/edge_*.json`; remove the file or move it out of .decisions/.")


def leaf_hashes(events: list[HashedEvent], decision_id: str) -> dict[str, str | None]:
    """after_hash -> status of the fork tips of a decision (see ``fork_tips``)."""
    return {hash_: tip.status for hash_, tip in fork_tips(
        [item for item in ordered(events) if decision_id in item.event.stream_bindings()], decision_id).items()}


def is_forked(events: list[HashedEvent], decision_id: str) -> bool:
    return len(leaf_hashes(events, decision_id)) >= 2


HAND_EDIT_HELP = (
    " To fix it: restore the file from Git and make the change through decigraph: `decigraph correct` for a typo or "
    "wording fix of an accepted decision, `decigraph supersede` to change what was decided, `decigraph amend` for a "
    "proposal. `decigraph repair` is only for re-linking a merge of two branches; it refuses a hand edit.")


def duplicate_event_message(event_id: str, paths: list[str]) -> str:
    return (f"journal event {event_id} is stored in {len(paths)} files ({', '.join(paths)}). An event exists once; a "
            "copy under another file name is a replayed or forged record (it can repeat an approval or move an event "
            "in time). Delete the copies and keep the file that `decigraph` wrote (its name is the event's timestamp "
            "and id).")


def conflict_message(path: str) -> str:
    return (f"{path} still contains git conflict markers (<<<<<<< ... ======= ... >>>>>>>): a merge conflict was "
            "staged without being resolved. Pick one side with `git checkout --ours -- <file>` or "
            "`git checkout --theirs -- <file>` (or edit the file so no marker remains), `git add` it, then run "
            "`decigraph repair`; `git add -A` does not resolve a conflict.")


def mismatch_message(title: str, forked: bool) -> str:
    if forked:
        return (f"'{title}' does not match its journal: the file differs from what the newest event recorded, and the "
                "journal for this decision has a fork (chain_forked), so this looks like a merge, or a rebase onto a "
                "branch that changed the same decision (the rebased file differs from the newest event): run "
                "`decigraph repair --dry-run` to see what it would record, then `decigraph repair` and "
                "`decigraph commit`. If you edited the file by hand instead, restore it and use decigraph.")
    return (f"'{title}' does not match its journal: the file differs from what the newest event recorded. "
            "It was edited by hand, or the journal was altered." + HAND_EDIT_HELP)


# Events that change what the decision says or carries; a dropped accept/reject is a choice repair asks a person about.
# Status events (accept, reject, deprecate, supersede) count too: a merge that keeps the other branch's file silently
# reverses a person's decision (a dropped reject lets the proposal be accepted later).
STATUS_ACTIONS = frozenset({"accept", "reject", "deprecate", "supersede"})
CONTENT_ACTIONS = frozenset({"amend", "rescope", "implement", "correct", "approve"}) | STATUS_ACTIONS


def dropped_changes(group: list[HashedEvent], decision_id: str, current_hash: str | None,
                    *, recorded: bool = False, merge_parents: list[str] | None = None,
                    evidence=None) -> list[HashedEvent]:
    """Content-changing events of this decision's chain that the file on disk does not contain.

    ``group`` is the ordered events whose primary decision is ``decision_id``. The file is taken to be the version
    some event wrote (hash match); every event that is neither that event nor one of its ancestors was on a branch
    the merge did not keep. A ``merge`` event (written by ``decigraph repair`` after the merge driver) keeps the
    file versions its note names and their ancestors. ``merge_parents`` (the merge driver's local note) names the
    versions an unrepaired driver result was merged from. Empty when the file matches no event (a hand edit is a
    different finding).

    A ``relink`` records the choice (``decigraph repair`` printed what it dropped and noted it in the event), so
    events older than the newest relink are not returned by default (they are not a new warning); with
    ``recorded=True`` only those are returned, for the lasting info finding (``merge_dropped_change_recorded``).
    A dropped change is cleared once a later event of the same kind (same person for an approval) is part of the
    file's own history after the merge was recorded: the change was re-applied.
    """
    if current_hash is None:
        return []
    by_hash = {item.file_hash: item for item in group}
    by_file = {}
    for item in group:
        if item.event.action != RELINK and (c := decision_change(item.event, decision_id)) is not None and c.after_hash:
            by_file.setdefault(c.after_hash, []).append(item)
    resolved = resolved_merge_parents(group, decision_id, evidence=evidence)
    kept = [item for item in by_file.get(current_hash, [])
            if item.event.action != MERGE or item.event.event_id in resolved]
    if not kept and merge_parents and verified_local_merge(group, decision_id, current_hash, merge_parents, evidence):
        tips = fork_tips(group, decision_id)
        kept = [item for hash_ in set(merge_parents) & tips.keys() for item in by_file.get(hash_, [])
                if item.event.action != MERGE or item.event.event_id in resolved]
    invalid_output = any(item.event.action == MERGE and item.event.event_id not in resolved
                         for item in by_file.get(current_hash, []))
    if not kept and not invalid_output:
        return []
    # An unproved union cannot establish retention. Report unresolved branch
    # contributions rather than hiding them behind the claimed output hash.
    keep = kept_event_ids(group, kept, by_hash, resolved, stream=decision_id) if kept else set()
    settled = [item.event.timestamp for item in group
               if item.event.action == RELINK or item.event.event_id in resolved]
    relinked = max((item.event.timestamp for item in group if item.event.action == RELINK), default=None)
    found = [item for item in group if item.event.event_id not in keep and item.event.action in CONTENT_ACTIONS
             and (c := decision_change(item.event, decision_id)) is not None and c.after_hash]
    if any(item.event.join_parents is not None for item in group):
        from decigraph.graph.causal_journal import CausalHistoryError
        try:
            graph = causal_group(group, decision_id)
        except CausalHistoryError:
            return [] if recorded else found
        explicit_relinks = [item for item in group if item.event.action == RELINK
                            and item.event.join_parents is not None
                            and not check_relinks(group, only={item.event.event_id})]
        settled_ancestors = set().union(*(graph.ancestors(decision_id, item.file_hash)
                                          for item in explicit_relinks))
        kept_changes = [item for item in group if item.event.event_id in keep
                        and decision_change(item.event, decision_id) is not None]
        # Only causal descendants can supersede or re-apply a lost branch
        # contribution; timestamps and unrelated siblings cannot do so.
        filtered = []
        for item in found:
            cleared = False
            for later in kept_changes:
                if item.file_hash not in graph.ancestors(decision_id, later.file_hash):
                    continue
                change = decision_change(later.event, decision_id)
                if (item.event.action in STATUS_ACTIONS and item.event.action != "reject"
                        and change.after_status != change.before_status and change.after_status is not None):
                    cleared = True
                    break
                if (later.event.action == item.event.action
                        and (item.event.action != "approve" or later.event.actor.label() == item.event.actor.label())
                        and any(join.file_hash in graph.ancestors(decision_id, later.file_hash)
                                and item.file_hash in graph.ancestors(decision_id, join.file_hash)
                                for join in explicit_relinks)):
                    cleared = True
                    break
            if not cleared and ((item.file_hash in settled_ancestors) == recorded):
                filtered.append(item)
        return filtered
    # A dropped status decision is overruled (not lost) when the kept side holds a NEWER status change.
    newest_kept_status = max((item.event.timestamp for item in group if item.event.event_id in keep
                              and (c := decision_change(item.event, decision_id)) is not None
                              and c.after_status != c.before_status and c.after_status is not None), default=None)
    if newest_kept_status is not None:
        # a person's rejection is never overruled by a newer sibling accept (that is a contest for a person to settle)
        found = [item for item in found if not (item.event.action in STATUS_ACTIONS and item.event.action != "reject"
                                                and item.event.timestamp < newest_kept_status)]
    if settled:
        after = max(settled)
        later = [item for item in group if item.event.event_id in keep and item.event.timestamp > after
                 and item.event.action in CONTENT_ACTIONS]
        found = [item for item in found if not any(
            other.event.action == item.event.action and other.event.timestamp > item.event.timestamp
            and (item.event.action != "approve" or other.event.actor.label() == item.event.actor.label())
            for other in later)]
    if relinked is None:
        return [] if recorded else found
    return [item for item in found if (item.event.timestamp < relinked) == recorded]


def dropped_ref(item: HashedEvent) -> str:
    return f"{item.event.action} {item.event.event_id} by {item.event.actor.display()}"


def recorded_dropped_message(title: str, item: HashedEvent) -> str:
    note = f': "{item.event.note}"' if item.event.note else ""
    return (f"'{title}': an earlier merge kept only one side of this decision's file and recorded it with a relink; "
            f"journal event {item.event.event_id} ({item.event.action} by {item.event.actor.display()}{note}) is not "
            "reflected in the file. Re-apply it with decigraph if it is still wanted.")


def dropped_message(title: str, item: HashedEvent) -> str:
    note = f': "{item.event.note}"' if item.event.note else ""
    return (f"'{title}': a merge kept only one side of this decision's file, and journal event {item.event.event_id} "
            f"({item.event.action} by {item.event.actor.display()}{note}) is not reflected in it, so that change was "
            "dropped. Re-apply it with decigraph if it is still wanted.")


BULK_MARK = "[bulk: true n="
BULK_RUN = 5             # this many accepts/approves by one person within BULK_WINDOW look like a loop even without the marker
BULK_WINDOW = timedelta(seconds=10)


@dataclass(frozen=True)
class BulkAction:
    who: str            # actor display name
    action: str         # accept or approve
    count: int          # how many decisions
    marked: bool        # recorded by a bulk command (the note says so), as opposed to merely simultaneous


def _loop_runs(times: list[datetime]) -> int:
    """How many of the (sorted) times sit in runs of BULK_RUN or more that all fall within BULK_WINDOW of the run's first."""
    total, start = 0, 0
    while start < len(times):
        end = start
        while end + 1 < len(times) and times[end + 1] - times[start] <= BULK_WINDOW:
            end += 1
        if end - start + 1 >= BULK_RUN:
            total += end - start + 1
            start = end + 1
        else:
            start += 1
    return total


def bulk_actions(events: list[JournalEvent]) -> list[BulkAction]:
    """Accepts and approves made in bulk: events a bulk command marked, plus runs of five or more by one person within
    ten seconds (a loop of single commands carries no marker).

    Each decision has its own journal event, so a batch looks like individual review; this makes it visible. A
    person's own note follows the marker, so the marker is read from the start of the note. A normal quorum (several
    people each deciding once) is never a run: a run is counted per person.
    """
    marked: dict[tuple[str, str], list[JournalEvent]] = {}
    loose_events: dict[tuple[str, str], list[datetime]] = {}
    for event in events:
        if event.action not in ("accept", "approve"):
            continue
        key = (event.actor.display(), event.action)
        if event.note.startswith(BULK_MARK):
            marked.setdefault(key, []).append(event)
        else:
            loose_events.setdefault(key, []).append(event.timestamp)
    found = [BulkAction(who, action, len(group), True) for (who, action), group in sorted(marked.items())]
    for (who, action), times in sorted(loose_events.items()):
        count = _loop_runs(sorted(times))
        if count:
            found.append(BulkAction(who, action, count, False))
    return found


def bulk_message(item: BulkAction) -> str:
    verb = "accepted" if item.action == "accept" else "approved"
    how = ("with one bulk command (--all-ready, --query, --tag or several ids)" if item.marked
           else f"in runs of {BULK_RUN} or more within {int(BULK_WINDOW.total_seconds())} seconds ({item.count} journal events, no bulk marker: a script or a loop)")
    return (f"{item.who} {verb} {item.count} decision(s) {how}. Each has its own journal event, but that is one act, not "
            f"{item.count} separate readings; a pull request approval on GitHub covers the whole change, not each "
            "decision. A reviewer should read the decisions themselves, not the count.")


@dataclass
class VerifyResult:
    issues: list[Issue] = field(default_factory=list)
    events: int = 0
    events_unverified: int = 0
    records: int = 0
    records_verified: int = 0
    records_unverified: int = 0

    @property
    def errors(self) -> list[Issue]:
        return [issue for issue in self.issues if issue.level == "error"]

    @property
    def ok(self) -> bool:
        return not self.errors

    def summary(self) -> str:
        errors = len(self.errors)
        warnings = sum(1 for issue in self.issues if issue.level == "warning")
        notes = len(self.issues) - errors - warnings
        return (f"verify: {'ok' if self.ok else 'FAILED'}: {self.records_verified} of {self.records} decisions "
                f"verified, {self.records_unverified} unverified; {self.events} journal events "
                f"({self.events_unverified} legacy, unverified); {errors} error{'s' * (errors != 1)}, "
                f"{warnings} warning{'s' * (warnings != 1)}" + (f", {notes} info" if notes else ""))

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "events": self.events, "events_unverified": self.events_unverified,
            "records": self.records, "records_verified": self.records_verified,
            "records_unverified": self.records_unverified,
            "issues": [{"code": i.code, "level": i.level, "message": i.message,
                        "decision_ids": list(i.decision_ids), "path": i.path} for i in self.issues],
        }


def verify_history(events: list[HashedEvent], decision_hashes: dict[str, str],
                   titles: dict[str, str] | None = None, unreadable: list[str] | None = None,
                   stray: list[str] | None = None, skew: timedelta = DEFAULT_SKEW,
                   merge_parents: dict[str, list[str]] | None = None,
                   statuses: dict[str, str] | None = None, *, evidence=None) -> VerifyResult:
    """Check a whole working tree: every decision against its newest hashed event, and every chain from the start.

    Legacy events are counted as unverified, never as failures. Fails (errors) on: a decision file whose hash
    differs from the newest event that wrote it (``hash_mismatch``), a decision named by the journal whose file is
    gone (``decision_missing``), a broken chain (``chain_broken``) and files that cannot be read.
    """
    titles = titles or {}
    result = VerifyResult(events=len(events), events_unverified=sum(1 for item in events if item.legacy))
    for path in unreadable or []:
        result.issues.append(Issue("unreadable_record", "error",
                                   f"{path} cannot be read, so it cannot be verified.", path=path))
    for path in stray or []:
        result.issues.append(Issue("stray_decision_file", "error", stray_message(path), path=path))
    for issue in check_chain([], events, skew):
        title = titles.get(issue.decision_ids[0], issue.decision_ids[0])
        result.issues.append(Issue(issue.code, issue.level, f"'{title}': {issue.message}", issue.decision_ids))
    for issue in [*check_relinks(events), *check_merges(events, evidence=evidence)]:
        title = titles.get(issue.decision_ids[0], issue.decision_ids[0])
        result.issues.append(Issue(issue.code, issue.level, f"'{title}': {issue.message}", issue.decision_ids))
    if statuses:
        result.issues.extend(status_regression_issues(events, statuses, titles, hashes=decision_hashes))
    index = changes_index(events)
    by_primary = group_by_primary(events)
    # Only a decision whose chain forked can have had a branch dropped by a merge.
    forked_primaries = {primary for primary, group in by_primary.items() if has_fork(group)}
    for decision_id, current in sorted(decision_hashes.items()):
        result.records += 1
        title = titles.get(decision_id, decision_id)
        status = check_record(events, decision_id, current, index)
        if status == "ok":
            result.records_verified += 1
        if status in ("ok", "mismatch") and decision_id in forked_primaries:
            if status == "mismatch" and (claimed := (merge_parents or {}).get(decision_id)) and evidence is not None:
                if not verified_local_merge(by_primary.get(decision_id, []), decision_id, current, claimed, evidence):
                    result.issues.append(Issue("merge_unjustified", "error", f"'{title}': local merge note cannot prove the current output.", (decision_id,)))
            for item in dropped_changes(by_primary.get(decision_id, []), decision_id, current,
                                        merge_parents=(merge_parents or {}).get(decision_id), evidence=evidence):
                result.issues.append(Issue("merge_dropped_change", "warning", dropped_message(title, item), (decision_id,)))
            for item in dropped_changes(by_primary.get(decision_id, []), decision_id, current, recorded=True,
                                        merge_parents=(merge_parents or {}).get(decision_id), evidence=evidence):
                result.issues.append(Issue("merge_dropped_change_recorded", "info",
                                           recorded_dropped_message(title, item), (decision_id,)))
        if status == "ok":
            continue
        if status == "mismatch":
            result.issues.append(Issue("hash_mismatch", "error",
                                       mismatch_message(title, is_forked(events, decision_id)), (decision_id,)))
            continue
        result.records_unverified += 1
        if status == "unjournaled":
            result.issues.append(Issue(
                "unjournaled_record", "error",
                f"'{title}' has no journal event. Every decision file must be backed by at least one journal event; "
                "its events were deleted or it was written by hand.", (decision_id,)))
    for item in bulk_actions([hashed.event for hashed in events]):
        result.issues.append(Issue("bulk_action", "info", bulk_message(item)))
    named = {change.record_id for item in events for change in item.event.changes if change.kind == "decision"}
    for decision_id in sorted(named - set(decision_hashes)):
        if recorded_hash(events, decision_id, index):
            result.issues.append(Issue(
                "decision_missing", "error",
                f"Decision {decision_id} is in the journal but its file is gone.", (decision_id,)))
    return result


TERMINAL_STATUSES = frozenset({"superseded", "rejected", "deprecated"})
LIVE_STATUSES = frozenset({"proposed", "accepted"})


def terminal_event(events: list[HashedEvent], decision_id: str, index: dict[str, list[HashedEvent]] | None = None,
                   current_hash: str | None = None) -> tuple[HashedEvent, str] | None:
    """The first journal event that retired the decision (superseded, rejected, deprecated), with that status.

    A rejection of a PROPOSAL on one branch while another branch accepted it is a contest repair may settle (a
    person chooses, see ``RepairItem.decides``), so a rejected event only counts when the file's own history leads
    through it (or the file matches no event, i.e. it was written by hand). Superseding or deprecating retires a
    decision for good, whichever branch it was on.
    """
    writers = index.get(decision_id, []) if index is not None else events_changing(events, decision_id)
    # A live record with no terminal writer cannot have regressed. Avoid
    # allocating a repository-wide hash map per ordinary decision.
    retired = [(item, change) for item in writers
               if (change := decision_change(item.event, decision_id)) is not None
               and change.after_status in TERMINAL_STATUSES]
    if not retired:
        return None
    lineage = None
    tips = [item for item in writers
            if current_hash and (decision_change(item.event, decision_id) or RecordChange(
                record_id="", kind="decision", change="updated")).after_hash == current_hash]
    for item, change in retired:
        if change.after_status == "rejected" and change.before_status in (None, "proposed") and current_hash is not None:
            if tips and lineage is None:
                lineage = HashLineage({entry.file_hash: entry for entry in events
                                       if decision_id in entry.event.stream_bindings()}, stream=decision_id)
            if tips and (any(tip.event.action in (RELINK, MERGE) for tip in tips)
                         or not any(lineage.reaches(tip, item.file_hash) for tip in tips)):
                continue                      # a sibling branch (or a person's relink): the accept-versus-reject contest
        return item, change.after_status
    return None


_KEPT_OVER_REJECTION = re.compile(r"kept \w+ over [^;]*\brejected\b")


def dropped_rejection(events: list[HashedEvent], decision_id: str, index: dict[str, list[HashedEvent]],
                      current_hash: str | None) -> HashedEvent | None:
    """A person's ``reject`` that the file on disk does not contain and that nobody later overruled, or None.

    ``terminal_event`` leaves a rejection on a sibling branch to ``repair`` (a contest between accept and reject needs
    a person). That is only safe while the file does not match its newest event, because then ``hash_mismatch`` makes
    someone look. When the file DOES match a branch tip (a merge resolution kept the other side and ``verify`` is
    otherwise quiet) the dropped reject is silently reversed, so it is an error whichever event is newer: a sibling
    accept with a later timestamp does not overrule a person's rejection, and neither does whoever resolved the merge.
    Only a later ``relink`` by a person that records keeping the file over the rejection (what
    ``decigraph repair --keep-over-rejection`` writes, by an approver) settles it.
    """
    if current_hash is None:
        return None
    writers = index.get(decision_id, [])
    rejected = [item for item in writers
                if (change := decision_change(item.event, decision_id)) is not None
                and change.after_status == "rejected" and change.before_status in (None, "proposed")
                and item.event.actor.kind == "human"]
    if not rejected:
        return None
    tips = [item for item in writers if (decision_change(item.event, decision_id) or RecordChange(
        record_id="", kind="decision", change="updated")).after_hash == current_hash]
    if not tips:
        return None                         # the file matches no event: hash_mismatch already reports it
    # Keep comments and other hashless events in the ancestry graph.
    group = [item for item in events if decision_id in item.event.stream_bindings()]
    lineage = HashLineage({item.file_hash: item for item in group}, stream=decision_id)
    explicit = any(item.event.join_parents is not None for item in group)
    graph = None
    if explicit:
        from decigraph.graph.causal_journal import CausalHistoryError
        try:
            graph = causal_group(group, decision_id)
        except CausalHistoryError:
            pass
    for item in rejected:
        if any(lineage.reaches(tip, item.file_hash) for tip in tips):
            continue                        # the file's own history leads through the rejection
        for later in writers:
            if later.event.actor.kind != "human":
                continue
            if explicit:
                if (graph is None or later.event.join_parents is None or later.primary != decision_id
                        or decision_id not in item.event.stream_bindings()
                        or item.file_hash not in graph.ancestors(decision_id, later.file_hash)
                        or not any(lineage.reaches(tip, later.file_hash) for tip in tips)
                        or check_relinks(group, only={later.event.event_id})):
                    continue
            elif later.event.timestamp <= item.event.timestamp:
                continue
            after = decision_change(later.event, decision_id)
            if after is None:
                continue
            if later.event.action == RELINK and _KEPT_OVER_REJECTION.search(later.event.note or ""):
                break                       # a person (repair needs an approver) recorded keeping the file
        else:
            return item
    return None


def kept_over_rejection(events: list[HashedEvent], decision_id: str) -> bool:
    """Did a person record, with ``decigraph repair --keep-over-rejection``, keeping the file over a rejection?"""
    return any(item.event.action == RELINK and item.event.actor.kind == "human"
               and _KEPT_OVER_REJECTION.search(item.event.note or "") for item in events_changing(events, decision_id))


def regression_message(title: str, status: str, terminal: str, item: HashedEvent | None) -> str:
    where = f" ({item.event.action} by {item.event.actor.display()}, event {item.event.event_id})" if item else ""
    return (f"'{title}' is {status} in the file, but the journal recorded it as {terminal}{where}. A superseded, "
            f"rejected or deprecated decision never goes back to proposed or accepted (a merge that kept the older "
            f"side's file, or a hand edit, would resurrect it). Restore the {terminal} version "
            "(`git checkout --theirs -- <file>` or `--ours`, whichever side holds it), or record a new decision "
            "with `decigraph propose` and `supersede`.")


def status_regression_issues(events: list[HashedEvent], statuses: dict[str, str],
                             titles: dict[str, str] | None = None, only: set[str] | None = None,
                             hashes: dict[str, str] | None = None) -> list[Issue]:
    """``status_regression`` (error): a decision file that is proposed or accepted although the journal retired it."""
    titles = titles or {}
    index = changes_index(events)
    issues: list[Issue] = []
    for decision_id, status in sorted(statuses.items()):
        if status not in LIVE_STATUSES or (only is not None and decision_id not in only):
            continue
        found = terminal_event(events, decision_id, index, (hashes or {}).get(decision_id))
        if found is None:
            dropped = dropped_rejection(events, decision_id, index, (hashes or {}).get(decision_id))
            found = (dropped, "rejected") if dropped is not None else None
        if found is not None:
            item, terminal = found
            issues.append(Issue("status_regression", "error",
                                regression_message(titles.get(decision_id, decision_id), status, terminal, item),
                                (decision_id,)))
    return issues


def approval_issues(decisions: dict) -> list[Issue]:
    """Approvals are bound to a hash of the text they approved: a mismatch means the text changed after approval."""
    issues = []
    for identifier, decision in sorted(decisions.items()):
        digest = decision.text_digest()
        for signoff in decision.approvals:
            if signoff.content_hash is not None and signoff.content_hash != digest:
                issues.append(Issue(
                    "approval_hash_mismatch", "error",
                    f"'{decision.title}': the approval by {signoff.by} was given for different text than the "
                    "decision now has (text edited after approval).", (identifier,)))
    return issues


# ---------------------------------------------------------------------------------------------------------------
# Edge files (H26). A link is a record like a decision: the journal event that wrote it names its content hash and
# its actor, and the file must agree. A hand-added edge (no event), an edge edited after it was journaled, or an edge
# whose created_by is not the journaled actor can no longer pass for a person's triage waiver.
# ---------------------------------------------------------------------------------------------------------------

def edge_event(events: list[HashedEvent], edge_id: str) -> HashedEvent | None:
    """The newest journal event that wrote or deleted this edge, or None."""
    touching = [item for item in ordered(events)
                if any(c.kind == "edge" and c.record_id == edge_id for c in item.event.changes)]
    return touching[-1] if touching else None


def edge_change(event: JournalEvent, edge_id: str) -> RecordChange | None:
    return next((c for c in event.changes if c.kind == "edge" and c.record_id == edge_id), None)


def edge_issues(edges: dict, edge_hashes: dict[str, str], events: list[HashedEvent],
                titles: dict[str, str] | None = None, only: set[str] | None = None) -> list[Issue]:
    """Errors for edge files the journal does not back: ``unjournaled_edge``, ``edge_hash_mismatch``, ``edge_actor_mismatch``."""
    titles = titles or {}
    index: dict[str, HashedEvent] = {}
    writers: dict[str, set[str]] = {}
    counts: dict[str, int] = {}
    for item in ordered(events):
        for change in item.event.changes:
            if change.kind == "edge":
                index[change.record_id] = item
                counts[change.record_id] = counts.get(change.record_id, 0) + 1
                if change.change != "deleted":
                    writers.setdefault(change.record_id, set()).add(item.event.actor.label())
    issues: list[Issue] = []
    if only is None:
        # Whole tree (no base): an edge the journal says exists (its newest event is not a delete) but has no file was
        # deleted by hand. Review has a base to compare with; this is what verify can say without one.
        for edge_id, item in sorted(index.items()):
            change = edge_change(item.event, edge_id)
            if edge_id not in edges and change is not None and change.change != "deleted":
                issues.append(Issue(
                    "edge_file_missing", "error",
                    f"Edge {edge_id} is in the journal (event {item.event.event_id}, {item.event.action} by "
                    f"{item.event.actor.display()}) but its file is gone and no later event deletes it. Links are removed "
                    "with `decigraph unlink`; a hand-deleted edge file can hide a conflicts_with link.",
                    tuple(item.event.decision_ids[:2]), f".decisions/graph/edges/{edge_id}.json"))
    for edge_id, edge in sorted(edges.items()):
        if only is not None and edge_id not in only:
            continue
        ends = (edge.source_id, edge.target_id)
        label = (f"{edge.relation.value.replace('_', ' ')} link between "
                 f"'{titles.get(edge.source_id, edge.source_id)}' and '{titles.get(edge.target_id, edge.target_id)}'")
        item = index.get(edge_id)
        change = edge_change(item.event, edge_id) if item is not None else None
        if item is None or change is None or change.change == "deleted":
            issues.append(Issue(
                "unjournaled_edge", "error",
                f"The {label} has no journal event that created it. Links are recorded with `decigraph link`; a "
                "hand-added edge file counts for nothing (it cannot settle triage).", ends, f".decisions/graph/edges/{edge_id}.json"))
            continue
        # Two branches that made the same link each journaled it; the merge driver joins the two files, so the
        # merged file matches neither event. It is accepted when the creator is one of the journaled actors.
        merged = counts.get(edge_id, 0) > 1
        if merged:
            if edge.created_by is not None and edge.created_by.lower() not in writers.get(edge_id, set()):
                issues.append(Issue(
                    "edge_actor_mismatch", "error",
                    f"The {label} says it was created by {edge.created_by}, which none of the journal events that "
                    "wrote it records.", ends, f".decisions/graph/edges/{edge_id}.json"))
            continue
        if change.after_hash is not None and edge_hashes.get(edge_id) not in (None, change.after_hash):
            issues.append(Issue(
                "edge_hash_mismatch", "error",
                f"The {label} was edited after journal event {item.event.event_id} wrote it (the file's hash is "
                "not the one the journal recorded).", ends, f".decisions/graph/edges/{edge_id}.json"))
        if edge.created_by is not None and edge.created_by.lower() != item.event.actor.label():
            issues.append(Issue(
                "edge_actor_mismatch", "error",
                f"The {label} says it was created by {edge.created_by}, but the journal event that wrote it "
                f"({item.event.event_id}) records {item.event.actor.label()}.", ends, f".decisions/graph/edges/{edge_id}.json"))
    return issues
