"""H15: a settled merge fork stops being reported (relink joins it; `repair --acknowledge` settles one that needed no repair)."""
from decigraph import review
from decigraph.cli import main
from test_repair import merged_after_accept_vs_reject, verify_codes, codes, GRAPH, commit


def test_acknowledge_settles_a_fork_whose_file_already_matches(git_repo, monkeypatch, capsys):
    merged_after_accept_vs_reject(git_repo, "reject")            # the newest event's file was kept: nothing to repair
    monkeypatch.chdir(git_repo)
    assert verify_codes(git_repo) == [("chain_forked", "info")]
    assert main(["repair"]) == 0 and "nothing to repair" in capsys.readouterr().out.lower()
    assert verify_codes(git_repo) == [("chain_forked", "info")]  # still reported without --acknowledge
    # accept-vs-reject disagree on the outcome, so settling it needs a person the policy lets approve (Asha is one)
    assert main(["repair", "--acknowledge", "--dry-run"]) == 0
    assert "relink" in capsys.readouterr().out.lower() and verify_codes(git_repo) == [("chain_forked", "info")]
    assert main(["repair", "--acknowledge"]) == 0
    assert verify_codes(git_repo) == []
    commit(git_repo, "settle")
    report = review.review(git_repo, "main", "HEAD")
    assert codes(report, *GRAPH) == [] and not report.failed("tamper")
    assert main(["repair", "--acknowledge"]) == 0 and "nothing to repair" in capsys.readouterr().out.lower()


def test_acknowledge_is_not_a_way_to_bless_a_hand_edit(git_repo, monkeypatch, capsys):
    pg = merged_after_accept_vs_reject(git_repo, "reject")
    path = git_repo / ".decisions" / "decisions" / f"{pg.id}.md"
    path.write_text(path.read_text(encoding="utf-8").replace("Use PostgreSQL", "Use PostgreSQL always"), encoding="utf-8")
    monkeypatch.chdir(git_repo)
    journal = sorted(p.name for p in (git_repo / ".decisions" / "journal").iterdir())
    assert main(["repair", "--acknowledge"]) == 1
    assert sorted(p.name for p in (git_repo / ".decisions" / "journal").iterdir()) == journal
    assert ("hash_mismatch", "error") in verify_codes(git_repo)
