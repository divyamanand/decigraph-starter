"""Process boundary checks; actual child for deadline and resource enforcement."""
import sys

import pytest

from decigraph import formal_worker as worker
from decigraph.formal_io import result_exit_code
from decigraph.formal_solver import CompileError
from .test_formal_constraints import num, op, snapshot, var


def payload():
    return snapshot([op("eq", var("app.x"), num(1))]).model_dump_json()


def test_formal_worker_real_round_trip_and_memory_reporting():
    result = worker.run_isolated("verify", payload())
    assert result["status"] == "SAT"
    assert result["witness"]["app.x"]["value"] == "1"
    assert result["authoritative"] is False
    limits = result["resource_limits"]
    assert limits["worker_wall_ms"] == 5000 + worker._STARTUP_GRACE_MS
    if sys.platform.startswith("linux"):
        assert limits["memory_limit_enforced"]
        assert 0 < limits["memory_limit_bytes"] <= worker.MEMORY_LIMIT_BYTES
    else:
        assert limits["memory_limit_enforced"] is False
        assert limits["memory_limit_bytes"] is None


def test_formal_worker_hard_deadline_is_unknown(monkeypatch):
    monkeypatch.setattr(worker, "_STARTUP_GRACE_MS", 50)
    monkeypatch.setattr(worker, "_command",
                        lambda: [sys.executable, "-c", "import time; time.sleep(30)"])
    result = worker.run_isolated("verify", payload(), timeout_ms=1)
    assert result["status"] == "UNKNOWN"
    assert "deadline" in result["reason"]
    assert result_exit_code(result) == 2
    result = worker.run_isolated("simulate", payload(), proposed_json=payload(), timeout_ms=1)
    assert result["comparison_complete"] is False
    assert result["base"]["status"] == result["proposed"]["status"] == "UNKNOWN"
    assert result_exit_code(result["proposed"]) == 2


def test_formal_worker_crash_and_malformed_output_never_succeed(monkeypatch):
    for code in ("raise SystemExit(7)", "print('invalid output')"):
        monkeypatch.setattr(worker, "_command", lambda: [sys.executable, "-c", code])
        result = worker.run_isolated("verify", payload())
        assert result["status"] == "UNKNOWN"
        assert result_exit_code(result) == 2


def test_formal_worker_output_cap_and_concurrency(monkeypatch):
    monkeypatch.setattr(worker, "MAX_OUTPUT_BYTES", 128)
    monkeypatch.setattr(worker, "_command",
                        lambda: [sys.executable, "-c", "import sys; sys.stdin.buffer.read(); print('x' * 1024)"])
    result = worker.run_isolated("verify", payload())
    assert result["status"] == "UNKNOWN"
    assert "output limit" in result["reason"]
    assert worker._SLOTS.acquire(blocking=False)
    assert worker._SLOTS.acquire(blocking=False)
    try:
        result = worker.run_isolated("verify", payload())
        assert "concurrency" in result["reason"]
    finally:
        worker._SLOTS.release()
        worker._SLOTS.release()


def test_formal_worker_invalid_input_and_strict_memory_policy(monkeypatch):
    with pytest.raises(CompileError, match="duplicate JSON"):
        worker.run_isolated("verify", '{"symbols": [], "symbols": []}')
    with pytest.raises(CompileError, match="Unicode"):
        worker.run_isolated("verify", '\ud800')
    with pytest.raises(CompileError, match="4 MiB"):
        worker.run_isolated("verify", "x" * (4 * 1024 * 1024 + 1))
    monkeypatch.setattr(worker.sys, "platform", "win32")
    result = worker.run_isolated("verify", payload(), require_memory_limit=True)
    assert result["status"] == "UNKNOWN"
    assert "memory limit unavailable" in result["reason"]
    monkeypatch.setenv("DECIGRAPH_FORMAL_REQUIRE_MEMORY_LIMIT", "1")
    assert worker.run_isolated("verify", payload())["status"] == "UNKNOWN"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux RLIMIT_AS enforcement")
def test_formal_worker_linux_address_space_limit_in_child():
    import subprocess
    code = (
        "from decigraph.formal_worker import _apply_memory_limit; "
        "import resource; "
        "limit = _apply_memory_limit(); "
        "assert resource.getrlimit(resource.RLIMIT_AS) == (limit, limit); "
        "exec('try:\\n bytearray(limit + 1)\\nexcept MemoryError:\\n pass\\nelse:\\n raise AssertionError(\\\"allocation escaped cap\\\")')"
    )
    result = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, timeout=10)
    assert result.returncode == 0, result.stderr.decode(errors="replace")


def test_partial_worker_responses_are_unknown(monkeypatch):
    import json
    partial = {"status": "SAT", "coverage": "declared_complete", "authoritative": False}
    for operation, result in (
        ("verify", partial),
        ("simulate", {"base": partial, "proposed": partial, "comparison_complete": True,
                      "authoritative": False}),
    ):
        envelope = {"memory_limit_bytes": worker.MEMORY_LIMIT_BYTES, "result": result}
        code = "print(" + repr(json.dumps(envelope)) + ")"
        monkeypatch.setattr(worker, "_command", lambda: [sys.executable, "-c", code])
        response = worker.run_isolated(operation, payload(), proposed_json=payload())
        report = response if operation == "verify" else response["proposed"]
        assert report["status"] == "UNKNOWN"
        if operation == "simulate":
            assert response["comparison_complete"] is False


