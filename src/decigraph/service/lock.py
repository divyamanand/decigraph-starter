"""One writer at a time, first come first served: a ticket queue plus a lock file shared between processes.

Fairness. Every writer (thread or process) first takes a ticket, a small file in ``graph/index/queue/`` named by
arrival time, and only the writer holding the oldest live ticket tries for the lock file (``flock``). So writers are
served in arrival order and nobody starves behind a stream of newer arrivals, however loaded the machine is.
The lock file remains the one real mutual exclusion; tickets only decide whose turn it is. A ticket whose owner is
gone (process dead, or not refreshed for ``STALE_TICKET`` seconds) is ignored, so a crashed writer never blocks the
queue, and a wrongly dropped ticket costs only order, never safety.

Retry contract. A writer waits at most the timeout (``DECIGRAPH_LOCK_TIMEOUT``, then ``lock_timeout_seconds`` in
config.yaml, else 60s). If its turn does not come, nothing was written and ``RepositoryBusy`` is raised with the
message prefix ``repository_busy:``; the identical command is safe to retry (CLI exit code 75).
"""
from __future__ import annotations

import os
import random
import socket
import threading
import time
from pathlib import Path
from typing import Mapping

from decigraph.service.errors import RepositoryBusy

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
    import msvcrt

if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    _kernel32.WaitForSingleObject.restype = wintypes.DWORD
    _kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    _kernel32.CloseHandle.restype = wintypes.BOOL

LOCK_FILENAME = ".lock"
QUEUE_DIRNAME = "graph/index/queue"      # inside .decisions/; graph/index/ is already git-ignored
DEFAULT_TIMEOUT = 60.0
MIN_BACKOFF = 0.01
MAX_BACKOFF = 0.25
HEAD_POLL = 0.01                         # the writer whose turn it is polls fast
QUEUE_POLL = 0.03                        # the others poll often too, so the next turn starts with little idle time
STALE_TICKET = 30.0                      # seconds without a refresh before a ticket is ignored
TIMEOUT_ENV = "DECIGRAPH_LOCK_TIMEOUT"
_HOST = socket.gethostname().replace("-", "_").replace(".", "_")


def backoff_delay(attempt: int, rand=random.random) -> float:
    """Exponential delay with jitter (x0.5 to x1.5), capped, so waiting writers do not retry in lockstep."""
    base = min(MAX_BACKOFF, MIN_BACKOFF * (2 ** min(attempt, 10)))
    return base * (0.5 + rand())


