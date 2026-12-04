"""H39: `status` is linear in the number of proposed decisions and lists only what you may approve."""
from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from decigraph import overlap
from decigraph.cli import main as cli_main
from decigraph.schema import Decision, Scope
from decigraph.service import Actor, DecisionService

SRC = str(Path(__file__).resolve().parents[1] / "src")
AREAS = ["billing", "auth", "search", "ingest", "ui", "infra"]


def make_repo(root: Path, count: int, *, config: str = "", proposer: str = "gen@example.com") -> DecisionService:
    root.mkdir(parents=True, exist_ok=True)
    for args in (["init", "-q"], ["config", "user.email", "me@example.com"], ["config", "user.name", "Me"]):
        subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)
    with contextlib.redirect_stdout(io.StringIO()):
        assert cli_main(["init", "--root", str(root)]) == 0
    if config:
        (root / ".decisions" / "config.yaml").write_text(config, encoding="utf-8")
    service = DecisionService(root)
    decisions = [Decision(title=f"Decision {n} about {AREAS[n % 6]} handling", summary=f"We choose approach {n}",
                          scope=Scope(components=[AREAS[n % 6]], paths=[f"src/{AREAS[n % 6]}/mod{n // 6}/"]))
                 for n in range(count)]
    service.propose_many(decisions, actor=Actor.human(proposer))
    return service


def status(root: Path, monkeypatch, who: str = "me@example.com") -> dict:
    monkeypatch.setenv("DECIGRAPH_ACTOR", f"human:{who}")
    monkeypatch.chdir(root)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert cli_main(["status", "--json", "--root", str(root)]) in (0, 1)
    return json.loads(out.getvalue())


def count_equality_calls(root: Path, monkeypatch) -> int:
    calls = 0
    original = Decision.__eq__

    def counting(self, other):
        nonlocal calls
        calls += 1
        return original(self, other)
    monkeypatch.setattr(Decision, "__eq__", counting)
    status(root, monkeypatch)
    return calls


def test_status_never_compares_decision_objects(tmp_path, monkeypatch):
    """Deterministic: equality calls do not grow with the number of proposals (they used to grow quadratically)."""
    counts = {}
    for size in (200, 800):
        root = tmp_path / f"r{size}"
        make_repo(root, size)
        counts[size] = count_equality_calls(root, monkeypatch)
    assert counts[800] <= counts[200] * 4 + 50, counts          # linear at worst
    assert counts[800] < 800, counts                             # in fact it needs none per decision


def test_status_does_not_list_own_or_ineligible_proposals_as_waiting(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    service = make_repo(root, 0, config="approvers:\n  - boss@example.com\n  - me@example.com\n  - gen@example.com\n"
                        "path_approvers:\n  - path: src/billing\n    approvers: [boss@example.com]\n")
    mine = service.propose(Decision(title="Mine", summary="s", scope=Scope(paths=["src/ui/"])),
                           actor=Actor.human("me@example.com")).decisions[0]
    billing = service.propose(Decision(title="Billing choice", summary="s", scope=Scope(paths=["src/billing/"])),
                              actor=Actor.human("gen@example.com")).decisions[0]
    other = service.propose(Decision(title="Other choice", summary="s", scope=Scope(paths=["src/auth/"])),
                            actor=Actor.human("gen@example.com")).decisions[0]
    data = status(root, monkeypatch, "me@example.com")
    waiting = {item["id"] for item in data["awaiting_your_approval"]}
    assert waiting == {other.id}, "own proposal and one a path rule reserves for another approver must not be listed"
    assert {mine.id, billing.id} <= {item["id"] for item in data["proposed"]}
    boss = {item["id"] for item in status(root, monkeypatch, "boss@example.com")["awaiting_your_approval"]}
    assert boss == {mine.id, billing.id, other.id}


def test_status_not_an_approver_waits_for_nothing(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    make_repo(root, 3, config="approvers:\n  - boss@example.com\n")
    assert status(root, monkeypatch, "me@example.com")["awaiting_your_approval"] == []
    assert len(status(root, monkeypatch, "boss@example.com")["awaiting_your_approval"]) == 3


def test_status_text_lists_other_peoples_proposals_under_other_people(tmp_path, monkeypatch, capsys):
    root = tmp_path / "repo"
    service = make_repo(root, 0)
    service.propose(Decision(title="Mine", summary="s"), actor=Actor.human("me@example.com"))
    monkeypatch.setenv("DECIGRAPH_ACTOR", "human:me@example.com")
    cli_main(["status", "--root", str(root)])
    text = capsys.readouterr().out
    assert "Waiting for your approval" not in text and "Waiting for other people" in text


def test_overlap_list_is_capped_and_broad_scopes_rank_exact_cover_first(tmp_path):
    root = tmp_path / "repo"
    service = make_repo(root, 0)
    actor = Actor.human("gen@example.com")
    for n in range(30):
        service.propose(Decision(title=f"Deep {n}", summary="s", scope=Scope(paths=[f"src/api/v{n}/"])), actor=actor)
    exact = service.propose(Decision(title="Governs src", summary="s", scope=Scope(paths=["src/"])), actor=actor).decisions[0]
    broad = service.propose(Decision(title="Whole src", summary="s", scope=Scope(paths=["src/"])), actor=actor).decisions[0]
    report = service.overlaps_for(broad)
    assert len(report.overlaps) == overlap.MAX_OVERLAPS and report.total_overlaps > overlap.MAX_OVERLAPS
    lines = overlap.to_lines(report)
    assert any("and " in line and " more" in line for line in lines)
    assert report.overlaps[0].decision.id == exact.id, "the decision governing the same scope outranks sub-folder ones"


@pytest.mark.scale
def test_five_thousand_proposed_decisions_status_is_fast(tmp_path, monkeypatch):
    """H39 budget: 15-40s before the fix; target <3s, asserted generously (run with: pytest -m scale)."""
    root = tmp_path / "repo"
    make_repo(root, 5000)
    monkeypatch.setenv("DECIGRAPH_CACHE_DIR", str(tmp_path / "cache"))
    env = {**os.environ, "PYTHONPATH": SRC, "DECIGRAPH_ACTOR": "human:me@example.com",
           "DECIGRAPH_CACHE_DIR": str(tmp_path / "cache")}
    timings = {}
    for name, command in {"status": ["status"], "list": ["list"], "search": ["search", "billing"],
                          "why": ["why", "src/billing/mod4/x.py"], "validate": ["validate"]}.items():
        subprocess.run([sys.executable, "-m", "decigraph", *command], cwd=root, env=env, capture_output=True)
        start = time.perf_counter()
        done = subprocess.run([sys.executable, "-m", "decigraph", *command], cwd=root, env=env,
                              capture_output=True, text=True)
        timings[name] = time.perf_counter() - start
        assert done.returncode in (0, 1), done.stderr
    print("5,000 proposed:", {key: round(value, 2) for key, value in timings.items()})
    assert timings["status"] < 8, timings
    assert timings["list"] < 8 and timings["search"] < 8 and timings["why"] < 8, timings
    assert timings["validate"] < 20, timings