def test_malformed_error_envelope_is_unknown(monkeypatch):
    import json
    envelope = {"memory_limit_bytes": worker.MEMORY_LIMIT_BYTES, "error": {"bogus": 1}}
    code = "print(" + repr(json.dumps(envelope)) + ")"
    monkeypatch.setattr(worker, "_command", lambda: [sys.executable, "-c", code])
    result = worker.run_isolated("verify", payload())
    assert result["status"] == "UNKNOWN"
    assert "invalid formal worker response" in result["reason"]


def test_output_cap_stops_streaming_child_before_it_finishes(monkeypatch, tmp_path):
    marker = tmp_path / "finished"
    monkeypatch.setattr(worker, "MAX_OUTPUT_BYTES", 128)
    code = ("import sys, pathlib; "
            "sys.stdout.write('x' * 1048576); sys.stdout.flush(); "
            f"pathlib.Path({str(marker)!r}).touch()")
    monkeypatch.setattr(worker, "_command", lambda: [sys.executable, "-c", code])
    for _ in range(3):
        result = worker.run_isolated("verify", payload())
        assert result["status"] == "UNKNOWN"
        assert "output limit" in result["reason"]
    assert not marker.exists()
    assert worker._SLOTS.acquire(blocking=False)
    worker._SLOTS.release()


def test_repeated_timeout_kills_child_and_releases_slots(monkeypatch, tmp_path):
    import os
    import time
    monkeypatch.setattr(worker, "_STARTUP_GRACE_MS", 200)
    path = tmp_path / "pid"
    code = f"import os,time; open({str(path)!r},'w').write(str(os.getpid())); time.sleep(30)"
    monkeypatch.setattr(worker, "_command", lambda: [sys.executable, "-c", code])
    for _ in range(3):
        path.unlink(missing_ok=True)
        result = worker.run_isolated("verify", payload(), timeout_ms=1)
        assert result["status"] == "UNKNOWN"
        pid = int(path.read_text())
        if sys.platform.startswith("linux"):
            with pytest.raises(ProcessLookupError):
                os.kill(pid, 0)
    assert worker._SLOTS.acquire(blocking=False)
    assert worker._SLOTS.acquire(blocking=False)
    worker._SLOTS.release()
    worker._SLOTS.release()


def test_transport_failure_and_memory_policy_platforms(monkeypatch):
    monkeypatch.setattr(worker, "_command", lambda: ["/nonexistent/decigraph-worker"])
    assert worker.run_isolated("verify", payload())["status"] == "UNKNOWN"
    for platform in ("darwin", "win32"):
        monkeypatch.setattr(worker.sys, "platform", platform)
        result = worker.run_isolated("simulate", payload(), proposed_json=payload(),
                                     require_memory_limit=True)
        assert not result["comparison_complete"]
        assert result["resource_limits"]["memory_limit_enforced"] is False


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux resource limits")
def test_inherited_limit_and_limit_setup_failure_in_children():
    import subprocess
    code = '''
import resource
from decigraph.formal_worker import _apply_memory_limit, MEMORY_LIMIT_BYTES
cap = 256 * 1024 * 1024
resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
assert _apply_memory_limit() == cap
assert resource.getrlimit(resource.RLIMIT_AS) == (cap, cap)
'''
    result = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, timeout=10)
    assert result.returncode == 0, result.stderr.decode(errors="replace")


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux resource limits")
def test_limit_setup_failure_fails_closed(monkeypatch):
    code = ("import resource; "
            "resource.setrlimit=lambda *args: (_ for _ in ()).throw(OSError('denied')); "
            "from decigraph.formal_worker import _main; _main()")
    monkeypatch.setattr(worker, "_command", lambda: [sys.executable, "-I", "-c", code])
    result = worker.run_isolated("verify", payload())
    assert result["status"] == "UNKNOWN"
    assert result["resource_limits"]["memory_limit_enforced"] is False


@pytest.mark.parametrize("stage", ["parse", "compile_solve", "simulate", "emit"])
def test_deadline_reaps_real_worker_during_each_stage(monkeypatch, tmp_path, stage):
    import os
    monkeypatch.setattr(worker, "_STARTUP_GRACE_MS", 700)
    pidfile = tmp_path / "pid"
    stagefile = tmp_path / "stage"
    code = f'''
import os, time
open({str(pidfile)!r}, "w").write(str(os.getpid()))
import decigraph.formal_worker as w
import decigraph.formal_io as io
import decigraph.formal_solver as solver
import decigraph.formal_simulation as simulation
def stall(*args, **kwargs):
    open({str(stagefile)!r}, "w").write("entered")
    time.sleep(30)
if {stage!r} == "parse": io.parse_snapshot = stall
elif {stage!r} == "compile_solve": solver.verify_constraints = stall
elif {stage!r} == "simulate": simulation.compare_snapshots = stall
else: w._emit = stall
w._main()
'''
    monkeypatch.setattr(worker, "_command", lambda: [sys.executable, "-I", "-c", code])
    operation = "simulate" if stage == "simulate" else "verify"
    result = worker.run_isolated(operation, payload(), proposed_json=payload(), timeout_ms=1)
    report = result if operation == "verify" else result["proposed"]
    assert report["status"] == "UNKNOWN"
    assert "deadline" in report["reason"]
    assert stagefile.read_text() == "entered"
    if operation == "simulate":
        assert result["comparison_complete"] is False
    if sys.platform.startswith("linux"):
        with pytest.raises(ProcessLookupError):
            os.kill(int(pidfile.read_text()), 0)