def _positive(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def resolve_timeout(base_dir: str | Path, env: Mapping[str, str] | None = None) -> float:
    """Seconds to wait for the write lock: DECIGRAPH_LOCK_TIMEOUT, else lock_timeout_seconds in config.yaml, else 60."""
    env = os.environ if env is None else env
    from_env = _positive(env.get(TIMEOUT_ENV))
    if from_env is not None:
        return from_env
    try:
        import yaml
        payload = yaml.safe_load((Path(base_dir) / "config.yaml").read_text(encoding="utf-8"))
        configured = _positive(payload.get("lock_timeout_seconds")) if isinstance(payload, dict) else None
    except Exception:
        configured = None
    return configured if configured is not None else DEFAULT_TIMEOUT


def _alive(pid: int) -> bool:
    if pid <= 0 or pid > (0xFFFFFFFF if os.name == "nt" else 0x7FFFFFFF):
        return False
    if os.name == "nt":
        # os.kill(pid, 0) sends CTRL_C_EVENT on Windows; it is NOT a liveness probe.
        # A process handle is signalled on termination. Access-denied and other
        # uncertain results keep the ticket until the normal stale-ticket limit.
        handle = _kernel32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            return ctypes.get_last_error() != 87  # ERROR_INVALID_PARAMETER: nonexistent PID
        try:
            return _kernel32.WaitForSingleObject(handle, 0) != 0  # WAIT_OBJECT_0: exited
        finally:
            _kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


class ActionLock:
    """Re-entrant in one thread; other threads and processes queue up behind it in arrival order."""

    def __init__(self, base_dir: str | Path, timeout: float | None = None) -> None:
        self._path = Path(base_dir) / LOCK_FILENAME
        self._queue = Path(base_dir) / QUEUE_DIRNAME
        self._timeout = timeout
        self._base = Path(base_dir)
        self._guard = threading.Lock()       # protects _owner/_depth/_handle bookkeeping only
        self._owner: int | None = None
        self._depth = 0
        self._handle = None

    def __enter__(self) -> "ActionLock":
        me = threading.get_ident()
        with self._guard:
            if self._owner == me:
                self._depth += 1
                return self
        handle = self._acquire_file()
        with self._guard:
            self._owner, self._depth, self._handle = me, 1, handle
        return self

    def __exit__(self, *exc_info) -> None:
        with self._guard:
            self._depth -= 1
            if self._depth > 0:
                return
            handle, self._handle, self._owner = self._handle, None, None
        self._release_file(handle)

    # ------------------------------------------------------------------ tickets

    def _ticket_name(self) -> str:
        return f"{time.time_ns():020d}-{_HOST}-{os.getpid()}-{threading.get_ident()}-{random.getrandbits(24):06x}"

    def _take_ticket(self) -> Path | None:
        try:
            self._queue.mkdir(parents=True, exist_ok=True)
            ticket = self._queue / self._ticket_name()
            ticket.touch(exist_ok=False)
            return ticket
        except OSError:
            return None                      # cannot queue (read-only folder?): fall back to plain locking

    def _my_turn(self, ticket: Path | None) -> bool:
        """True when ``ticket`` is the oldest live ticket. Dead and stale tickets are dropped on the way."""
        if ticket is None:
            return True
        try:
            names = sorted(os.listdir(self._queue))
        except OSError:
            return True
        now = time.time()
        for name in names:
            if name == ticket.name:
                return True
            other = self._queue / name
            parts = name.split("-")
            try:
                same_host = parts[1] == _HOST
                pid = int(parts[2])
                dead = same_host and not _alive(pid)
                stale = now - other.stat().st_mtime > STALE_TICKET
            except (IndexError, ValueError):
                dead, stale = False, True    # not one of ours
            except OSError:
                continue                     # gone already
            if dead or stale:
                try:
                    other.unlink()
                except OSError:
                    pass
                continue
            return False                     # a live, older ticket: not our turn
        try:
            ticket.touch()                   # our ticket was removed (cache cleared?): queue up again at the back
        except OSError:
            pass
        return True

    def _acquire_file(self):
        self._path.parent.mkdir(parents=True, exist_ok=True)
        timeout = self._timeout if self._timeout is not None else resolve_timeout(self._base)
        started = time.monotonic()
        deadline = started + timeout
        ticket = self._take_ticket()
        handle = None
        try:
            handle = open(self._path, "a+")
            while True:
                turn = self._my_turn(ticket)
                if turn:
                    try:
                        if fcntl is not None:
                            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                        else:
                            handle.seek(0)
                            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                        self._drop(ticket)
                        return handle
                    except OSError:
                        pass
                if time.monotonic() >= deadline:
                    raise RepositoryBusy(
                        f"repository_busy: another writer is using {self._path.parent}; nothing was written, so "
                        f"retry the same command in a few seconds (it is safe to repeat). Waited {time.monotonic() - started:.0f}s "
                        f"in the write queue; raise the wait with {TIMEOUT_ENV} or lock_timeout_seconds in config.yaml") from None
                if ticket is not None:
                    try:
                        os.utime(ticket)     # still waiting: keep the ticket alive
                    except OSError:
                        pass
                delay = (HEAD_POLL if turn else QUEUE_POLL) * (0.5 + random.random())
                time.sleep(min(delay, max(0.0, deadline - time.monotonic())))
        except BaseException:
            try:
                if handle is not None:
                    handle.close()
            finally:
                self._drop(ticket)
            raise

    @staticmethod
    def _drop(ticket: Path | None) -> None:
        if ticket is not None:
            try:
                ticket.unlink()
            except OSError:
                pass

    def _release_file(self, handle) -> None:
        if handle is None:
            return
        try:
            if fcntl is not None:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            else:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        finally:
            handle.close()
