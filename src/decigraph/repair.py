"""``decigraph repair``: re-link decisions whose journal chain forked and whose merged file no longer matches.

When two branches both change one decision, the journal merges as a plain union of event files, but the decision
file itself conflicts in Git. Whoever resolves the conflict keeps one branch's file. If that is not the file the
newest event recorded, ``verify`` (and ``review``) report ``hash_mismatch``. Repair appends one journaled
``relink`` event that records the kept file, so the newest event vouches for exactly the bytes in the tree.

It is deliberately narrow. It acts only when (1) the chain really forked (two or more ordinary events that no later
event follows wrote different files) and (2) the file on disk is byte-for-byte one of those files. Anything else is
a hand edit and is refused: repair can choose between versions the branches wrote, never approve new text.
When the branches disagree about the status (one accepted it, one rejected it) choosing is a decision, so it needs
a person the policy allows to approve. ``review`` and ``verify`` re-check every relink (``relink_unjustified``).
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path

from decigraph.integrity import content_hash
from decigraph.graph.journal import HashLineage
from decigraph import merge_driver
from decigraph import review as review_module
from decigraph import verify
from decigraph.service.actors import Actor
from decigraph.service.errors import InvalidAction
from decigraph.service.journal import JournalEvent, JournalRepository, RecordChange, read_causal_snapshot, serialize_event
from decigraph.service.lock import ActionLock
from decigraph.service.policy import DecisionPolicy
from decigraph.service.unit_of_work import UnitOfWork


MIN_KEEP_PREFIX = 8        # hex characters AFTER "dec_" that --keep-over-rejection needs ("dec_" alone matched all)


def keep_name(name: str) -> str:
    """The hex part of a --keep-over-rejection value ("dec_3fa9c1d2" and "3fa9c1d2" both give "3fa9c1d2")."""
    name = (name or "").strip()
    return name[4:] if name.startswith("dec_") else name


def keep_name_ok(name: str) -> bool:
    return len(keep_name(name)) >= MIN_KEEP_PREFIX


def names_decision(name: str, decision_id: str) -> bool:
    return keep_name_ok(name) and decision_id.startswith("dec_" + keep_name(name))


@dataclass(frozen=True)
class RepairItem:
    decision_id: str
    title: str
    action: str                       # "relink" or "refuse"
    reason: str
    kept_status: str | None = None
    other_statuses: tuple[str, ...] = ()
    current_hash: str | None = None
    revision: int | None = None
    dropped: tuple[str, ...] = ()      # journal changes of the branch(es) the kept file does not contain
    dropped_refs: tuple[str, ...] = ()   # the same, short ("amend <event id> by <actor>"), recorded in the relink note
    parents: tuple[tuple[str, str], ...] = ()    # merge only: (file hash, journal event file hash) of each merged branch

    frontier: tuple[str, ...] = ()   # exact journal heads observed by the planner

    @property
    def decides(self) -> bool:
        """Does choosing the kept file also choose between different outcomes (accept vs reject)?"""
        return bool(set(self.other_statuses) - {self.kept_status})


def _guard_rejection(item: RepairItem, group: list[verify.HashedEvent], named: tuple[str, ...]) -> RepairItem:
    """Refuse to keep a proposed/accepted file over a person's rejection unless the repairer named the decision."""
    if (item.kept_status not in verify.LIVE_STATUSES or "rejected" not in item.other_statuses
            or any(names_decision(name, item.decision_id) for name in named if name)):
        return item
    who = next((f"{e.event.actor.display()} ({e.event.event_id})" for e in group
                if e.event.action == "reject" and e.event.actor.kind == "human"), "a person")
    return RepairItem(
        item.decision_id, item.title, "refuse",
        f"keeping this file ({item.kept_status}) would silently reverse the rejection by {who}: the merge dropped it. "
        "Either restore the rejected file (`git checkout --ours -- <file>` or `--theirs`, whichever side holds it), or, if "
        f"a person really means to overrule the rejection, run `decigraph repair --acknowledge --keep-over-rejection "
        f"{item.decision_id}` as an approver (recorded in the journal).")


