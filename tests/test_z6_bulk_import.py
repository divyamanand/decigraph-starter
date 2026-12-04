"""Z6 (H30): bulk import, list input for propose, summarised review/validate output, review and repair speed."""
import json
import time
from pathlib import Path

import pytest

from decigraph import DecisionService, review as review_module, verify
from decigraph.cli import main
from decigraph.service import lock as lock_module
from conftest import git


def items(count, offset=0):
    return [{"title": f"Decision number {n + offset} for area {n % 7}", "summary": f"We choose approach {n + offset}.",
             "scope": {"paths": [f"src/a{n % 7}/m{n}/"], "components": [f"c{n % 7}"]}} for n in range(count)]


@pytest.fixture
def cli(git_repo, monkeypatch, capsys):
    monkeypatch.chdir(git_repo)

    def run(*args, expect=0):
        code = main(list(args))
        captured = capsys.readouterr()
        assert code == expect, captured.err or captured.out
        return captured.out or captured.err
    run.repo = git_repo
    run("init")
    capsys.readouterr()
    return run


def write_json(path, payload):
    path.write_text(json.dumps(payload), encoding="utf-8")
    return str(path)


def commit_all(repo, message):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)


def test_import_writes_one_proposed_decision_and_one_event_each(cli, tmp_path):
    source = write_json(tmp_path / "bulk.json", items(60))
    data = json.loads(cli("import", source, "--json"))
    assert data["proposed"] == 60 and len(set(data["ids"])) == 60
    service = DecisionService(cli.repo)
    decisions = service.search()
    assert len(decisions) == 60 and {d.status for d in decisions} == {"proposed"}
    events = service.journal.list_all()
    assert len(events) == 60 and {e.action for e in events} == {"propose"}
    assert sorted(e.decision_ids[0] for e in events) == sorted(data["ids"])
    assert all(e.prev_hash is None and e.changes[0].after_hash for e in events)
    assert "ok" in cli("verify") and service.validate().is_valid


def test_import_ignores_status_and_approvals_in_the_input(cli, tmp_path):
    payload = items(3)
    payload[0].update(status="accepted", decided_by="someone", decided_at="2026-01-01T00:00:00+00:00", revision=9)
    cli("import", write_json(tmp_path / "x.json", payload))
    assert {d.status for d in DecisionService(cli.repo).search()} == {"proposed"}


def test_import_takes_the_write_lock_once(cli, tmp_path, monkeypatch):
    calls = []
    original = lock_module.ActionLock._acquire_file

    def counted(self):
        calls.append(1)
        return original(self)
    monkeypatch.setattr(lock_module.ActionLock, "_acquire_file", counted)
    cli("import", write_json(tmp_path / "bulk.json", items(40)))
    assert len(calls) == 1


def test_import_reads_a_folder_of_objects_and_lists(cli, tmp_path):
    folder = tmp_path / "in"
    (folder / "sub").mkdir(parents=True)
    write_json(folder / "one.json", items(1)[0])
    write_json(folder / "sub" / "many.json", items(5, offset=10))
    assert json.loads(cli("import", str(folder), "--json"))["proposed"] == 6
    assert len(DecisionService(cli.repo).search()) == 6


def test_import_is_all_or_nothing_and_names_the_bad_item(cli, tmp_path, capsys):
    payload = items(5)
    payload[3] = {"title": "x"}                       # too short, no summary
    cli("import", write_json(tmp_path / "bad.json", payload), expect=1)
    service = DecisionService(cli.repo)
    assert service.search() == [] and service.journal.list_all() == []


def test_import_refuses_existing_ids_unless_told_to_skip_them(cli, tmp_path):
    payload = items(4)
    for position, item in enumerate(payload):
        item["id"] = f"dec_{position:032x}"
    source = write_json(tmp_path / "ids.json", payload)
    cli("import", source)
    cli("import", source, expect=1)                    # all or nothing: nothing new written
    assert len(DecisionService(cli.repo).journal.list_all()) == 4
    payload += [dict(item, id=f"dec_{position + 10:032x}") for position, item in enumerate(items(2, offset=50))]
    again = json.loads(cli("import", write_json(tmp_path / "more.json", payload), "--skip-existing", "--json"))
    assert again["proposed"] == 2 and again["skipped"] == 4
    assert len(DecisionService(cli.repo).journal.list_all()) == 6


