import subprocess
import sys
import textwrap

import pytest
from decigraph import DecisionService
from decigraph.identity import current_actor, detect_agent
from decigraph.service import IdentityError, RepositoryBusy
from decigraph.service.lock import ActionLock
from conftest import git


def test_second_process_waits_then_reports_busy(tmp_path):
    base = tmp_path / ".decisions"
    base.mkdir()
    holder = subprocess.Popen(
        [sys.executable, "-c", textwrap.dedent("""
            import sys, time
            from decigraph.service.lock import ActionLock
            with ActionLock(sys.argv[1]):
                print("held", flush=True)
                time.sleep(30)
        """), str(base)], stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == "held"
        with pytest.raises(RepositoryBusy, match="repository_busy"):
            with ActionLock(base, timeout=0.3):
                pass
    finally:
        holder.kill(); holder.wait()
    lock = ActionLock(base, timeout=1)
    with lock:                                 # released when the holder died
        with lock:                             # re-entrant in one thread
            pass
        with pytest.raises(RepositoryBusy):    # a second instance is a second writer
            with ActionLock(base, timeout=0.1):
                pass


def test_parallel_processes_all_succeed(git_repo):
    DecisionService(git_repo)
    script = textwrap.dedent("""
        import sys
        from decigraph import Decision, DecisionService
        from decigraph.service import Actor
        DecisionService(sys.argv[1]).propose(Decision(title="Decision " + sys.argv[2], summary="S"),
                                             actor=Actor.human("p" + sys.argv[2]))
    """)
    workers = [subprocess.Popen([sys.executable, "-c", script, str(git_repo), str(n)]) for n in range(6)]
    assert [worker.wait(timeout=60) for worker in workers] == [0] * 6
    service = DecisionService(git_repo)
    assert len(service.search()) == 6 and len(service.journal.list_all()) == 6
    assert service.validate().is_valid


def test_person_is_identified_from_git(git_repo):
    actor = current_actor(git_repo, env={})
    assert (actor.label(), actor.name, actor.on_behalf_of) == ("human:asha@example.com", "Asha Rao", None)


def test_agent_shell_is_an_agent_acting_for_the_git_user(git_repo):
    actor = current_actor(git_repo, env={"CLAUDECODE": "1"})
    assert (actor.label(), actor.on_behalf_of) == ("agent:claude-code", "asha@example.com")
    assert current_actor(git_repo, env={"DECIGRAPH_AGENT": "my-bot"}).label() == "agent:my-bot"
    assert current_actor(git_repo, env={}, agent_id="cursor").label() == "agent:cursor"
    assert detect_agent({}) is None and detect_agent({"CURSOR_AGENT": "1"}) == "cursor"


def test_explicit_actor_override_and_its_errors(git_repo):
    actor = current_actor(git_repo, env={"DECIGRAPH_ACTOR": "human:ci-bot", "DECIGRAPH_ACTOR_NAME": "CI"})
    assert (actor.label(), actor.name) == ("human:ci-bot", "CI")
    assert current_actor(git_repo, env={"DECIGRAPH_ACTOR": "agent:reviewer"}).on_behalf_of == "asha@example.com"
    with pytest.raises(IdentityError, match="must look like"):
        current_actor(git_repo, env={"DECIGRAPH_ACTOR": "robot"})


def test_missing_git_identity_is_explained(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "none"))
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", str(tmp_path / "none"))
    git(tmp_path, "init", "-q")
    with pytest.raises(IdentityError, match="git config user.email"):
        current_actor(tmp_path, env={})
