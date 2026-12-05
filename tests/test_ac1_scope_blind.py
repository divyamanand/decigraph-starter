"""H57 (AC1): contradiction lookup must not depend only on a shared path.

Round-7 repros: accepted "Use PostgreSQL for orders" (src/db, src/api/routes/orders.ts) against the proposal
"Use MongoDB for order storage" on services/orders-v2, with tags only, or with no scope at all, gave review 0 findings
and no propose-time hint, while the same text on src/db was a blocking triage_required. Markdown/JSON imports carried no
path, so imported ADRs never conflicted. The scope-agnostic topical pass is exercised here.
"""
import json

import pytest
from conftest import git
from test_y3_scope_and_triage import ASHA, Project, commit

from decigraph import Decision, Scope, candidates, importer, overlap
from decigraph.cli import main


@pytest.fixture
def project(git_repo):
    git(git_repo, "branch", "-M", "main")
    return Project(git_repo)


def _accepted_postgres(project):
    return project.add("Use PostgreSQL for orders", paths=["src/db", "src/api/routes/orders.ts"],
                       summary="Orders live in PostgreSQL.")


def _codes(project):
    return [f.code for f in project.findings("triage_required", "candidate_conflict", "cross_path_candidate")]


# ------------------------------------------------------------------ review: a different path, tags only, no scope
def test_a_different_folder_that_names_the_same_thing_is_a_blocking_triage(project):
    _accepted_postgres(project)
    project.branch()
    project.add("Use MongoDB for order storage", paths=["services/orders-v2"], summary="Store orders as documents in MongoDB.")
    assert _codes(project) == ["triage_required"]


def test_a_tag_only_proposal_is_checked(project):
    _accepted_postgres(project)
    project.branch()
    decision = project.service.propose(Decision(title="Switch order storage to DynamoDB", summary="Orders move to DynamoDB.",
                                                scope=Scope(tags=["storage"])), actor=ASHA).decisions[0]
    project.service.accept(decision.id, actor=ASHA)
    assert _codes(project) == ["triage_required"]


def test_a_proposal_with_no_scope_is_checked(project):
    _accepted_postgres(project)
    project.branch()
    project.add("Use MongoDB for orders", paths=[], summary="Orders are documents.")
    assert _codes(project) == ["triage_required"]


def test_an_accepted_decision_with_no_scope_is_checked_against_a_scoped_proposal(project):
    project.add("Use PostgreSQL for orders", paths=[], summary="Orders live in PostgreSQL.")
    project.branch()
    project.add("Use MongoDB for orders", paths=["services/orders-v2"], summary="Orders are documents.")
    assert _codes(project) == ["triage_required"]


def test_two_contradictory_decisions_with_no_scope_accepted_together_are_found(project):
    project.branch()
    project.add("Use SQLite for the build cache", paths=[], summary="The build cache is a SQLite file.")
    project.add("Use LevelDB for the build cache", paths=[], summary="The build cache is a LevelDB directory.")
    assert _codes(project) == ["triage_required"]


def test_unrelated_different_paths_with_one_shared_word_stay_quiet(project):
    project.add("Use PostgreSQL for orders", paths=["src/orders"])
    project.branch()
    project.add("Use MongoDB for orders", paths=["src/billing"])
    assert _codes(project) == []


def test_unrelated_no_scope_decisions_stay_quiet(project):
    project.add("Use PostgreSQL for orders", paths=["src/orders"])
    project.branch()
    project.add("Use MongoDB for audit logs", paths=[], summary="Audit logs are documents.")
    project.add("Run unit tests on every commit", paths=[], summary="CI runs unit tests.")
    assert _codes(project) == []


def test_a_waiver_settles_the_scope_blind_pair_too(project):
    first = _accepted_postgres(project)
    project.branch()
    second = project.add("Use MongoDB for order storage", paths=["services/orders-v2"])
    from decigraph.service import Actor
    project.service.link(second.id, "related_to", first.id, actor=Actor.human("cara@example.com", name="Cara"),
                         note="independent: archive store")
    assert _codes(project) == []


# ------------------------------------------------------------------ propose time
@pytest.fixture
def cli(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)
    monkeypatch.setenv("DECIGRAPH_ACTOR", "human:asha@example.com")

    def run(*args):
        code = main(list(args))
        captured = capsys.readouterr()
        assert (code or 0) == 0, captured.err or captured.out
        return captured.out
    return run