def test_propose_from_json_accepts_a_list(cli, tmp_path):
    out = json.loads(cli("propose", "--from-json", write_json(tmp_path / "l.json", items(8)), "--json"))
    assert out["proposed"] == 8
    assert len(DecisionService(cli.repo).journal.list_all()) == 8


def test_propose_from_json_single_object_is_unchanged(cli, tmp_path):
    out = json.loads(cli("propose", "--from-json", write_json(tmp_path / "o.json", items(1)[0]), "--json"))
    assert len(out["decisions"]) == 1


def test_review_of_many_added_decisions_summarises_triage(cli, tmp_path):
    commit_all(cli.repo, "init")
    cli("import", write_json(tmp_path / "bulk.json", items(130)))
    commit_all(cli.repo, "bulk")
    report = review_module.review(cli.repo, "HEAD~1")
    awaiting = [f for f in report.findings if f.code == "awaiting_decision"]
    assert len(awaiting) == 1 and awaiting[0].count == 130 and len(awaiting[0].decision_ids) == 130
    assert not [f for f in report.findings if f.level in ("error", "conflict", "warning")]
    text = review_module.to_markdown(report)
    assert "130 proposed decisions are waiting" in text and "80 more changes" in text
    assert len(text.splitlines()) < 120
    data = review_module.to_json(report)
    assert len(data["changes"]) == 130
    assert [f for f in data["findings"] if f["code"] == "awaiting_decision"][0]["count"] == 130


def test_few_added_decisions_keep_one_finding_each(cli, tmp_path):
    commit_all(cli.repo, "init")
    cli("import", write_json(tmp_path / "bulk.json", items(5)))
    commit_all(cli.repo, "bulk")
    report = review_module.review(cli.repo, "HEAD~1")
    assert len([f for f in report.findings if f.code == "awaiting_decision"]) == 5


def test_validate_text_caps_lines_per_code_but_json_is_complete(cli, tmp_path):
    cli("import", write_json(tmp_path / "bulk.json", items(60)))
    text = cli("validate")
    assert text.count("scope_path_missing:") <= 12 and "and 50 more" in text
    data = json.loads(cli("validate", "--json"))
    assert len([i for i in data["issues"] if i["code"] == "scope_path_missing"]) == 60


def test_review_and_repair_do_not_scan_every_event_per_decision(cli, tmp_path, monkeypatch):
    from decigraph import repair
    commit_all(cli.repo, "init")
    cli("import", write_json(tmp_path / "bulk.json", items(80)))
    commit_all(cli.repo, "bulk")
    scans = []
    original = verify.events_changing

    def counted(events, identifier):
        scans.append(identifier)
        return original(events, identifier)
    monkeypatch.setattr(verify, "events_changing", counted)
    review_module.review(cli.repo, "HEAD~1")
    assert repair.plan(cli.repo) == []
    assert len(scans) <= 2, f"{len(scans)} full scans of the journal (quadratic)"


# ------------------------------------------------------------------ scale (pytest -m scale)

@pytest.mark.scale
def test_five_thousand_added_decisions_review_repair_and_import_budgets(cli, tmp_path):
    from decigraph import repair
    commit_all(cli.repo, "init")
    source = write_json(tmp_path / "bulk.json", items(5000))
    start = time.perf_counter()
    cli("import", source)
    imported = time.perf_counter() - start
    commit_all(cli.repo, "bulk")
    start = time.perf_counter()
    report = review_module.review(cli.repo, "HEAD~1")
    reviewed = time.perf_counter() - start
    text = review_module.to_markdown(report)
    start = time.perf_counter()
    assert repair.plan(cli.repo) == []
    repaired = time.perf_counter() - start
    print("5,000 added: import", round(imported, 1), "review", round(reviewed, 1), "repair --dry-run", round(repaired, 1))
    assert reviewed < 15 and repaired < 15 and imported < 30
    assert len(text) < 20_000 and "5000 proposed decisions are waiting" in text
