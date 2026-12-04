"""H16: integrity findings come from file bytes, never from the parse cache; local reads warn on tampered text."""
import json

import pytest
from decigraph import Decision, DecisionService, Scope, index_cache, review
from decigraph.cli import main
from decigraph.service import Actor
from conftest import git
from forge import hash_of, write_event

ASHA = Actor.human("asha@example.com", name="Asha Rao")


def commit(repo, message="change"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message)


@pytest.fixture
def project(git_repo):
    service = DecisionService(git_repo)
    (git_repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    pg = service.propose(Decision(title="Use PostgreSQL", summary="S", rationale="Mature",
                                  scope=Scope(paths=["src/db"])), actor=ASHA).decisions[0]
    service.accept(pg.id, actor=ASHA)
    commit(git_repo, "Start")
    git(git_repo, "checkout", "-q", "-b", "feature")
    return git_repo, service, pg


def poison(root, new_text: str, old_decision: Decision) -> None:
    """Make the parse cache answer 'old_decision' for the edited text."""
    index_cache.reset()
    cache = index_cache.open_cache(root, "decision")
    key = index_cache.text_key(new_text)
    cache.entries[key] = old_decision.model_dump(mode="json")
    cache.fresh.append(key)
    cache.dirty = True
    cache.flush()
    index_cache.reset()


def codes(report):
    return sorted((f.code, f.level) for f in report.findings if f.level != "info")


def tamper(service, pg):
    path = service.decisions.path_for(pg.id)
    path.write_text(path.read_text(encoding="utf-8").replace("rationale: Mature", "rationale: Cheap", 1), encoding="utf-8")
    return path


def test_poisoned_cache_cannot_hide_a_hand_edited_accepted_decision(project, monkeypatch):
    repo, service, pg = project
    old = service.get(pg.id)
    path = tamper(service, pg)
    poison(repo, path.read_text(encoding="utf-8"), old)
    # a journal event that is chained and hash-correct but self-attributed: only the CONTENT comparison catches it
    write_event(repo, pg.id, after_hash=hash_of(path), action="amend")
    commit(repo)
    poisoned = review.review(repo, "main", "HEAD")
    assert any(f.code == "accepted_content_changed" for f in poisoned.findings), codes(poisoned)
    monkeypatch.setenv("DECIGRAPH_NO_CACHE", "1")
    index_cache.reset()
    plain = review.review(repo, "main", "HEAD")
    assert codes(poisoned) == codes(plain)


def test_poisoned_cache_cannot_hide_an_unjournaled_change(project):
    repo, service, pg = project
    old = service.get(pg.id)
    path = tamper(service, pg)
    poison(repo, path.read_text(encoding="utf-8"), old)
    commit(repo)
    report = review.review(repo, "main", "HEAD")
    assert {"unjournaled_change", "accepted_content_changed"} & {f.code for f in report.findings}, codes(report)
    assert report.failed("tamper")


def test_verify_uses_file_bytes_with_a_poisoned_cache(project, capsys):
    repo, service, pg = project
    old = service.get(pg.id)
    path = tamper(service, pg)
    poison(repo, path.read_text(encoding="utf-8"), old)
    assert main(["verify", "--json", "--root", str(repo)]) == 1
    assert "hash_mismatch" in capsys.readouterr().out


# ------------------------------------------------------------- local reads warn on a tampered file

@pytest.mark.parametrize("command", [["show", "{id}"], ["why", "src/db/x.py"], ["status"], ["list"], ["search", "PostgreSQL"]])
def test_local_reads_warn_when_a_decision_file_no_longer_matches_the_journal(project, capsys, command):
    repo, service, pg = project
    args = [part.format(id=pg.id) for part in command]
    assert main([*args, "--root", str(repo)]) == 0
    assert "does not match its journal" not in capsys.readouterr().err        # clean repository: silent
    tamper(service, pg)
    main([*args, "--root", str(repo)])
    err = capsys.readouterr().err
    assert pg.id[:12] in err and "does not match its journal" in err and len(err.strip().splitlines()) == 1


def test_json_output_carries_the_warning_too(project, capsys):
    repo, service, pg = project
    tamper(service, pg)
    main(["show", pg.id, "--json", "--root", str(repo)])
    out = capsys.readouterr()
    assert any(pg.id[:12] in item for item in json.loads(out.out)["warnings"])


def test_pre_edit_hook_notes_a_tampered_decision(project):
    from decigraph import agent_hooks
    repo, service, pg = project
    counter = iter(range(100))
    payload = lambda: {"tool_input": {"file_path": str(repo / "src" / "db" / "x.py")},
                       "session_id": f"s-{next(counter)}", "cwd": str(repo)}
    clean = agent_hooks.pre_edit(payload())
    assert clean and "does not match its journal" not in clean
    tamper(service, pg)
    assert "does not match its journal" in agent_hooks.pre_edit(payload())


def test_mcp_read_tools_carry_a_warnings_field(project, monkeypatch):
    import asyncio
    from fastmcp import Client
    from decigraph.mcp_server import mcp
    repo, service, pg = project
    monkeypatch.setenv("DECIGRAPH_ROOT", str(repo))

    def call(name, **arguments):
        async def go():
            async with Client(mcp) as client:
                return (await client.call_tool(name, arguments)).data
        return asyncio.run(go())

    calls = (("get_decision", {"id": pg.id}), ("search_decisions", {"query": "PostgreSQL"}),
             ("decisions_for_path", {"path": "src/db/x.py"}), ("decision_overview", {}))
    for name, arguments in calls:
        assert not call(name, **arguments).get("warnings"), name
    tamper(service, pg)
    for name, arguments in calls:
        warnings = call(name, **arguments).get("warnings")
        assert warnings and pg.id[:12] in warnings[0], name


def test_the_warning_works_with_every_cache_off(project, monkeypatch, capsys):
    repo, service, pg = project
    tamper(service, pg)
    monkeypatch.setenv("DECIGRAPH_NO_CACHE", "1")
    index_cache.reset()
    main(["list", "--root", str(repo)])
    assert "does not match its journal" in capsys.readouterr().err
