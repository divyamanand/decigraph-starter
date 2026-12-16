"""Read-only comparison of caller-supplied formal snapshots.

Enumerate inclusion-minimal unsatisfiable subsets with bounded search.
No claim of completeness when a check or time budget is exhausted.
"""
from __future__ import annotations

from collections import deque
from time import monotonic
import json

from decigraph.formal_model import Snapshot
from decigraph.formal_solver import CompileError, verify_constraints


def _symbols(expr):
    if expr.op in ("var", "enum"):
        yield expr.name
    for arg in expr.args:
        yield from _symbols(arg)


def _identity(snapshot):
    declarations = {s.name: s.model_dump(mode="json") for s in snapshot.symbols}
    for s in declarations.values():
        s["choices"] = sorted(s["choices"])
    for c in snapshot.constraints:
        for name in _symbols(c.expression):
            if name not in declarations:
                raise CompileError(f"{c.id}: undeclared symbol: {name}")
    return {
        c.id: json.dumps({
            "id": c.id, "decision_id": c.decision_id,
            "expression": c.expression.model_dump(mode="json"),
            "symbols": [declarations[name] for name in sorted(set(_symbols(c.expression)))],
        }, sort_keys=True, separators=(",", ":"))
        for c in snapshot.constraints
    }


def _subset(snapshot, ids):
    # Partial subsets are diagnostic queries, not complete formalizations.
    return Snapshot(
        decisions=tuple(d.model_copy(update={"coverage": "partial"})
                        for d in snapshot.decisions),
        symbols=snapshot.symbols,
        constraints=tuple(c for c in snapshot.constraints if c.id in ids),
    )


def _enumerate(snapshot, *, timeout_ms, max_checks):
    deadline = monotonic() + timeout_ms / 1000
    full = frozenset(c.id for c in snapshot.constraints)
    checks = 0
    cache = {}
    cores = set()
    incomplete = []

    def check(ids):
        nonlocal checks
        if ids in cache:
            return cache[ids]
        remaining = int((deadline - monotonic()) * 1000)
        if checks >= max_checks or remaining < 1:
            if "search budget exhausted" not in incomplete:
                incomplete.append("search budget exhausted")
            return None
        checks += 1
        result = verify_constraints(snapshot if ids == full else _subset(snapshot, ids),
                                    timeout_ms=min(remaining, 60000))
        cache[ids] = result
        if result["status"] == "UNKNOWN":
            incomplete.append(result["reason"])
        return result

    root = check(full)
    if root is None:
        return {"status": "UNKNOWN", "reason": "search budget exhausted",
                "coverage": "incomplete", "authoritative": False}, [], False, checks, incomplete
    if root["status"] != "UNSAT":
        return root, [], root["status"] == "SAT", checks, incomplete

    pending = deque([full])
    scheduled = {full}
    seen = set()
    while pending:
        candidate = pending.popleft()
        if candidate in seen:
            continue
        seen.add(candidate)
        result = check(candidate)
        if result is None:
            break
        if result["status"] != "UNSAT":
            continue
        core = frozenset(result["constraint_ids"])
        # Deletion-based minimization. UNKNOWN is never evidence of minimality.
        minimal = True
        for cid in sorted(core):
            trial = core - {cid}
            reduced = check(trial)
            if reduced is None or reduced["status"] == "UNKNOWN":
                minimal = False
                break
            if reduced["status"] == "UNSAT":
                core = trial
        if not minimal:
            break
        cores.add(tuple(sorted(core)))
        # Every different minimal core omits at least one element of this core.
        # Branch from the entire candidate, not just the solver-selected core.
        for cid in sorted(core):
            if len(scheduled) >= max_checks:
                if "candidate budget exhausted" not in incomplete:
                    incomplete.append("candidate budget exhausted")
                break
            child = candidate - {cid}
            if child not in scheduled:
                scheduled.add(child)
                pending.append(child)
    complete = not incomplete and not pending
    return root, sorted(cores), complete, checks, incomplete


def compare_snapshots(base: Snapshot, proposed: Snapshot, *,
                      timeout_ms: int = 5000, max_checks: int = 64):
    """Compare syntactically identified minimal cores, not logical equivalence.

    Budgets apply independently per snapshot. Findings remain proven even
    when enumeration is incomplete; absence of findings is not a guarantee.
    """
    if type(timeout_ms) is not int or not 1 <= timeout_ms <= 60000:
        raise CompileError("timeout must be 1..60000 ms")
    if type(max_checks) is not int or not 1 <= max_checks <= 256:
        raise CompileError("max_checks must be 1..256")
    before, old_cores, old_complete, old_checks, old_reasons = _enumerate(
        base, timeout_ms=timeout_ms, max_checks=max_checks)
    after, new_cores, new_complete, new_checks, new_reasons = _enumerate(
        proposed, timeout_ms=timeout_ms, max_checks=max_checks)
    # Full checks compile all expressions before identity extraction.
    old, new = _identity(base), _identity(proposed)
    def shared(core):
        return all(cid in old and cid in new and old[cid] == new[cid] for cid in core)

    def describe(core, snapshot):
        records = {c.id: c for c in snapshot.constraints}
        return {"constraint_ids": list(core),
                "decision_ids": sorted({records[cid].decision_id for cid in core}),
                "scopes": sorted({records[cid].scope for cid in core}),
                "constraints": [records[cid].model_dump(mode="json") for cid in core]}

    existing = sorted(set(c for c in old_cores + new_cores if shared(c)))
    changed_ids = sorted(cid for cid in old.keys() | new.keys() if old.get(cid) != new.get(cid))
    changed_decisions = sorted({c.decision_id for s in (base, proposed)
                                for c in s.constraints if c.id in changed_ids}
                               | {d.decision_id for d in base.decisions if d not in proposed.decisions}
                               | {d.decision_id for d in proposed.decisions if d not in base.decisions})
    return {
        "base": before, "proposed": after,
        "new_conflicts": [describe(c, proposed) for c in new_cores if not shared(c)],
        "existing_conflicts": [describe(c, proposed) for c in existing],
        "resolved_conflicts": [describe(c, base) for c in old_cores if not shared(c)],
        "comparison_complete": old_complete and new_complete,
        "incomplete_reasons": {"base": old_reasons, "proposed": new_reasons},
        "checks": {"base": old_checks, "proposed": new_checks},
        "changed_constraint_ids": changed_ids, "directly_changed_decision_ids": changed_decisions,
        "identity_semantics": "syntactic minimal cores; changed formulas or declarations are distinct",
        "authoritative": False,
    }
