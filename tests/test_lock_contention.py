"""X13: configurable lock timeout, backoff with jitter, and 20 concurrent writer processes."""
import subprocess
import sys
import textwrap

import pytest

from decigraph import DecisionService
from decigraph.service import RepositoryBusy
from decigraph.service import lock as lock_module
from decigraph.service.lock import ActionLock, resolve_timeout


def test_timeout_comes_from_env_then_config_then_default(tmp_path):
    base = tmp_path / ".decisions"
    base.mkdir()
    assert resolve_timeout(base, env={}) == lock_module.DEFAULT_TIMEOUT >= 30
    (base / "config.yaml").write_text("lock_timeout_seconds: 7\n", encoding="utf-8")
    assert resolve_timeout(base, env={}) == 7
    assert resolve_timeout(base, env={"DECIGRAPH_LOCK_TIMEOUT": "2.5"}) == 2.5
    assert resolve_timeout(base, env={"DECIGRAPH_LOCK_TIMEOUT": "junk"}) == 7
    (base / "config.yaml").write_text("{{ not yaml", encoding="utf-8")
    assert resolve_timeout(base, env={}) == lock_module.DEFAULT_TIMEOUT


def test_config_accepts_lock_timeout(tmp_path):
    from decigraph.service.policy import DecisionPolicy
    (tmp_path / "config.yaml").write_text("lock_timeout_seconds: 45\n", encoding="utf-8")
    assert DecisionPolicy.load(tmp_path).lock_timeout_seconds == 45


def test_backoff_grows_is_capped_and_jittered():
    delays = [lock_module.backoff_delay(n, rand=lambda: 0.5) for n in range(12)]
    assert delays[0] < delays[3] and max(delays) <= lock_module.MAX_BACKOFF * 1.5
    spread = {lock_module.backoff_delay(6) for _ in range(30)}
    assert len(spread) > 5                                  # jitter: writers do not retry in lockstep


def test_busy_message_names_the_timeout_setting(tmp_path):
    base = tmp_path / ".decisions"
    base.mkdir()
    with ActionLock(base):
        pass
    holder = ActionLock(base, timeout=1)
    holder.__enter__()
    try:
        import threading
        errors = []

        def other():
            try:
                with ActionLock(base, timeout=0.2):
                    pass
            except RepositoryBusy as exc:
                errors.append(str(exc))
        t = threading.Thread(target=other)
        t.start(); t.join()
        assert errors and "DECIGRAPH_LOCK_TIMEOUT" in errors[0]
    finally:
        holder.__exit__(None, None, None)


def test_twenty_concurrent_writer_processes_lose_nothing(git_repo):
    DecisionService(git_repo)
    script = textwrap.dedent("""
        import sys
        from decigraph import Decision, DecisionService
        from decigraph.service import Actor
        n = sys.argv[2]
        service = DecisionService(sys.argv[1])
        for k in range(2):
            service.propose(Decision(title=f"Decision {n} part {k}", summary="S"), actor=Actor.human("p" + n))
    """)
    workers = [subprocess.Popen([sys.executable, "-c", script, str(git_repo), str(n)],
                                stderr=subprocess.PIPE, text=True) for n in range(20)]
    results = [(w.wait(timeout=120), w.stderr.read()) for w in workers]
    assert [code for code, _ in results] == [0] * 20, [err for code, err in results if code]
    service = DecisionService(git_repo)
    assert len(service.search()) == 40 and len(service.journal.list_all()) == 40
    assert service.validate().is_valid
