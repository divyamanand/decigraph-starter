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
