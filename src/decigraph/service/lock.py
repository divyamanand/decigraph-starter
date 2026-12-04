"""One writer at a time: a thread lock plus a lock file shared between processes."""
from __future__ import annotations

import os
import random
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

LOCK_FILENAME = ".lock"
DEFAULT_TIMEOUT = 60.0
MIN_BACKOFF = 0.01
MAX_BACKOFF = 0.25
TIMEOUT_ENV = "DECIGRAPH_LOCK_TIMEOUT"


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


class ActionLock:
    """Re-entrant in one thread; blocks other threads and other processes."""

    def __init__(self, base_dir: str | Path, timeout: float | None = None) -> None:
        self._path = Path(base_dir) / LOCK_FILENAME
        self._timeout = timeout
        self._base = Path(base_dir)
        self._thread_lock = threading.RLock()
        self._depth = 0
        self._handle = None

    def __enter__(self) -> "ActionLock":
        self._thread_lock.acquire()
        try:
            if self._depth == 0:
                self._acquire_file()
            self._depth += 1
        except BaseException:
            self._thread_lock.release()
            raise
        return self

    def __exit__(self, *exc_info) -> None:
        self._depth -= 1
        if self._depth == 0:
            self._release_file()
        self._thread_lock.release()

    def _acquire_file(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(self._path, "a+")
        timeout = self._timeout if self._timeout is not None else resolve_timeout(self._base)
        deadline = time.monotonic() + timeout
        attempt = 0
        while True:
            try:
                if fcntl is not None:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                else:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    handle.close()
                    raise RepositoryBusy(
                        f"Another process is writing to {self._path.parent}; try again in a moment "
                        f"(waited {timeout:g}s; raise it with {TIMEOUT_ENV} or lock_timeout_seconds in config.yaml)"
                    ) from None
                time.sleep(min(backoff_delay(attempt), max(0.0, deadline - time.monotonic())))
                attempt += 1
        self._handle = handle

    def _release_file(self) -> None:
        handle, self._handle = self._handle, None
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
