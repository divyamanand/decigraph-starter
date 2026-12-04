"""X11: list/search say when they cut the results, and --all lifts the limit."""
import json

import pytest

from decigraph.cli import main


@pytest.fixture
def cli(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)

    def run(*args):
        code = main(list(args))
        captured = capsys.readouterr()
        assert code == 0, captured.err or captured.out
        return captured.out
    return run


def test_truncation_notice_and_all_flag(cli):
    cli("init")
    for i in range(7):
        cli("propose", "--title", f"Decision number {i}", "--summary", "S")
    text = cli("list", "--limit", "3")
    assert "Showing 3 of 7" in text and "--all" in text
    data = json.loads(cli("list", "--limit", "3", "--json"))
    assert len(data["decisions"]) == 3 and data["total"] == 7 and data["truncated"] is True
    everything = cli("list", "--limit", "3", "--all")
    assert "Showing" not in everything and everything.count("Decision number") == 7
    data = json.loads(cli("search", "Decision", "--all", "--json"))
    assert len(data["decisions"]) == 7 and data["truncated"] is False
    assert "Showing" not in cli("list", "--limit", "7")        # exactly the limit: nothing was cut