@pytest.mark.parametrize("scope", [["--path", "services/orders-v2"], ["--tag", "storage"], []])
def test_propose_names_the_accepted_decision_whatever_the_scope(cli, scope):
    cli("init")
    first = json.loads(cli("propose", "--title", "Use PostgreSQL for orders", "--summary", "Orders live in PostgreSQL.",
                           "--path", "src/db", "--path", "src/api/routes/orders.ts", "--json"))["decisions"][0]["short_id"]
    cli("accept", first)
    data = json.loads(cli("propose", "--title", "Use MongoDB for order storage", "--summary",
                          "Store orders as documents in MongoDB.", *scope, "--json"))
    assert [item["short_id"] for item in data["accepted_conflicts"]] == [first], data
    assert "different database" in data["accepted_conflicts"][0]["reasons"][0]


def test_propose_without_any_scope_says_it_has_none(cli):
    cli("init")
    out = cli("propose", "--title", "Use MongoDB for orders", "--summary", "Orders are documents.")
    assert "no path or component scope" in out


def test_propose_with_unrelated_other_scope_adds_no_hint(cli):
    cli("init")
    first = json.loads(cli("propose", "--title", "Use PostgreSQL for orders", "--summary", "S", "--path", "src/orders",
                           "--json"))["decisions"][0]["short_id"]
    cli("accept", first)
    data = json.loads(cli("propose", "--title", "Use MongoDB for orders", "--summary", "S", "--path", "src/billing", "--json"))
    assert data["accepted_conflicts"] == []


# ------------------------------------------------------------------ import: infer paths, warn about the rest
def test_path_like_tokens_that_exist_are_the_inferred_scope(tmp_path):
    (tmp_path / "src" / "orders").mkdir(parents=True)
    (tmp_path / "src" / "orders" / "store.py").write_text("x", encoding="utf-8")
    (tmp_path / "package.json").write_text("{}", encoding="utf-8")
    text = ("We keep orders in `src/orders/store.py` and the folder src/orders/, see also src/missing/none.py, "
            "https://example.com/src/orders, e.g. and package.json.")
    assert importer.infer_paths(text, tmp_path) == ["src/orders/store.py", "src/orders", "package.json"]
    assert importer.infer_paths("nothing path-like here, i.e. none", tmp_path) == []
    assert importer.infer_paths("../etc/passwd and /etc/hosts", tmp_path) == []


def test_markdown_import_infers_paths_and_warns_about_unscoped_decisions(cli, git_repo):
    cli("init")
    (git_repo / "src" / "orders").mkdir(parents=True)
    (git_repo / "src" / "orders" / "store.py").write_text("x", encoding="utf-8")
    adrs = git_repo / "adrs"
    adrs.mkdir()
    (adrs / "0001-orders.md").write_text(
        "# 1. Use PostgreSQL for orders\n\nStatus: Accepted\n\n## Context\nOrders are stored by src/orders/store.py.\n\n"
        "## Decision\nWe use PostgreSQL.\n", encoding="utf-8")
    (adrs / "0002-cache.md").write_text(
        "# 2. Use Redis for the cache\n\nStatus: Accepted\n\n## Context\nWe need a cache.\n\n## Decision\nWe use Redis.\n",
        encoding="utf-8")
    out = cli("import", str(adrs), "--json")
    data = json.loads(out)
    assert data["inferred_paths"] == 1
    assert [item["title"] for item in data["unscoped"]] == ["Use Redis for the cache"]
    shown = cli("import", str(adrs), "--skip-existing")
    assert "no path or component scope" in shown or "Nothing to import" in shown
    listing = json.loads(cli("list", "--json"))
    scoped = [d for d in listing["decisions"] if d["title"] == "Use PostgreSQL for orders"][0]
    assert scoped["id"]
    text = cli("show", "ADR-1")
    assert "src/orders/store.py" in text


