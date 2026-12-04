"""A11: optimistic-concurrency guard on amend and the single-decision actions."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastmcp.exceptions import ToolError

import decigraph
from decigraph import Decision, DecisionService
from decigraph.cli import main
from decigraph.service import Actor
from test_mcp_server import call, repo  # noqa: F401  (fixture reuse)


def _proposed(git_repo):
    service = DecisionService(git_repo)
    return service.propose(Decision(title="Contended", summary="s0"), actor=Actor.human("asha@example.com")).decisions[0].id


def _run(git_repo, *args):
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDECODE", "DECIGRAPH_AGENT")}
    env["PYTHONPATH"] = str(Path(decigraph.__file__).resolve().parent.parent)   # this checkout, not another install
    return subprocess.Popen([sys.executable, "-m", "decigraph", *args], cwd=git_repo, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def _finish(workers):
    return [(w.wait(timeout=120), w.stdout.read(), w.stderr.read()) for w in workers]


def test_parallel_amends_with_expected_revision_exactly_one_wins(git_repo):
    decision_id = _proposed(git_repo)
    workers = [_run(git_repo, "amend", decision_id, "--summary", f"s{n}", "--as-agent", f"h{n}",
                    "--expected-revision", "1") for n in range(4)]
    done = _finish(workers)
    assert sorted(code for code, _, _ in done) == [0, 1, 1, 1]
    for code, _, err in done:
        if code == 1:
            assert "changed since revision 1 (now 2); re-read and retry" in err
    assert DecisionService(git_repo).get(decision_id).revision == 2


def test_parallel_amends_without_flag_all_succeed_and_report_revision(git_repo):
    decision_id = _proposed(git_repo)
    workers = [_run(git_repo, "amend", decision_id, "--summary", f"s{n}", "--as-agent", f"h{n}", "--json")
               for n in range(4)]
    results = _finish(workers)
    assert [code for code, _, _ in results] == [0] * 4
    revisions = sorted(json.loads(out)["decisions"][0]["revision"] for _, out, _ in results)
    assert revisions == [2, 3, 4, 5]
    for _, out, _ in results:
        assert "overwrote" in json.loads(out)


@pytest.fixture
def cli(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)

    def run(*args, expect=0):
        code = main(list(args))
        captured = capsys.readouterr()
        assert code == expect, captured.err or captured.out
        return captured
    return run


def test_stale_and_matching_expected_revision_in_process(git_repo, cli):
    decision_id = _proposed(git_repo)
    ok = cli("amend", decision_id, "--summary", "a", "--expected-revision", "1")
    assert "revision 2" in ok.out
    stale = cli("amend", decision_id, "--summary", "b", "--expected-revision", "1", expect=1)
    assert "changed since revision 1 (now 2); re-read and retry" in stale.err
    assert DecisionService(git_repo).get(decision_id).summary == "a"
    as_json = cli("amend", decision_id, "--summary", "b", "--expected-revision", "1", "--json", expect=1)
    assert json.loads(as_json.out)["type"] == "RevisionConflict"


def test_no_flag_exit_codes_unchanged(git_repo, cli):
    decision_id = _proposed(git_repo)
    cli("amend", decision_id, "--summary", "a")
    cli("amend", decision_id, expect=1)                      # nothing to amend
    cli("amend", "dec_" + "f" * 32, "--summary", "x", expect=1)


def test_other_actions_take_the_guard(git_repo, cli):
    decision_id = _proposed(git_repo)
    cli("amend", decision_id, "--summary", "a")
    for action in ("accept", "approve"):
        err = cli(action, decision_id, "--expected-revision", "1", expect=1).err
        assert "changed since revision 1 (now 2)" in err
    err = cli("deprecate", decision_id, "-m", "why", "--expected-revision", "1", expect=1).err
    assert "changed since revision 1 (now 2)" in err
    assert DecisionService(git_repo).get(decision_id).status == "proposed"


def _race_once(monkeypatch, git_repo, decision_id):
    original = DecisionService.get
    fired = []

    def racing_get(self, reference):
        found = original(self, reference)
        if not fired:
            fired.append(1)
            DecisionService(git_repo).amend(decision_id, actor=Actor.agent("rival"), summary="rival")
        return found
    monkeypatch.setattr(DecisionService, "get", racing_get)


def test_overwrote_note_when_a_writer_got_in_between(git_repo, cli, monkeypatch):
    decision_id = _proposed(git_repo)
    _race_once(monkeypatch, git_repo, decision_id)
    done = cli("amend", decision_id, "--summary", "mine", "--as-agent", "me", "--json")
    data = json.loads(done.out)
    assert data["overwrote"] == {"revision": 2, "by": "agent:rival"}
    assert data["decisions"][0]["revision"] == 3
    assert "note: overwrote revision 2 written by agent:rival" in done.err

    quiet = cli("amend", decision_id, "--summary", "again", "--as-agent", "me", "--json")
    assert json.loads(quiet.out)["overwrote"] is None and "overwrote" not in quiet.err


def test_overwrote_note_in_text_mode(git_repo, cli, monkeypatch):
    decision_id = _proposed(git_repo)
    _race_once(monkeypatch, git_repo, decision_id)
    done = cli("amend", decision_id, "--summary", "mine", "--as-agent", "me")
    assert "revision 3" in done.out
    assert "note: overwrote revision 2 written by agent:rival" in done.err


def test_mcp_expected_revision_parity(repo):
    DecisionService(repo)
    decision_id = call("propose_decision", title="Contended", summary="s0")["decisions"][0]["id"]
    ok = call("amend_decision", id=decision_id, summary="a", expected_revision=1)
    assert ok["decisions"][0]["revision"] == 2
    with pytest.raises(ToolError, match=r"changed since revision 1 \(now 2\); re-read and retry"):
        call("amend_decision", id=decision_id, summary="b", expected_revision=1)
    assert call("amend_decision", id=decision_id, summary="c")["decisions"][0]["revision"] == 3