def plan(root: str | Path, directory: str = ".decisions", *, acknowledge: bool = False,
         keep_over_rejection: tuple[str, ...] = ()) -> list[RepairItem]:
    """What repair would do for every decision whose file does not match its newest journal event.

    With ``acknowledge`` it also plans a relink for each forked decision whose file already matches its newest
    event and that no relink has settled yet, so a merge that needed no repair stops being reported as a fork.
    """
    state = review_module.worktree_state(root, directory)
    from decigraph.approval_evidence import snapshot_lookup
    from decigraph.merge_evidence import MergeEvidence
    from decigraph import quorum
    evidence = MergeEvidence(snapshot_lookup(root, directory, states=(state,)),
                             DecisionPolicy.load(Path(root) / directory).required_approvals,
                             historical_policy=lambda: quorum.policy_history(root, directory))
    events = state.hashed_events()
    items: list[RepairItem] = []
    index = verify.changes_index(events)
    by_primary: dict[str, list[verify.HashedEvent]] = {}
    for item in verify.ordered(events):
        if item.primary:
            by_primary.setdefault(item.primary, []).append(item)
    for decision_id in sorted(state.decisions):
        current = state.decision_hashes.get(decision_id)
        if verify.check_merges(by_primary.get(decision_id, []), evidence=evidence):
            items.append(RepairItem(decision_id, state.decisions[decision_id].title, "refuse",
                                    "an earlier merge has unverified provenance; repair cannot build on that proof"))
            continue
        status = verify.check_record(events, decision_id, current, index)
        found_terminal = verify.terminal_event(events, decision_id, index, current)
        file_status = getattr(state.decisions[decision_id].status, "value", state.decisions[decision_id].status)
        if found_terminal is not None and file_status in verify.LIVE_STATUSES:
            terminal = found_terminal[1]
            items.append(RepairItem(
                decision_id, state.decisions[decision_id].title, "refuse",
                f"the file says {file_status}, but a branch recorded it as {terminal} and a {terminal} decision never "
                f"goes back to {file_status}, so repair will not record that choice. Keep the {terminal} file "
                "(`git checkout --theirs -- <file>` or `--ours`, whichever side holds it), add it and run "
                "`decigraph repair` again, or record a new decision with `decigraph propose` and `supersede`."))
            continue
        pending = (status == "ok" and verify.has_fork(by_primary.get(decision_id, []))
                   and bool(verify.dropped_changes(by_primary.get(decision_id, []), decision_id, current, evidence=evidence)))
        if status != "mismatch" and not (acknowledge and status == "ok") and not pending:
            continue
        decision = state.decisions[decision_id]
        title = decision.title
        group = by_primary.get(decision_id, [])
        ordinary = [item for item in group if item.event.action != verify.RELINK]
        followed = {parent for item in ordinary for parent in item.event.causal_parents()}
        tips = verify.fork_tips(group, decision_id)
        leaves: dict[str, str | None] = {hash_: tip.status for hash_, tip in tips.items()}
        leaf_events: dict[str, str] = {hash_: tip.event_hash for hash_, tip in tips.items()}
        if status == "ok" and pending and len(leaves) >= 2:
            found = verify.dropped_changes(group, decision_id, current, evidence=evidence)
            items.append(_guard_rejection(RepairItem(
                decision_id, title, "relink",
                "the merge kept one side of the file and dropped changes of the other branch; "
                "record that choice in the journal",
                kept_status=leaves.get(current), current_hash=current, revision=decision.revision,
                other_statuses=tuple(sorted({status_ or "" for hash_, status_ in leaves.items() if hash_ != current})),
                dropped=tuple(verify.dropped_message(title, item) for item in found),
                dropped_refs=tuple(verify.dropped_ref(item) for item in found)), group, keep_over_rejection))
        elif status == "ok":
            # A completed explicit join leaves one causal head, irrespective
            # of timestamps. Legacy proofs are retained for old histories.
            if any(item.event.join_parents is not None for item in group):
                settled = len(verify.causal_group(group, decision_id).heads(decision_id)) == 1
            else:
                newest_leaf = max((item.event.timestamp for item in ordinary if item.file_hash not in followed),
                                  default=None)
                settled = newest_leaf is not None and any(
                    item.event.action == verify.RELINK and item.event.timestamp > newest_leaf for item in group)
            # Two comment-only branches can share identical record bytes.
            # The distinct event heads still require explicit acknowledgement.
            open_heads = verify.causal_group(group, decision_id).heads(decision_id) if group else set()
            if len(open_heads) >= 2 and current in leaves and not settled:
                items.append(_guard_rejection(RepairItem(
                    decision_id, title, "relink",
                    "the merged branches both changed it and the file already matches the newest "
                    "event; record that the merge is settled",
                    kept_status=leaves.get(current), current_hash=current,
                    other_statuses=tuple(sorted({status_ or "" for hash_, status_ in leaves.items()
                                                 if hash_ != current})),
                    revision=decision.revision), group, keep_over_rejection))
        elif len(leaves) < 2:
            items.append(RepairItem(decision_id, title, "refuse",
                                    "its journal chain is not forked, so the file was changed by hand or the journal "
                                    "was altered; repair only resolves merges"))
        elif current not in leaves and (note := merge_driver.read_note(Path(root) / directory, decision_id)) \
                and note.get("result") == current and len(_note_parents(note, leaves)) >= 2:
            claimed = _note_parents(note, leaves)
            if not verify.verified_local_merge(group, decision_id, current, claimed, evidence):
                items.append(RepairItem(decision_id, title, "refuse", "the merge output cannot be reproduced from the claimed parent versions; restore a branch version or collect fresh approval"))
                continue
            parents = tuple((hash_, leaf_events[hash_]) for hash_ in claimed)
            found = verify.dropped_changes(group, decision_id, current, merge_parents=claimed, evidence=evidence)
            items.append(RepairItem(decision_id, title, "merge",
                                    f"the Git merge driver combined the {_combined_text(note)} of both branches; "
                                    "record the merge in the journal",
                                    kept_status=decision.status, current_hash=current, revision=decision.revision,
                                    parents=parents, dropped=tuple(verify.dropped_message(title, item) for item in found),
                                    dropped_refs=tuple(verify.dropped_ref(item) for item in found)))
        elif current not in leaves:
            items.append(RepairItem(decision_id, title, "refuse",
                                    "the file matches none of the versions the merged branches wrote, so it was edited "
                                    "by hand; resolve the merge by keeping one branch's file (git checkout --ours/--theirs)"))
        else:
            others = tuple(sorted({status or "" for hash_, status in leaves.items() if hash_ != current}))
            dropped = tuple(verify.dropped_message(title, item) for item in verify.dropped_changes(group, decision_id, current, evidence=evidence))
            items.append(_guard_rejection(RepairItem(
                decision_id, title, "relink", "the merge kept one branch's file; record that choice in the journal",
                kept_status=leaves[current], other_statuses=others, current_hash=current,
                revision=decision.revision, dropped=dropped,
                dropped_refs=tuple(verify.dropped_ref(item) for item in
                                   verify.dropped_changes(group, decision_id, current, evidence=evidence))), group, keep_over_rejection))
    # Bind the plan to the actual branch frontier, including comment-only
    # events that leave the decision file unchanged.
    journal_dir = Path(root) / directory / "journal"
    if any(item.action in ("relink", "merge") for item in items):
        topology, _ = read_causal_snapshot(journal_dir)
        items = [replace(item, frontier=tuple(sorted(topology.heads(item.decision_id))))
                 if item.action in ("relink", "merge") else item for item in items]
    return items


