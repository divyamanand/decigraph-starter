"""Z9 (H37): message and documentation gaps."""
import subprocess

from decigraph import Decision, DecisionService, Scope, review
from decigraph.cli import main
from decigraph.service import Actor
from conftest import git
from test_repair import commit, verify_codes, merged_after_accept_vs_reject

ASHA = Actor.human("asha@example.com", name="Asha Rao")
BEN = Actor.human("ben@example.com", name="Ben Okoro")


def forked_by_two_comments(repo):
    (repo / ".decisions").mkdir(exist_ok=True)
    (repo / ".decisions" / ".gitignore").write_text("graph/index/\n.lock\n", encoding="utf-8")
    pg = DecisionService(repo).propose(Decision(title="Use PostgreSQL", summary="S", scope=Scope(paths=["src/db"])),
                                       actor=ASHA).decisions[0]
    commit(repo, "base")
    git(repo, "checkout", "-q", "-b", "side")
    DecisionService(repo).comment(pg.id, actor=ASHA, text="one")
    commit(repo, "c1")
    git(repo, "checkout", "-q", "main")
    git(repo, "checkout", "-q", "-b", "pr")
    DecisionService(repo).comment(pg.id, actor=ASHA, text="two")
    commit(repo, "c2")
    subprocess.run(["git", "-C", str(repo), "merge", "side", "-m", "merge"], capture_output=True, text=True)
    return pg


def test_repair_acknowledge_says_what_happens_to_chain_forked(git_repo, monkeypatch, capsys):
    forked_by_two_comments(git_repo)
    monkeypatch.chdir(git_repo)
    assert [c for c in verify_codes(git_repo) if c[0] == "chain_forked"] == [("chain_forked", "info")]
    assert main(["repair", "--acknowledge"]) == 0
    out = capsys.readouterr().out
    assert [c for c in verify_codes(git_repo) if c[0] == "chain_forked"] == []
    assert "chain_forked" in out and "settle" in out and "same file" in out
    from decigraph.integrity import file_hash
    svc = DecisionService(git_repo)
    joins = [event for event in svc.journal.list_all() if event.action == "relink"]
    assert len(joins) == 1 and len(joins[0].join_parents) == 2
    assert svc.journal.previous_hash(joins[0].decision_ids[0]) == file_hash(svc.journal.path_for(joins[0]))


def test_repair_without_acknowledge_points_at_the_open_fork(git_repo, monkeypatch, capsys):
    forked_by_two_comments(git_repo)
    monkeypatch.chdir(git_repo)
    assert main(["repair"]) == 0
    assert "--acknowledge" in capsys.readouterr().out


def test_repair_acknowledge_after_settling_says_settled(git_repo, monkeypatch, capsys):
    merged_after_accept_vs_reject(git_repo, "reject")
    monkeypatch.chdir(git_repo)
    assert main(["repair", "--acknowledge"]) == 0
    capsys.readouterr()
    assert main(["repair", "--acknowledge"]) == 0
    out = capsys.readouterr().out
    assert "No chain_forked note is open" in out
