"""Bounded local subprocess boundary for public formal CLI/MCP operations.

Direct library solver APIs remain trusted, in-process primitives. A worker
is not an OS security sandbox. Linux has a hard per-process address-space cap;
other platforms have a wall deadline but no portable hard memory cap here.
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import tempfile
from threading import BoundedSemaphore, Thread
from time import monotonic

MEMORY_LIMIT_BYTES = 768 * 1024 * 1024
MAX_OUTPUT_BYTES = 16 * 1024 * 1024
MAX_REQUEST_BYTES = 12 * 1024 * 1024
_STARTUP_GRACE_MS = 3000
_SLOTS = BoundedSemaphore(2)


def _unknown(operation, reason, limits):
    report = {"status": "UNKNOWN", "coverage": "incomplete",
              "reason": reason, "authoritative": False}
    if operation == "verify":
        return {**report, "resource_limits": limits}
    return {"base": dict(report), "proposed": dict(report),
            "new_conflicts": [], "existing_conflicts": [], "resolved_conflicts": [],
            "comparison_complete": False,
            "incomplete_reasons": {"worker": [reason]},
            "checks": None, "changed_constraint_ids": None,
            "directly_changed_decision_ids": None,
            "authoritative": False, "resource_limits": limits}


def _command():
    return [sys.executable, "-I", "-m", "decigraph.formal_worker"]


def run_isolated(operation, snapshot_json, *, proposed_json=None, decision_id=None,
                 timeout_ms=5000, max_checks=64, require_memory_limit=False):
    """Parse, compile, solve and explain in a fresh, time-bounded child.

    Solver timeout remains per snapshot. The enclosing worker deadline adds
    a fixed startup/transport allowance; process launch itself is OS-dependent.
    Resource exhaustion/crash/invalid worker response never implies SAT.
    """
    from decigraph.formal_io import bounded_snapshot_bytes
    from decigraph.formal_solver import CompileError

    if operation not in ("verify", "simulate"):
        raise CompileError("invalid formal operation")
    if type(timeout_ms) is not int or not 1 <= timeout_ms <= 60000:
        raise CompileError("timeout must be 1..60000 ms")
    if type(max_checks) is not int or not 1 <= max_checks <= 256:
        raise CompileError("max_checks must be 1..256")
    if decision_id is not None and (not isinstance(decision_id, str) or len(decision_id) > 160):
        raise CompileError("invalid focus decision")
    if operation == "simulate" and proposed_json is None:
        raise CompileError("proposed snapshot is required")
    wall_ms = timeout_ms * (2 if operation == "simulate" else 1) + _STARTUP_GRACE_MS
    limits = {"worker_wall_ms": wall_ms, "memory_limit_bytes": None,
              "max_output_bytes": MAX_OUTPUT_BYTES, "memory_limit_enforced": False}
    require_memory_limit = require_memory_limit or os.environ.get("DECIGRAPH_FORMAL_REQUIRE_MEMORY_LIMIT") == "1"
    if require_memory_limit and not sys.platform.startswith("linux"):
        return _unknown(operation, "hard memory limit unavailable on this platform", limits)

    def encode(payload):
        return base64.b64encode(bounded_snapshot_bytes(payload)).decode("ascii")

    request = {"operation": operation, "snapshot": encode(snapshot_json),
               "proposed": encode(proposed_json) if operation == "simulate" else None,
               "decision_id": decision_id, "timeout_ms": timeout_ms, "max_checks": max_checks}
    raw = json.dumps(request).encode("utf-8")
    if len(raw) > MAX_REQUEST_BYTES:
        raise CompileError("formal worker request too large")
    if not _SLOTS.acquire(blocking=False):
        return _unknown(operation, "formal worker concurrency limit reached", limits)
    try:
        with tempfile.TemporaryFile() as input_file:
            input_file.write(raw)
            input_file.seek(0)
            try:
                process = subprocess.Popen(_command(), stdin=input_file, stdout=subprocess.PIPE,
                                           stderr=subprocess.DEVNULL)
            except OSError:
                return _unknown(operation, "formal worker could not start", limits)
            deadline = monotonic() + wall_ms / 1000
            output = []
            def read_output():
                try:
                    data = process.stdout.read(MAX_OUTPUT_BYTES + 1)
                    output.append(data)
                    if len(data) > MAX_OUTPUT_BYTES:
                        process.kill()
                except OSError:
                    pass
                finally:
                    process.stdout.close()
            reader = Thread(target=read_output, daemon=True)
            reader.start()
            try:
                process.wait(timeout=max(0, deadline - monotonic()))
                reader.join(timeout=max(0, deadline - monotonic()))
                if reader.is_alive():
                    return _unknown(operation, "formal worker wall deadline exceeded", limits)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                reader.join(timeout=1)
                return _unknown(operation, "formal worker wall deadline exceeded", limits)
            if output and len(output[0]) > MAX_OUTPUT_BYTES:
                return _unknown(operation, "formal worker output limit exceeded", limits)
            if process.returncode != 0:
                return _unknown(operation, "formal worker failed or exceeded a resource limit", limits)
            if not output:
                return _unknown(operation, "formal worker transport unavailable", limits)
            data = output[0]
        try:
            envelope = json.loads(data)
            if not isinstance(envelope, dict):
                raise ValueError("invalid envelope")
            memory_limit = envelope.get("memory_limit_bytes")
            if type(memory_limit) is int and 0 < memory_limit <= MEMORY_LIMIT_BYTES:
                limits.update(memory_limit_bytes=memory_limit, memory_limit_enforced=True)
            if (sys.platform.startswith("linux") or require_memory_limit) and not limits["memory_limit_enforced"]:
                return _unknown(operation, "formal worker memory limit not established", limits)
            if envelope.get("error") is not None:
                if not isinstance(envelope["error"], str) or "result" in envelope:
                    raise ValueError("invalid error envelope")
                raise CompileError(envelope["error"])
            result = envelope["result"]
            if not isinstance(result, dict) or result.get("authoritative") is not False:
                raise ValueError("invalid result")
            def valid_report(report):
                if not (isinstance(report, dict) and report.get("authoritative") is False
                        and report.get("coverage") in ("declared_complete", "incomplete")):
                    return False
                status = report.get("status")
                if status == "UNKNOWN":
                    return isinstance(report.get("reason"), str)
                if not (type(report.get("constraint_count")) is int
                        and isinstance(report.get("unformalized_decisions"), list)
                        and isinstance(report.get("draft_constraints"), list)):
                    return False
                if status == "SAT":
                    return isinstance(report.get("witness"), dict)
                if status == "UNSAT":
                    return (all(isinstance(report.get(k), list) for k in
                                ("constraint_ids", "decision_ids", "core"))
                            and isinstance(report.get("explanation"), str))
                return False
            if operation == "verify":
                if not valid_report(result):
                    raise ValueError("invalid verification status")
            else:
                if (not isinstance(result.get("comparison_complete"), bool)
                    or any(not valid_report(result[key]) for key in ("base", "proposed"))
                    or not all(isinstance(result.get(k), list) for k in
                               ("new_conflicts", "existing_conflicts", "resolved_conflicts",
                                "changed_constraint_ids", "directly_changed_decision_ids"))
                    or not isinstance(result.get("incomplete_reasons"), dict)
                    or not isinstance(result.get("checks"), dict)
                    or not isinstance(result.get("identity_semantics"), str)
                    or (result["comparison_complete"] and any(result[k]["status"] == "UNKNOWN"
                                                              for k in ("base", "proposed")))):
                    raise ValueError("invalid simulation result")
        except CompileError:
            raise
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            return _unknown(operation, "invalid formal worker response", limits)
        return {**result, "resource_limits": limits}
    except OSError:
        return _unknown(operation, "formal worker transport unavailable", limits)
    finally:
        _SLOTS.release()


def _apply_memory_limit():
    if not sys.platform.startswith("linux"):
        return None
    import resource
    soft, hard = resource.getrlimit(resource.RLIMIT_AS)
    limit = min([MEMORY_LIMIT_BYTES] + [n for n in (soft, hard) if n != resource.RLIM_INFINITY])
    resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_OUTPUT_BYTES, MAX_OUTPUT_BYTES))
    return limit


def _emit(envelope):
    # Incremental JSON encoding bounds bytes written even on platforms where
    # RLIMIT_FSIZE is unavailable. Partial output is never a successful result.
    count = 0
    for chunk in json.JSONEncoder(ensure_ascii=True, separators=(",", ":")).iterencode(envelope):
        data = chunk.encode("ascii")
        count += len(data)
        if count > MAX_OUTPUT_BYTES:
            raise RuntimeError("formal worker output limit exceeded")
        sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()


def _main():
    memory_limit = _apply_memory_limit()
    from decigraph.formal_io import parse_snapshot, focus_result
    from decigraph.formal_solver import verify_constraints
    from decigraph.formal_simulation import compare_snapshots

    try:
        raw = sys.stdin.buffer.read(MAX_REQUEST_BYTES + 1)
        if len(raw) > MAX_REQUEST_BYTES:
            raise ValueError("formal worker request too large")
        request = json.loads(raw)
        snapshot = parse_snapshot(base64.b64decode(request["snapshot"], validate=True))
        if request["operation"] == "verify":
            result = focus_result(snapshot, verify_constraints(snapshot, timeout_ms=request["timeout_ms"]),
                                  request["decision_id"])
        elif request["operation"] == "simulate":
            proposed = parse_snapshot(base64.b64decode(request["proposed"], validate=True))
            result = compare_snapshots(snapshot, proposed, timeout_ms=request["timeout_ms"],
                                       max_checks=request["max_checks"])
        else:
            raise ValueError("invalid formal operation")
        envelope = {"result": result, "memory_limit_bytes": memory_limit}
    except ValueError as exc:
        envelope = {"error": str(exc)[:4096], "memory_limit_bytes": memory_limit}
    _emit(envelope)


if __name__ == "__main__":
    _main()