def _combined_text(note: dict) -> str:
    """What the driver merged, from its note ("approvals", "implementation records", or both)."""
    kinds = [kind for kind in note.get("combined") or () if kind in ("approvals", "implementation records")]
    return " and ".join(kinds) if kinds else "changes"


def _note_parents(note: dict, leaves: dict) -> list[str]:
    """The merge driver's parents that are open ends of the journal chain.

    When an earlier merge of the same decision was repaired in between, that merge's file (not the versions it
    combined) is the open end, so the driver's ``earlier`` results stand in for their parents.
    """
    return sorted(set(merge_driver.note_parent_hashes(note)) & leaves.keys())


def describe(item: RepairItem) -> str:
    if item.action == "merge":
        text = f"merge   '{item.title}' ({item.decision_id[:12]}): {item.reason}"
        if item.dropped:
            text += "\n" + "\n".join(f"  drops: {line}" for line in item.dropped)
        return text
    if item.action == "refuse":
        return f"refuse  '{item.title}' ({item.decision_id[:12]}): {item.reason}"
    extra = (f"; keeps {item.kept_status} over {', '.join(item.other_statuses)}" if item.decides else "")
    text = f"relink  '{item.title}' ({item.decision_id[:12]}): {item.reason}{extra}"
    if item.dropped:
        text += "\n" + "\n".join(f"  drops: {line}" for line in item.dropped)
    if item.kept_status == "proposed" and "accepted" in item.other_statuses:
        text += ("\n  note: the other branch ACCEPTED this decision. If that branch is (or will be) on the base branch, "
                 "review will refuse the changed text of an accepted decision even after a new accept. Routes that "
                 "pass: keep the accepted file (`git checkout --theirs -- <file>` or `--ours`, whichever side holds "
                 "it) and fix wording with `decigraph correct`, or record the new text as a new proposal with "
                 "`decigraph supersede`.")
    return text


def dropped_in_tree(root: str | Path, directory: str = ".decisions") -> list[str]:
    """merge_dropped_change messages for a tree that needs no repair (a merge kept the newest side)."""
    return [issue.message for issue in review_module.verify_worktree(root, directory).issues
            if issue.code == "merge_dropped_change"]


