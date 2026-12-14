"""Z8 (H34, H35): the write lock is a fair queue with a documented retry contract; concurrent writers lose nothing."""
import json
import os
import signal
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

import pytest

from decigraph import DecisionService
from decigraph.cli import main
from decigraph.service import RepositoryBusy
from decigraph.service import lock as lock_module
from decigraph.service.lock import ActionLock

SRC = str(Path(__file__).resolve().parents[1] / "src")


def test_waiters_are_served_in_arrival_order(tmp_path):
    base = tmp_path / ".decisions"
    base.mkdir()
    order, ready = [], []
    holder = ActionLock(base)
    holder.__enter__()

    def waiter(number):
        ready.append(number)
        with ActionLock(base, timeout=30):               # one lock object each, like separate processes
            order.append(number)
            time.sleep(0.01)

    threads = []
    for number in range(8):
        thread = threading.Thread(target=waiter, args=(number,))
        thread.start()
        threads.append(thread)
        while len(ready) <= number:
            time.sleep(0.001)
        time.sleep(0.05)                                 # make sure its ticket exists before the next arrives
    holder.__exit__(None, None, None)
    for thread in threads:
        thread.join(timeout=60)
    assert order == list(range(8))


def test_a_dead_writers_ticket_does_not_block_the_queue(tmp_path):
    base = tmp_path / ".decisions"
    queue = base / lock_module.QUEUE_DIRNAME
    queue.mkdir(parents=True)
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    (queue / f"{1:020d}-{lock_module._HOST}-{dead.pid}-1-000000").touch()     # oldest ticket, owner gone
    start = time.monotonic()
    with ActionLock(base, timeout=10):
        pass
    assert time.monotonic() - start < 3
    assert os.listdir(queue) == []


def test_a_stale_ticket_of_a_live_process_is_dropped_after_the_stale_period(tmp_path, monkeypatch):
    base = tmp_path / ".decisions"
    queue = base / lock_module.QUEUE_DIRNAME
    queue.mkdir(parents=True)
    stuck = queue / f"{1:020d}-{lock_module._HOST}-{os.getpid()}-1-000000"
    stuck.touch()
    os.utime(stuck, (time.time() - 3600, time.time() - 3600))
    with ActionLock(base, timeout=10):
        pass
    assert not stuck.exists()


def test_tickets_are_cleaned_up_after_success_and_after_timeout(tmp_path):
    base = tmp_path / ".decisions"
    base.mkdir()
    holder = ActionLock(base)
    holder.__enter__()
    with pytest.raises(RepositoryBusy):
        with ActionLock(base, timeout=0.2):
            pass
    holder.__exit__(None, None, None)
    assert os.listdir(base / lock_module.QUEUE_DIRNAME) == []


def test_reentrant_in_one_thread_and_exclusive_between_threads(tmp_path):
    base = tmp_path / ".decisions"
    base.mkdir()
    lock = ActionLock(base)
    inside, overlap = [], []

    def worker():
        for _ in range(20):
            with lock:
                with lock:                                # re-entrant
                    inside.append(1)
                    if len(inside) > 1:
                        overlap.append(1)
                    time.sleep(0.0005)
                    inside.pop()
    threads = [threading.Thread(target=worker) for _ in range(5)]
    [t.start() for t in threads]
    [t.join(timeout=60) for t in threads]
    assert overlap == []


# ------------------------------------------------------------------ the retry contract

def test_busy_error_carries_a_stable_code_and_the_cli_exits_75(tmp_path, monkeypatch, capsys):
    base = tmp_path / ".decisions"
    base.mkdir()
    holder = ActionLock(base)
    holder.__enter__()
    try:
        with pytest.raises(RepositoryBusy) as raised:
            with ActionLock(base, timeout=0.2):
                pass
        assert str(raised.value).startswith("repository_busy:") and "safe to repeat" in str(raised.value)
        assert RepositoryBusy.code == "repository_busy" and RepositoryBusy.retryable is True
    finally:
        holder.__exit__(None, None, None)