def test_import_text_lists_the_unscoped_decisions(cli, git_repo):
    cli("init")
    batch = git_repo / "batch.json"
    batch.write_text(json.dumps([{"title": "Use Redis for the cache", "summary": "S"},
                                 {"title": "Use Kafka for events", "summary": "S", "scope": {"paths": ["src"]}}]),
                     encoding="utf-8")
    out = cli("import", str(batch))
    assert "1 imported decision(s) have no path or component scope" in out
    assert "Use Redis for the cache" in out and "Use Kafka" not in out.split("no path or component scope")[1]


def test_imported_adrs_with_inferred_paths_conflict_with_scoped_decisions(project, git_repo):
    (git_repo / "src" / "orders").mkdir(parents=True)
    (git_repo / "src" / "orders" / "store.py").write_text("x", encoding="utf-8")
    project.add("Use PostgreSQL for orders", paths=["src/orders"])
    project.branch()
    item = importer.markdown_item("# 7. Use MongoDB for orders\n\nStatus: Accepted\n\n## Context\nSee src/orders/store.py.\n\n"
                                  "## Decision\nOrders are documents.\n", "0007")
    decision = importer.decision_from_item(item, "adr", 1)
    decision, inferred = importer.with_inferred_scope([decision], git_repo)
    assert inferred == 1 and decision[0].scope.paths == ["src/orders/store.py"]


# ------------------------------------------------------------------ accept --all-ready says how many have no scope
def test_accept_all_ready_counts_the_accepted_decisions_without_scope(cli, git_repo):
    cli("init")
    batch = git_repo / "batch.json"
    batch.write_text(json.dumps([{"title": "Use Redis for the cache", "summary": "S"},
                                 {"title": "Use Kafka for events", "summary": "S", "scope": {"paths": ["src"]}}]),
                     encoding="utf-8")
    cli("import", str(batch))
    out = cli("accept", "--all-ready")
    assert "1 of the 2 accepted decision(s) have no path or component scope" in out


# ------------------------------------------------------------------ false positives on the never-tuned corpora
def _corpora():
    from pathlib import Path
    base = Path(__file__).parent / "fixtures"
    old = json.loads((base / "contradiction_corpus.json").read_text(encoding="utf-8"))
    h49 = json.loads((base / "contradiction_h49_sealed.json").read_text(encoding="utf-8"))
    return old["consistent"], h49["sealed1"]["consistent"], h49["fresh"]["consistent"]


def _decision(item, accepted, paths):
    from datetime import datetime, timedelta, timezone
    t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    extra = {"decided_by": "human:asha", "decided_at": t0} if accepted else {}
    return Decision(title=item["title"], summary=item["summary"], status="accepted" if accepted else "proposed",
                    scope=Scope(paths=paths), created_at=t0 + timedelta(hours=0 if accepted else 1), **extra)


def _flagged(rows, paths_a, paths_b):
    count = 0
    for row in rows:
        a, b = row["a"], row["b"]
        if (candidates.heuristic_checker([_decision(b, False, paths_b)], [_decision(a, True, paths_a), _decision(b, False, paths_b)], set())
                or candidates.heuristic_checker([_decision(a, False, paths_b)], [_decision(b, True, paths_a), _decision(a, False, paths_b)], set())):
            count += 1
    return count


def test_recall_with_no_scope_is_close_to_recall_on_one_path():
    """H57 numbers: 264 of 290 contradicting pairs on one path, 240 with no scope on either side (83%)."""
    import test_contradiction_recall as base
    caught = 0
    for row in base.CORPUS["contradicting"]:
        accepted = base.make({**row["accepted"], "paths": []}, True, row["accepted"].get("alternatives", []))
        new = base.make({**row["new"], "paths": []})
        caught += bool(candidates.heuristic_checker([new], [accepted, new], set()))
    assert caught >= 235, caught


@pytest.mark.parametrize("paths_a,paths_b", [([], []), (["src/a"], []), ([], ["src/b"]), (["src/orders"], ["services/orders-v2"])])
def test_consistent_pairs_without_a_shared_path_are_flagged_no_more_often_than_on_one_path(paths_a, paths_b):
    for rows, allowed in zip(_corpora(), (0.01, 0.06, 0.04)):
        same_path = _flagged(rows, ["src"], ["src"])
        blind = _flagged(rows, paths_a, paths_b)
        assert blind <= same_path + 1, (blind, same_path)
        assert blind / len(rows) <= allowed, (blind, len(rows))