def apply(root: str | Path, items: list[RepairItem], actor: Actor, policy: DecisionPolicy,
          directory: str = ".decisions", *, now: datetime | None = None) -> list[JournalEvent]:
    """Append one ``relink`` event per relink item. Raises PolicyViolation when the actor may not decide."""
    todo = [item for item in items if item.action in ("relink", "merge")]
    if not todo:
        return []
    if len({item.decision_id for item in todo}) != len(todo):
        raise InvalidAction("duplicate decision in repair plan")
    base = Path(root) / directory
    journal = JournalRepository(base)
    written: list[JournalEvent] = []
    with ActionLock(base):
        # Re-run the proof against the locked tree. A caller cannot turn a
        # previously authorized repair into permission to bless edited bytes.
        fresh = {item.decision_id: item for item in plan(
            root, directory, acknowledge=True,
            keep_over_rejection=tuple(item.decision_id for item in todo if item.decides))}
        for item in todo:
            if fresh.get(item.decision_id) != item:
                raise InvalidAction(f"stale repair plan for {item.decision_id}; plan again")
            if item.decides:
                # Reload current policy as well as checking the caller's policy.
                DecisionPolicy.load(base).check("approve", actor)
                policy.check("approve", actor)
        state = review_module.worktree_state(root, directory)
        groups = verify.group_by_primary(state.hashed_events())
        unit = UnitOfWork()
        for item in todo:
            if len(item.frontier) < 2:
                raise InvalidAction(f"repair requires multiple causal heads for {item.decision_id}")
            group = groups.get(item.decision_id, [])
            by_hash = {entry.file_hash: entry for entry in group}
            lineage = HashLineage(by_hash)
            # Use the exact event head, not the newest filename or the newest
            # record writer. A comment can be the true tip of a branch.
            candidates = {head: verify._nearest_write(lineage, by_hash.get(head), item.decision_id)
                          for head in item.frontier}
            if any(change is None for change in candidates.values()):
                raise InvalidAction(f"repair cannot resolve all parent versions for {item.decision_id}")
            stamp = now or datetime.now(timezone.utc)
            if item.action == "merge":
                selected = tuple(sorted(event_hash for _, event_hash in item.parents))
                if len(selected) < 2 or not set(selected) <= set(item.frontier):
                    raise InvalidAction("merge parents no longer match the causal frontier")
                event = JournalEvent(
                    schema_version="1.2", timestamp=stamp, actor=actor, action=verify.MERGE,
                    decision_ids=[item.decision_id], note=verify.merge_note([digest for digest, _ in item.parents]),
                    prev_hash=selected[0], join_parents=selected,
                    changes=[RecordChange(record_id=item.decision_id, kind="decision", change="updated",
                                          after_revision=item.revision, after_status=item.kept_status,
                                          after_hash=item.current_hash)])
                unit.write(journal.path_for(event), serialize_event(event))
                written.append(event)
                remaining = set(item.frontier) - set(selected)
                if not remaining:
                    continue
                # A merge can retain a subset of branches. Record the explicit
                # choice of the merged version over the remaining branches.
                selected_head = content_hash(serialize_event(event))
                parents = tuple(sorted({selected_head, *remaining}))
                other_statuses = {candidates[head].after_status for head in remaining}
                if any(status != item.kept_status for status in other_statuses):
                    raise InvalidAction("partial merge with competing status outcomes requires explicit repair")
            else:
                eligible = sorted(head for head, change in candidates.items()
                                  if change.after_hash == item.current_hash
                                  and change.after_status == item.kept_status
                                  and change.after_revision == item.revision)
                if not eligible:
                    raise InvalidAction("no causal parent proves the selected repair version")
                selected_head = eligible[0]
                parents = item.frontier
            event = JournalEvent(
                schema_version="1.2", timestamp=stamp, actor=actor, action=verify.RELINK,
                decision_ids=[item.decision_id], join_parents=parents, prev_hash=selected_head,
                changes=[RecordChange(record_id=item.decision_id, kind="decision", change="updated",
                                      after_revision=item.revision, after_status=item.kept_status,
                                      after_hash=item.current_hash)],
                note=("relinked after a merge" + (f"; kept {item.kept_status} over {', '.join(item.other_statuses)}"
                                                  if item.decides else "")
                      + (f"; dropped {len(item.dropped)} change(s) of the other branch: " + "; ".join(item.dropped_refs)
                         if item.dropped else "")))
            unit.write(journal.path_for(event), serialize_event(event))
            written.append(event)
        unit.commit()
    return written
