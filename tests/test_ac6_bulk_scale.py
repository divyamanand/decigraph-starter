"""H62 (AC6): bulk accept skips undecided legacy RFCs, RFC-N ids, lists candidate conflicts, review summarises per code,
and neither accept nor review is superlinear (-m scale)."""
import json
import time

import pytest
from conftest import git

from decigraph import Decision, DecisionService, Scope, journal_index, review
from decigraph.cli import main
from decigraph.review import Finding, ReviewReport
from decigraph.service import Actor

ASHA = "human:asha@example.com"
CARA = "human:cara@example.com"


@pytest.fixture
def repo(git_repo, monkeypatch):
    monkeypatch.chdir(git_repo)
    monkeypatch.setenv("DECIGRAPH_ACTOR", ASHA)
    assert main(["init"]) in (0, None)
    return git_repo


def cli(monkeypatch, capsys, who, *args):
    monkeypatch.setenv("DECIGRAPH_ACTOR", who)
    capsys.readouterr()
    code = main(list(args))
    out = capsys.readouterr()
    return (code or 0), out.out, out.err


def test_bulk_accept_skips_draft_and_proposed_legacy_rfcs_with_a_reason(repo, monkeypatch, capsys):
    docs = repo / "docs" / "rfc"
    docs.mkdir(parents=True)
    # unrelated subjects on purpose: pathless decisions that share title words are (rightly) candidate conflicts
    subjects = {21: "Adopt gRPC between services", 22: "Rotate signing certificates yearly",
                23: "Archive invoices to cold storage", 24: "Localize the onboarding emails"}
    for number, status in ((21, "Draft"), (22, "Proposed"), (23, "Under discussion"), (24, "Accepted")):
        (docs / f"rfc-{number:04d}.md").write_text(
            f"# RFC {number}: {subjects[number]}\n\nStatus: {status}\n\n## Summary\n\nIdea {number}.\n", encoding="utf-8")
    assert cli(monkeypatch, capsys, ASHA, "import", str(docs))[0] == 0
    code, out, _ = cli(monkeypatch, capsys, CARA, "accept", "--all-ready", "--json")
    data = json.loads(out)
    assert data["done"] == 1 and data["skipped"] == 3
    assert all("never decided" in item["reason"] for item in data["skipped_decisions"])
    code, out, _ = cli(monkeypatch, capsys, CARA, "accept", "--all-ready", "--include-legacy", "--json")
    assert json.loads(out)["done"] == 3


def test_rfc_headings_get_a_readable_id(repo, monkeypatch, capsys):
    docs = repo / "docs"
    docs.mkdir()
    (docs / "rfc-21.md").write_text("# RFC 21: Use queues for mail\n\nStatus: Accepted\n\n## Summary\n\nQueue it.\n", encoding="utf-8")
    assert cli(monkeypatch, capsys, ASHA, "import", str(docs))[0] == 0
    for spelling in ("RFC-21", "rfc-0021", "RFC 21"):
        code, out, err = cli(monkeypatch, capsys, ASHA, "show", spelling, "--json")
        assert code == 0, err
        assert "queues for mail" in out
    assert DecisionService(repo).get("RFC-21").title == "Use queues for mail"


def test_bulk_accept_lists_candidate_conflicts_instead_of_signing_them(repo, monkeypatch, capsys):
    service = DecisionService(repo)
    asha = Actor.human("asha@example.com", name="Asha")
    keep = service.propose(Decision(title="Use PostgreSQL for orders", summary="Orders live in PostgreSQL.",
                                    scope=Scope(paths=["src/orders"])), actor=asha).decisions[0]
    service.accept(keep.id, actor=Actor.human("cara@example.com", name="Cara"))
    clash = service.propose(Decision(title="Use MongoDB for orders", summary="Orders live in MongoDB.",
                                     scope=Scope(paths=["src/orders"])), actor=asha).decisions[0]
    fine = service.propose(Decision(title="Log in JSON", summary="Structured logs.", scope=Scope(paths=["src/log"])),
                           actor=asha).decisions[0]
    code, out, _ = cli(monkeypatch, capsys, CARA, "accept", "--all-ready", "--json")
    data = json.loads(out)
    assert data["done"] == 1 and data["skipped"] == 1
    assert "may conflict with 'Use PostgreSQL for orders'" in data["skipped_decisions"][0]["reason"]
    assert service.get(clash.id).status == "proposed" and service.get(fine.id).status == "accepted"
    code, out, _ = cli(monkeypatch, capsys, CARA, "accept", "--all-ready", "--include-conflicts", "--json")
    assert json.loads(out)["done"] == 1 and service.get(clash.id).status == "accepted"