def test_cli_reports_busy_as_retryable_exit_75(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    assert main(["init"]) == 0
    capsys.readouterr()
    monkeypatch.setenv("DECIGRAPH_LOCK_TIMEOUT", "0.3")
    holder = ActionLock(git_repo / ".decisions")
    holder.__enter__()
    try:
        other = {}

        def attempt():
            other["code"] = main(["propose", "--title", "Blocked write", "--summary", "s", "--json"])
        thread = threading.Thread(target=attempt)
        thread.start()
        thread.join(timeout=30)
    finally:
        holder.__exit__(None, None, None)
    payload = json.loads(capsys.readouterr().out)
    assert other["code"] == 75
    assert payload["code"] == "repository_busy" and payload["retryable"] is True
    assert DecisionService(git_repo).search() == []        # nothing written: the retry is safe
    assert main(["propose", "--title", "Blocked write", "--summary", "s"]) == 0


# ------------------------------------------------------------------ concurrent writers lose nothing (H35)

WRITER = textwrap.dedent("""
    import sys
    from decigraph import Decision, DecisionService
    from decigraph.service import Actor
    root, n, rounds = sys.argv[1], sys.argv[2], int(sys.argv[3])
    service = DecisionService(root)
    actor = Actor.human(f"writer{n}@example.com")
    for k in range(rounds):
        saved = service.propose(Decision(title=f"Writer {n} decision {k}", summary="S"), actor=actor).decisions[0]
        service.comment(saved.id, actor=actor, text=f"note {k}")
        print(saved.id, flush=True)               # acknowledged: this proposal and its comment are committed
""")


def spawn(root, n, rounds):
    env = {**os.environ, "PYTHONPATH": SRC, "DECIGRAPH_LOCK_TIMEOUT": "120"}
    return subprocess.Popen([sys.executable, "-c", WRITER, str(root), str(n), str(rounds)], env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def test_concurrent_writers_lose_no_file_and_no_event(git_repo):
    DecisionService(git_repo)
    workers, rounds = 10, 6
    processes = [spawn(git_repo, n, rounds) for n in range(workers)]
    acknowledged = []
    for process in processes:
        out, err = process.communicate(timeout=240)
        assert process.returncode == 0, err
        acknowledged += out.split()
    service = DecisionService(git_repo)
    files = sorted(path.stem for path in (git_repo / ".decisions" / "decisions").glob("dec_*.md"))
    events = service.journal.list_all()
    assert len(acknowledged) == workers * rounds == len(set(acknowledged))
    assert files == sorted(acknowledged)                                     # no proposal lost, no stray file
    assert len(events) == 2 * workers * rounds                               # one propose + one comment each
    assert sum(1 for event in events if event.action == "propose") == workers * rounds
    assert {event.decision_ids[0] for event in events} == set(acknowledged)
    assert service.validate().is_valid and not list((git_repo / ".decisions" / "graph" / "index" / "queue").iterdir())


@pytest.mark.skipif(not hasattr(signal, "SIGKILL"), reason="needs SIGKILL")
def test_killing_one_writer_loses_no_acknowledged_write_and_never_wedges_the_lock(git_repo):
    DecisionService(git_repo)
    processes = [spawn(git_repo, n, 8) for n in range(6)]
    time.sleep(1.0)
    processes[2].send_signal(signal.SIGKILL)               # a reviewer's pkill in the middle of the run
    processes[2].wait()
    acknowledged = []
    for number, process in enumerate(processes):
        out, err = process.communicate(timeout=240)
        if number != 2:
            assert process.returncode == 0, err
        acknowledged += out.split()
    files = {path.stem for path in (git_repo / ".decisions" / "decisions").glob("dec_*.md")}
    assert set(acknowledged) <= files                       # every write a process reported is on disk
    events = DecisionService(git_repo).journal.list_all()
    proposed = {event.decision_ids[0] for event in events if event.action == "propose"}
    assert set(acknowledged) <= proposed
    assert files - proposed <= set()                         # a file never exists without its propose event
    started = time.monotonic()
    with ActionLock(git_repo / ".decisions", timeout=20):    # the killed writer did not leave the lock held
        pass
    assert time.monotonic() - started < 5


def test_liveness_probe_does_not_signal_a_live_process():
    worker = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        assert lock_module._alive(worker.pid)
        assert worker.poll() is None
        assert not lock_module._alive(0)
        assert not lock_module._alive(-1)
    finally:
        worker.terminate()
        worker.wait(timeout=10)
    assert not lock_module._alive(worker.pid)


def test_failed_lock_open_drops_ticket(tmp_path):
    from decigraph.service.lock import ActionLock, QUEUE_DIRNAME, LOCK_FILENAME
    import pytest
    bad = tmp_path / LOCK_FILENAME
    bad.mkdir()
    with pytest.raises(OSError):
        with ActionLock(tmp_path):
            pass
    bad.rmdir()
    assert not list((tmp_path / QUEUE_DIRNAME).iterdir())
    with ActionLock(tmp_path, timeout=.05):
        pass
