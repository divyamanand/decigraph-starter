"""Bounded JSON input for experimental read-only formal tools."""
from __future__ import annotations

import json
from pathlib import Path

from decigraph.formal_model import Snapshot
from decigraph.formal_solver import CompileError

MAX_INPUT_BYTES = 4 * 1024 * 1024


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise CompileError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def parse_snapshot(payload: str | bytes) -> Snapshot:
    if isinstance(payload, str):
        try:
            payload = payload.encode("utf-8")
        except UnicodeError as exc:
            raise CompileError("invalid snapshot Unicode") from exc
    if len(payload) > MAX_INPUT_BYTES:
        raise CompileError("formal snapshot exceeds 4 MiB")
    try:
        data = json.loads(payload.decode("utf-8"), object_pairs_hook=_unique)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise CompileError("invalid or excessively nested snapshot JSON") from exc
    return Snapshot.model_validate(data)


def read_snapshot(path: str) -> Snapshot:
    try:
        with Path(path).open("rb") as stream:
            return parse_snapshot(stream.read(MAX_INPUT_BYTES + 1))
    except OSError as exc:
        raise CompileError(f"unable to read formal snapshot: {exc}") from exc


def result_exit_code(result):
    """Zero means SAT with declared complete coverage, never approval."""
    if result["status"] == "UNSAT":
        return 1
    if result["status"] != "SAT" or result["coverage"] != "declared_complete":
        return 2
    return 0


def focus_result(snapshot, result, decision_id):
    if decision_id is None:
        return result
    if not any(d.decision_id == decision_id for d in snapshot.decisions):
        raise CompileError(f"unknown decision: {decision_id}")
    # Full-snapshot verification is mandatory even for a focused report.
    return {**result, "focus_decision_id": decision_id,
            "focus_constraints": [c.model_dump(mode="json") for c in
                                  sorted(snapshot.constraints, key=lambda c: c.id)
                                  if c.decision_id == decision_id]}