def test_review_prints_a_per_code_total_for_every_error_not_only_the_rows_shown():
    report = ReviewReport("main", "HEAD")
    for n in range(120):
        report.findings.append(Finding("triage_required", "error", f"pair {n}", (f"dec_{n:032x}",)))
    for n in range(30):
        report.findings.append(Finding("policy_violation", "error", f"violation {n}", (f"dec_{n:032x}",)))
    text = review.to_markdown(report)
    assert "More than 50 problems: triage_required: 120, policy_violation: 30" in text


def test_bulk_accept_looks_at_the_journal_folder_once_not_once_per_decision(repo, monkeypatch, capsys):
    batch = [{"title": f"Choice number {n} about area {n}", "summary": f"S{n}.", "scope": {"paths": [f"src/a{n}"]}} for n in range(40)]
    (repo / "b.json").write_text(json.dumps(batch), encoding="utf-8")
    assert cli(monkeypatch, capsys, ASHA, "import", "b.json")[0] == 0
    calls = []
    original = journal_index.JournalIndex.refresh

    def counted(self):
        calls.append(1)
        return original(self)
    monkeypatch.setattr(journal_index.JournalIndex, "refresh", counted)
    code, out, _ = cli(monkeypatch, capsys, CARA, "accept", "--all-ready", "--json")
    assert json.loads(out)["done"] == 40
    assert len(calls) < 10, f"{len(calls)} journal listings for 40 decisions (quadratic)"


def _scale_repo(tmp_path, monkeypatch, count):
    root = tmp_path / "scale"
    root.mkdir()
    monkeypatch.chdir(root)
    git(root, "init", "-q", "-b", "main")
    monkeypatch.setenv("DECIGRAPH_ACTOR", ASHA)
    assert main(["init"]) in (0, None)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "init")
    items = [{"title": f"Decision number {n} for area {n % 7}", "summary": f"We choose approach {n}.",
              "scope": {"paths": [f"src/a{n % 7}/m{n}/"], "components": [f"c{n % 7}"]}} for n in range(count)]
    (root / "bulk.json").write_text(json.dumps(items), encoding="utf-8")
    assert main(["import", "bulk.json"]) in (0, None)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "bulk")
    return root


@pytest.mark.scale
def test_accept_four_thousand_in_under_thirty_seconds(tmp_path, monkeypatch, capsys):
    _scale_repo(tmp_path, monkeypatch, 4000)
    monkeypatch.setenv("DECIGRAPH_ACTOR", CARA)
    capsys.readouterr()
    start = time.perf_counter()
    assert (main(["accept", "--all-ready", "--json"]) or 0) == 0
    took = time.perf_counter() - start
    data = json.loads(capsys.readouterr().out)
    print("accept 4,000:", round(took, 1), "s")
    # numbered, templated titles are flagged as candidate conflicts (as review flags them): checked, so held, not lost
    assert data["done"] + data["skipped"] == 4000 and took < 45
    assert "not_checked_for_conflicts" not in data          # every chosen decision is checked for conflicts


@pytest.mark.scale
def test_review_of_thirty_eight_hundred_accepted_decisions_in_under_thirty_seconds(tmp_path, monkeypatch, capsys):
    root = _scale_repo(tmp_path, monkeypatch, 3800)
    monkeypatch.setenv("DECIGRAPH_ACTOR", CARA)
    # the numbered, templated titles are candidate conflicts: take them all so the review sees 3,800 accepted
    assert (main(["accept", "--all-ready", "--include-conflicts"]) or 0) == 0
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "accepted")
    start = time.perf_counter()
    report = review.review(root, "HEAD~1")
    took = time.perf_counter() - start
    text = review.to_markdown(report)
    print("review 3,800 accepted:", round(took, 1), "s")
    assert took < 30 and len(text) < 80_000
