"""G5 scale: the cached/indexed paths give exactly the uncached answers, and stay fast with thousands of decisions."""
from __future__ import annotations

import contextlib
import io
import json
import os
import random
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from decigraph import agent_hooks, index_cache, overlap, review as review_module, verify
from decigraph.cli import main as cli_main
from decigraph.graph.merge import MergeAnalyzer
from decigraph.repositories.markdown import parse_markdown, render_markdown
from decigraph.schema import Decision, Scope
from decigraph.service import Actor, DecisionService
from scale_repo import generate

SRC = str(Path(__file__).resolve().parents[1] / "src")


def run_cli(root: Path, *args: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = cli_main([*args, "--root", str(root)])
    return code, out.getvalue()


def snapshot_outputs(root: Path) -> dict:
    """Everything the scaled commands print for this repository."""
    outputs = {}
    for name, args in {
        "validate": ("validate", "--json"), "validate_overlaps": ("validate", "--overlaps", "--json"),
        "verify": ("verify", "--json"), "status": ("status", "--json"),
        "list": ("list", "--json"), "search": ("search", "billing", "--json"),
        "why": ("why", "src/billing/mod1/x.py", "--json"),
    }.items():
        outputs[name] = run_cli(root, *args)
    payload = {"tool_input": {"file_path": str(root / "src" / "billing" / "mod1" / "x.py")},
               "session_id": f"s{time.time_ns()}", "cwd": str(root)}
    outputs["hook"] = agent_hooks.pre_edit(payload)
    outputs["session_start"] = agent_hooks.session_start({"cwd": str(root)})
    report = review_module.review(root, "main")
    outputs["review"] = json.dumps(review_module.to_json(report), sort_keys=True, default=str)
    return outputs


@pytest.fixture
def scaled(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    monkeypatch.chdir(root)
    ids = generate(root, 150)
    service = DecisionService(root)
    actor = Actor.human("someone@example.com")
    service.propose(Decision(title="Brand new billing choice", summary="s",
                             scope=Scope(components=["billing"], paths=["src/billing/mod1/"])), actor=actor)
    return root, ids


def forget_caches(monkeypatch, mode: str, tmp_path: Path) -> None:
    index_cache.reset()
    if mode == "off":
        monkeypatch.setenv("DECIGRAPH_NO_CACHE", "1")
    else:
        monkeypatch.delenv("DECIGRAPH_NO_CACHE", raising=False)
        if mode == "cold":
            monkeypatch.setenv("DECIGRAPH_CACHE_DIR", str(tmp_path / f"fresh-{time.time_ns()}"))


def normalise(outputs: dict) -> dict:
    # Output that legitimately differs per run: the short-lived session id inside the hook is not printed.
    return outputs


def test_cached_and_uncached_outputs_are_identical(scaled, monkeypatch, tmp_path):
    root, _ = scaled
    forget_caches(monkeypatch, "off", tmp_path)
    expected = snapshot_outputs(root)
    assert expected["validate"][0] == 0 and "dec_" in expected["hook"]
    for mode in ("cold", "warm", "warm"):
        forget_caches(monkeypatch, mode, tmp_path)
        assert snapshot_outputs(root) == expected, f"{mode} cache changed an answer"


def test_hand_edits_are_never_hidden_by_the_cache(scaled, monkeypatch, tmp_path):
    """Warm every cache, then edit one accepted decision by hand: verify must flag it and the new text must show."""
    root, ids = scaled
    forget_caches(monkeypatch, "warm", tmp_path)
    snapshot_outputs(root)                                    # warm: parse cache and path index
    victim = next(i for i in ids if "accepted" in (root / ".decisions/decisions" / f"{i}.md").read_text())
    path = root / ".decisions" / "decisions" / f"{victim}.md"
    path.write_text(path.read_text().replace("We choose approach", "We FORGED approach", 1), encoding="utf-8")
    for mode in ("off", "warm"):
        forget_caches(monkeypatch, mode, tmp_path)
        code, text = run_cli(root, "verify", "--json")
        data = json.loads(text)
        assert code == 1 and not data["ok"]
        assert [i["code"] for i in data["issues"]] == ["hash_mismatch", "approval_provenance_missing", "accepted_without_quorum"]
        assert "FORGED" in (DecisionService(root).get(victim).summary)


def test_deleted_and_added_files_change_the_hook_answer(scaled, monkeypatch, tmp_path):
    root, ids = scaled
    forget_caches(monkeypatch, "warm", tmp_path)
    target = root / "src" / "billing" / "mod1" / "x.py"
    payload = lambda: {"tool_input": {"file_path": str(target)}, "session_id": f"s{time.time_ns()}", "cwd": str(root)}
    before = agent_hooks.pre_edit(payload())
    assert before and agent_hooks.pre_edit(payload()) == before         # second call uses the index
    governing = [d for d in DecisionService(root).applicable("src/billing/mod1/x.py")]
    assert governing
    (root / ".decisions" / "decisions" / f"{governing[0].decision.id}.md").unlink()
    after = agent_hooks.pre_edit(payload())
    assert governing[0].decision.title not in after


def test_corrupt_or_stale_cache_is_ignored(scaled, monkeypatch, tmp_path):
    root, _ = scaled
    forget_caches(monkeypatch, "off", tmp_path)
    expected = snapshot_outputs(root)
    forget_caches(monkeypatch, "warm", tmp_path)
    snapshot_outputs(root)
    cache_folder = index_cache.cache_dir(root)
    assert any(cache_folder.iterdir())
    for file in cache_folder.iterdir():
        file.write_text("{ not json", encoding="utf-8")
    index_cache.reset()
    assert snapshot_outputs(root) == expected
    for file in cache_folder.iterdir():
        file.write_text(json.dumps({"fingerprint": "someone-elses", "entries": {"x": 1}, "tree": "t"}), encoding="utf-8")
    index_cache.reset()
    assert snapshot_outputs(root) == expected


def test_cache_lives_outside_the_repository(scaled, monkeypatch, tmp_path):
    root, _ = scaled
    forget_caches(monkeypatch, "warm", tmp_path)
    snapshot_outputs(root)
    folder = index_cache.cache_dir(root)
    assert folder.exists() and root.resolve() not in folder.resolve().parents
    status = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--", ".decisions"],
                            capture_output=True, text=True).stdout
    assert "cache" not in status


def test_a_file_that_does_not_parse_is_never_cached(tmp_path, monkeypatch):
    forget_caches(monkeypatch, "warm", tmp_path)
    decision = Decision(title="Tee", summary="s")
    text = render_markdown(decision)
    index_cache.parse_decision(tmp_path, text)
    broken = text.replace("title: Tee", "title: [")
    with pytest.raises(Exception):
        index_cache.parse_decision(tmp_path, broken)
    with pytest.raises(Exception):
        index_cache.parse_decision(tmp_path, broken)
    assert index_cache.open_cache(tmp_path, "decision").misses == 1


def test_cached_record_equals_a_fresh_parse(tmp_path, monkeypatch):
    forget_caches(monkeypatch, "warm", tmp_path)
    decision = Decision(title="Use PostgreSQL", summary="s", context="c\nd", rationale="r",
                        scope=Scope(components=["db"], paths=["src/db/", "src/**/models.py"], tags=["x"]))
    text = render_markdown(decision)
    first, second = index_cache.parse_decision(tmp_path, text), index_cache.parse_decision(tmp_path, text)
    assert first == second == parse_markdown(text) and first is not second


# ------------------------------------------------- indexed algorithms equal the plain ones

def random_decisions(count: int, seed: int) -> list[Decision]:
    rng = random.Random(seed)
    folders = ["src", "src/a", "src/a/b", "src/c", "lib", "docs", "src/a/"]
    titles = ["Use Redis", "use redis!", "Adopt Kafka", "Pick Postgres", "Pick  postgres"]
    made = []
    for n in range(count):
        status = rng.choice(["accepted", "accepted", "proposed", "rejected"])
        fields = dict(title=rng.choice(titles) if rng.random() < 0.5 else f"Choice {n}", summary="s",
                      scope=Scope(components=rng.sample(["api", "db", "ui", "Api"], rng.randint(0, 2)),
                                  paths=rng.sample(folders + [f"{rng.choice(folders)}/f{n % 4}.py", "src/**/*.py"],
                                                   rng.randint(0, 3))))
        if status in ("accepted", "rejected"):
            fields.update(status=status, decided_by="p", decided_at=datetime.now(timezone.utc))
        made.append(Decision(**fields))
    return made


def naive_overlaps(accepted: list[Decision]):
    found = []
    for index, left in enumerate(accepted):
        for right in accepted[index + 1:]:
            components = sorted(set(left.scope.components) & set(right.scope.components))
            paths = sorted(MergeAnalyzer._overlapping_paths(left.scope.paths, right.scope.paths))
            if components or paths:
                found.append((left.id, right.id, components, paths))
    return found


@pytest.mark.parametrize("seed", range(6))
def test_overlap_index_matches_all_pairs(seed):
    decisions = random_decisions(60, seed)
    accepted = sorted((d for d in decisions if d.status == "accepted"), key=lambda d: d.id)
    expected = naive_overlaps(accepted)
    got = [i for i in MergeAnalyzer().analyze(decisions, []).findings if i.code == "accepted_scope_overlap"]
    assert sorted(i.decision_ids for i in got) == sorted((a, b) for a, b, _, _ in expected)
    assert MergeAnalyzer().analyze(decisions, [], overlaps=False).findings == []
    subset = {accepted[0].id, accepted[5].id}
    limited = [i.decision_ids for i in MergeAnalyzer().analyze(decisions, [], overlaps=subset).findings]
    assert sorted(limited) == sorted((a, b) for a, b, _, _ in expected if {a, b} & subset)


def naive_duplicate_pairs(decisions):
    pairs = []
    for item in decisions:
        if item.status not in overlap.LIVE_STATUSES or not overlap.normalise_title(item.title):
            continue
        for twin in decisions:
            if twin.status != "accepted" or twin.id == item.id:
                continue
            if overlap.normalise_title(item.title) != overlap.normalise_title(twin.title):
                continue
            if item.status == "accepted" and (item.created_at, item.id) < (twin.created_at, twin.id):
                continue
            if overlap.scopes_overlap(item.scope.paths, item.scope.components, twin.scope.paths, twin.scope.components):
                pairs.append((item, twin))
    return pairs


@pytest.mark.parametrize("seed", range(6))
def test_duplicate_pairs_match_the_quadratic_version(seed):
    decisions = random_decisions(60, seed)
    assert overlap.duplicate_pairs(decisions) == naive_duplicate_pairs(decisions)


def test_verify_index_matches_scanning_events(scaled):
    root, _ = scaled
    state = review_module.worktree_state(root)
    events = state.hashed_events()
    index = verify.changes_index(events)
    for decision_id, current in state.decision_hashes.items():
        assert verify.check_record(events, decision_id, current, index) == verify.check_record(events, decision_id, current)
        assert verify.recorded_hash(events, decision_id, index) == verify.recorded_hash(events, decision_id)
    assert verify.check_record(events, "dec_" + "0" * 32, None, index) == "unjournaled"


def test_path_index_candidates_cover_the_real_matches():
    from decigraph.path_index import PathIndex
    from decigraph import paths as scope_paths
    patterns = {"d1": ["src/a/"], "d2": ["src/a/b/c.py"], "d3": ["src/**/*.py"], "d4": ["*"], "d5": ["./lib//"],
                "d6": ["app/[id]/page.tsx"], "d7": ["docs"], "d8": ["src/a/b"]}
    index = PathIndex(patterns)
    for target in ["src/a/b/c.py", "src/a", "src/x/y.py", "lib/z", "app/[id]/page.tsx", "docs/readme.md", "other", "src"]:
        real = {i for i, ps in patterns.items() if scope_paths.best_match(ps, target) is not None}
        assert real <= index.candidates(target), target


# --------------------------------------------------------------------- speed

def timed(command: list[str], cwd: Path, stdin: str | None = None) -> float:
    env = {**os.environ, "PYTHONPATH": SRC}
    start = time.perf_counter()
    done = subprocess.run([sys.executable, "-m", "decigraph", *command], cwd=cwd, env=env, input=stdin,
                          capture_output=True, text=True)
    elapsed = time.perf_counter() - start
    assert done.returncode == 0 and done.stdout.strip() and not done.stderr.strip(), done.stderr + done.stdout
    return elapsed


def measure(root: Path, budgets: dict[str, float], *, cold_budget: float | None = None) -> dict[str, float]:
    hook_input = json.dumps({"tool_input": {"file_path": str(root / "src/billing/mod4/x.py")},
                             "session_id": f"s{time.time_ns()}", "cwd": str(root)})
    commands = {
        "validate": ["validate"], "verify": ["verify"], "review": ["review", "--base", "main"],
        "status": ["status"], "list": ["list"], "search": ["search", "billing"], "why": ["why", "src/app.py"],
        "hook": ["hook", "pre-edit"],
    }
    results = {}
    for name, command in commands.items():
        stdin = hook_input if name == "hook" else None
        first = timed(command, root, stdin)
        if cold_budget is not None and name in ("validate", "verify", "review"):
            assert first < cold_budget, f"cold {name} took {first:.1f}s"
        if name == "hook":
            stdin = json.dumps({**json.loads(hook_input), "session_id": f"s{time.time_ns()}"})
        results[name] = timed(command, root, stdin)
    for name, limit in budgets.items():
        assert results[name] < limit, f"{name} took {results[name]:.2f}s (limit {limit}s); all: {results}"
    return results


@pytest.fixture
def big_repo(tmp_path_factory, monkeypatch):
    def build(count: int) -> Path:
        root = tmp_path_factory.mktemp(f"scale{count}")
        generate(root, count)
        monkeypatch.setenv("DECIGRAPH_CACHE_DIR", str(tmp_path_factory.mktemp("big-cache")))
        subprocess.run(["git", "-C", str(root), "checkout", "-q", "-b", "feature"], check=True)
        DecisionService(root).propose(
            Decision(title="One more billing choice", summary="s", scope=Scope(paths=["src/billing/mod4/"])),
            actor=Actor.human("someone@example.com"))
        return root
    return build


def test_one_thousand_decisions_stay_fast(big_repo):
    """Regression guard with generous limits (before the index: validate ~13s, review ~7s, why ~4s at 1,000)."""
    root = big_repo(1000)
    measure(root, {"validate": 8, "verify": 8, "review": 8, "status": 8, "list": 5, "search": 5, "why": 5, "hook": 3})


@pytest.mark.scale
def test_five_thousand_decisions_meet_the_budgets(big_repo):
    """G5 budget at 5,000 decisions (run with: pytest -m scale)."""
    root = big_repo(5000)
    measure(root, {"validate": 15, "verify": 15, "review": 15, "status": 2, "list": 2, "search": 2, "why": 1, "hook": 1},
            cold_budget=15)


# ------------------------------------------------------------------ write path (H15)

def timed_write(root: Path, command: list[str], who: str) -> tuple[float, str]:
    env = {**os.environ, "PYTHONPATH": SRC, "DECIGRAPH_ACTOR": f"human:{who}"}
    start = time.perf_counter()
    done = subprocess.run([sys.executable, "-m", "decigraph", *command], cwd=root, env=env, capture_output=True, text=True)
    elapsed = time.perf_counter() - start
    assert done.returncode == 0, done.stderr + done.stdout
    return elapsed, done.stdout


def write_timings(root: Path) -> dict[str, float]:
    """propose / comment / accept as separate CLI processes, after one warm-up write that builds the indexes."""
    results = {}
    results["first (cold indexes)"], _ = timed_write(
        root, ["propose", "--title", "Warm the write indexes", "--summary", "s", "--path", "src/warm/"], "a@example.com")
    results["propose"], out = timed_write(
        root, ["propose", "--title", "Timed write one", "--summary", "s", "--path", "src/billing/mod4/", "--json"],
        "a@example.com")
    decision_id = json.loads(out)["decisions"][0]["id"]
    results["comment"], _ = timed_write(root, ["comment", decision_id, "--message", "timed comment"], "b@example.com")
    results["accept"], _ = timed_write(root, ["accept", decision_id], "b@example.com")
    return results


def test_one_thousand_decisions_writes_stay_fast(big_repo):
    """Regression guard with a generous bound (before the write-path index a write read all 1,000 decisions every time)."""
    root = big_repo(1000)
    results = write_timings(root)
    assert all(value < 5 for value in results.values()), results


@pytest.mark.scale
def test_five_thousand_decisions_a_single_write_takes_at_most_one_and_a_half_seconds(big_repo):
    """G5 write budget (H15): one propose / comment / accept <= 1.5s at 5,000 decisions (run with: pytest -m scale)."""
    root = big_repo(5000)
    results = write_timings(root)
    print("write timings at 5,000 decisions:", {key: round(value, 2) for key, value in results.items()})
    assert all(value <= 1.5 for key, value in results.items() if not key.startswith("first")), results
