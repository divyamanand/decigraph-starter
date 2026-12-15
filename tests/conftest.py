from datetime import datetime, timezone
import pytest
from decigraph.schema import Decision, DecisionStatus, Scope

def decision(title="Decision", *, status=DecisionStatus.PROPOSED, components=None, paths=None):
    kwargs = {"title": title, "summary": f"Summary for {title}"}
    if status in (DecisionStatus.ACCEPTED, DecisionStatus.REJECTED):
        kwargs.update(decided_by="developer", decided_at=datetime.now(timezone.utc), status=status)
    else:
        kwargs["status"] = status
    kwargs["scope"] = Scope(components=components or [], paths=paths or [])
    return Decision(**kwargs)

@pytest.fixture
def make_decision():
    return decision


# --- Decision Service fixtures -------------------------------------------------
from datetime import timedelta
from itertools import count
from pathlib import Path


def repo_snapshot(root) -> dict[str, bytes]:
    """Every file under .decisions (except the generated index), for before/after comparisons."""
    base = Path(root) / ".decisions"
    return {
        p.relative_to(base).as_posix(): p.read_bytes()
        for p in sorted(base.rglob("*"))
        if p.is_file() and p.relative_to(base).as_posix() not in ("graph/index/graph.json", ".lock")
    }


@pytest.fixture
def human():
    from decigraph.service import Actor
    return Actor.human("divyam")


@pytest.fixture
def agent():
    from decigraph.service import Actor
    return Actor.agent("claude-code")


@pytest.fixture
def service(tmp_path):
    """A service whose clock ticks one second per call, so ordering is deterministic."""
    from decigraph.service import DecisionService
    ticks = count()
    start = datetime(2026, 11, 18, 10, 0, tzinfo=timezone.utc)
    return DecisionService(tmp_path, clock=lambda: start + timedelta(seconds=next(ticks)))


# --- Git-backed fixtures ---------------------------------------------------------
import subprocess
import os
import shutil
import shlex
import sys


def merge_driver_command(executable=None):
    """Git runs custom merge drivers through its POSIX shell, including Git for Windows."""
    python = (executable or sys.executable).replace("\\", "/")
    return f"{shlex.quote(python)} -m decigraph merge-driver %O %A %B %P"


def git(root, *args, author=None):
    """Run git in a test repository; ``author`` is (name, email) for a commit by someone else."""
    env = None
    if author:
        import os
        env = {**os.environ, "GIT_AUTHOR_NAME": author[0], "GIT_AUTHOR_EMAIL": author[1],
               "GIT_COMMITTER_NAME": author[0], "GIT_COMMITTER_EMAIL": author[1]}
    done = subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True, env=env, timeout=120)
    return done.stdout


@pytest.fixture
def git_repo(tmp_path, monkeypatch):
    """An empty Git repository owned by Asha, with no agent or identity overrides in the environment."""
    for name in ("DECIGRAPH_ACTOR", "DECIGRAPH_ACTOR_NAME", "DECIGRAPH_AGENT", "DECIGRAPH_ROOT",
                 "CLAUDE_PROJECT_DIR", "CLAUDECODE", "CURSOR_AGENT", "GITHUB_STEP_SUMMARY",
                 "CI", "GITHUB_ACTIONS", "GITLAB_CI", "BUILDKITE", "CIRCLECI", "JENKINS_URL", "TF_BUILD"):
        monkeypatch.delenv(name, raising=False)
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "config", "user.email", "asha@example.com")
    git(tmp_path, "config", "user.name", "Asha Rao")
    git(tmp_path, "config", "commit.gpgsign", "false")
    return tmp_path


@pytest.fixture(autouse=True)
def _isolated_parse_cache(tmp_path_factory, monkeypatch):
    """Keep the parse cache out of the user home and out of other tests."""
    from decigraph import index_cache
    monkeypatch.setenv("DECIGRAPH_CACHE_DIR", str(tmp_path_factory.mktemp("parse-cache")))
    index_cache.reset()
    yield
    index_cache.reset()


def git_bash():
    if os.name == "nt":
        # Avoid WSL bash when testing a Windows-native Git repository.
        git_exec = subprocess.check_output(["git", "--exec-path"], text=True).strip()
        candidate = Path(git_exec).parents[2] / "bin" / "bash.exe"
        if candidate.is_file():
            return str(candidate)
    return "bash"


def pytest_addoption(parser):
    parser.addoption("--ci-shard", default=None, help="Run one deterministic 1-based INDEX/TOTAL shard")


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config, items):
    shard = config.getoption("--ci-shard")
    if shard is None:
        return
    try:
        index, total = map(int, shard.split("/"))
        if not 1 <= index <= total:
            raise ValueError
    except ValueError:
        raise pytest.UsageError("--ci-shard must be INDEX/TOTAL with 1 <= INDEX <= TOTAL") from None
    selected = items[index - 1::total]
    deselected = [item for offset, item in enumerate(items) if offset % total != index - 1]
    config.hook.pytest_deselected(items=deselected)
    items[:] = selected


def gpg_path(path):
    """MSYS GnuPG needs /c/... paths, not native Windows drive-letter paths."""
    if os.name == "nt":
        executable = shutil.which("gpg")
        if executable:
            cygpath = Path(executable).with_name("cygpath.exe")
            if cygpath.is_file():
                return subprocess.check_output([str(cygpath), "-u", str(path)], text=True, timeout=30).strip()
    return path.as_posix()


def git_bash_path(path):
    if os.name == "nt":
        bash = Path(git_bash())
        cygpath = bash.parent.parent / "usr" / "bin" / "cygpath.exe"
        if cygpath.is_file():
            return subprocess.check_output([str(cygpath), "-u", str(path)], text=True, timeout=30).strip()
    return path.as_posix()
