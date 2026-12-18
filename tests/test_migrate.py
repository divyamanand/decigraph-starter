"""decigraph migrate: rewrite decision files to the current schema, all or nothing, journal untouched."""
import json
import os

import pytest

from conftest import repo_snapshot
from decigraph.cli import main
from decigraph.migrate import MigrationError, migrate
from decigraph.repositories.markdown import parse_markdown
from decigraph.service import Actor, DecisionService
from decigraph.service import unit_of_work


@pytest.fixture(autouse=True)
def person(monkeypatch):
    """migrate journals its work as the person running it (an agent may not change accepted decisions)."""
    for name in ("DECIGRAPH_AGENT", "CLAUDECODE", "CURSOR_AGENT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DECIGRAPH_ACTOR", "human:asha")


@pytest.fixture
def repo(tmp_path, make_decision):
    """A repository with three decisions and a journal."""
    service = DecisionService(tmp_path)
    ids = [service.propose(make_decision(f"Decision {n}"), actor=Actor.human("asha")).decisions[0].id for n in range(3)]
    return tmp_path, service, ids


def decisions_dir(root):
    return root / ".decisions" / "decisions"


def set_version(root, decision_id, version):
    path = decisions_dir(root) / f"{decision_id}.md"
    text = path.read_text(encoding="utf-8")
    assert "schema_version: '1.5'" in text
    path.write_text(text.replace("schema_version: '1.5'", f"schema_version: '{version}'", 1), encoding="utf-8")
    return path


def journal_files(root):
    return {p.name: p.read_bytes() for p in (root / ".decisions" / "journal").glob("*.json")}


def stray_files(root):
    return [p for p in decisions_dir(root).iterdir() if not p.name.startswith("dec_") or p.suffix != ".md"]


def test_migrates_old_files_and_preserves_content(repo):
    root, service, ids = repo
    before = {i: service.decisions.get(i) for i in ids}
    set_version(root, ids[0], "1.1")
    set_version(root, ids[1], "1.2")
    journal = journal_files(root)

    result = migrate(root)

    assert sorted(result.migrated) == sorted(ids[:2])
    for i in ids:
        text = (decisions_dir(root) / f"{i}.md").read_text(encoding="utf-8")
        assert "schema_version: '1.5'" in text
        assert parse_markdown(text) == before[i]          # every field identical, incl. revision and timestamps
    after = journal_files(root)
    assert {n: b for n, b in after.items() if n in journal} == journal       # existing events never touched
    added = [json.loads(b) for n, b in after.items() if n not in journal]
    assert sorted(e["decision_ids"][0] for e in added) == sorted(ids[:2])    # one journaled migrate event each
    assert {e["action"] for e in added} == {"migrate"}
    assert stray_files(root) == []


def test_migrates_14_to_15_without_changing_approval_digest(repo):
    root, service, ids = repo
    before = service.decisions.get(ids[0]).text_digest()
    set_version(root, ids[0], "1.4")
    assert service.decisions.get(ids[0]).text_digest() == before
    assert migrate(root).migrated == [ids[0]]
    assert service.decisions.get(ids[0]).text_digest() == before


def test_dry_run_changes_nothing_and_lists(repo):
    root, _, ids = repo
    set_version(root, ids[0], "1.1")
    snap = repo_snapshot(root)
    result = migrate(root, dry_run=True)
    assert result.migrated == [] and result.would_migrate == [ids[0]]
    assert repo_snapshot(root) == snap


def test_rerun_is_a_noop(repo):
    root, _, ids = repo
    set_version(root, ids[0], "1.2")
    migrate(root)
    snap = repo_snapshot(root)
    result = migrate(root)
    assert result.migrated == [] and result.up_to_date == 3
    assert repo_snapshot(root) == snap


@pytest.mark.parametrize("version", ["1.0", "0.9", "2.0", "1.6", "banana"])
def test_unsupported_versions_error_and_touch_nothing(repo, version):
    root, _, ids = repo
    set_version(root, ids[0], "1.1")
    set_version(root, ids[1], version)
    snap = repo_snapshot(root)
    with pytest.raises(MigrationError) as raised:
        migrate(root)
    message = str(raised.value)
    assert ids[1] in message and version in message
    assert repo_snapshot(root) == snap                     # even the migratable 1.1 file is untouched
    with pytest.raises(MigrationError):
        migrate(root, dry_run=True)
    assert repo_snapshot(root) == snap


def test_one_unparseable_file_blocks_everything(repo):
    root, _, ids = repo
    set_version(root, ids[0], "1.1")
    (decisions_dir(root) / f"{ids[2]}.md").write_text("not a decision", encoding="utf-8")
    snap = repo_snapshot(root)
    with pytest.raises(MigrationError, match=ids[2]):
        migrate(root)
    assert repo_snapshot(root) == snap


def test_obsolete_version_message_names_manual_step(repo):
    root, _, ids = repo
    set_version(root, ids[0], "1.0")
    with pytest.raises(MigrationError, match="Manual step"):
        migrate(root)


def test_interruption_in_unit_of_work_leaves_files_unchanged(repo, monkeypatch):
    root, _, ids = repo
    for i in ids:
        set_version(root, i, "1.1")
    snap = repo_snapshot(root)
    real = os.replace
    calls = []

    def flaky(src, dst):
        calls.append(dst)
        if len(calls) == 2:
            raise OSError("power cut")
        return real(src, dst)

    monkeypatch.setattr(unit_of_work.os, "replace", flaky)
    with pytest.raises(OSError, match="power cut"):
        migrate(root)
    monkeypatch.undo()
    assert len(calls) == 2                                  # one file really was replaced, then rolled back
    assert repo_snapshot(root) == snap
    assert stray_files(root) == []


def test_raise_inside_commit_leaves_files_unchanged(repo, monkeypatch):
    root, _, ids = repo
    set_version(root, ids[0], "1.1")
    snap = repo_snapshot(root)

    def boom(self):
        raise RuntimeError("interrupted")
    monkeypatch.setattr(unit_of_work.UnitOfWork, "commit", boom)
    with pytest.raises(RuntimeError):
        migrate(root)
    assert repo_snapshot(root) == snap


def test_old_client_refuses_newer_schema_with_upgrade_message_and_writes_nothing(repo, make_decision):
    root, service, ids = repo
    set_version(root, ids[0], "1.6")
    snap = repo_snapshot(root)
    for call in (
        lambda: service.propose(make_decision("New"), actor=Actor.human("asha")),
        lambda: service.accept(ids[1], actor=Actor.human("asha")),
        lambda: service.decisions.list_all(),
        lambda: service.decisions.get(ids[0]),
    ):
        with pytest.raises(Exception) as raised:
            call()
        assert "upgrade" in str(raised.value).lower() and "1.6" in str(raised.value)
    assert repo_snapshot(root) == snap


def test_old_client_cli_refuses_with_upgrade_message(repo, capsys):
    root, _, ids = repo
    set_version(root, ids[0], "1.6")
    snap = repo_snapshot(root)
    code = main(["propose", "--root", str(root), "--title", "Another one", "--summary", "S"])
    assert code == 1 and "upgrade" in capsys.readouterr().err.lower()
    assert repo_snapshot(root) == snap


def test_cli_migrate(repo, capsys):
    root, _, ids = repo
    set_version(root, ids[0], "1.1")
    snap = repo_snapshot(root)

    assert main(["migrate", "--root", str(root), "--dry-run"]) == 0
    assert ids[0][:12] in capsys.readouterr().out and repo_snapshot(root) == snap

    assert main(["migrate", "--root", str(root), "--dry-run", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["dry_run"] is True and data["would_migrate"] == [ids[0]] and data["migrated"] == []

    assert main(["migrate", "--root", str(root), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["migrated"] == [ids[0]]

    assert main(["migrate", "--root", str(root)]) == 0
    assert "nothing to migrate" in capsys.readouterr().out.lower()


def test_cli_migrate_errors(repo, capsys):
    root, _, ids = repo
    set_version(root, ids[0], "1.0")
    snap = repo_snapshot(root)
    assert main(["migrate", "--root", str(root)]) == 1
    assert ids[0] in capsys.readouterr().err
    assert repo_snapshot(root) == snap


def test_cli_migrate_without_repository(tmp_path, capsys):
    assert main(["migrate", "--root", str(tmp_path)]) == 1
    assert "decigraph init" in capsys.readouterr().err


def test_dry_run_lists_13_files_and_migrate_rewrites_only_the_version(repo):
    root, _, ids = repo
    path = set_version(root, ids[0], "1.3")
    before_text = path.read_text(encoding="utf-8")
    assert "proposed_for" in before_text                   # a 1.3 file written by W3 keeps its value
    snap = repo_snapshot(root)
    assert migrate(root, dry_run=True).would_migrate == [ids[0]]
    assert repo_snapshot(root) == snap
    assert migrate(root).migrated == [ids[0]]
    after_text = path.read_text(encoding="utf-8")
    assert after_text == before_text.replace("schema_version: '1.3'", "schema_version: '1.5'", 1)
    assert migrate(root).migrated == []                    # idempotent


def test_migrate_does_not_invent_proposed_for(repo):
    root, _, ids = repo
    path = set_version(root, ids[0], "1.3")
    text = "\n".join(line for line in path.read_text(encoding="utf-8").splitlines() if not line.startswith("proposed_for:"))
    path.write_text(text + "\n", encoding="utf-8")
    migrate(root)
    migrated = parse_markdown(path.read_text(encoding="utf-8"))
    assert migrated.proposed_for is None and migrated.schema_version == "1.5"


def test_old_client_refuses_14_with_upgrade_message(repo, monkeypatch):
    """Simulate a decigraph that only knows schema 1.3 reading a 1.4 file."""
    from decigraph import schema
    from decigraph.repositories import markdown
    root, service, ids = repo
    set_version(root, ids[0], "1.4")
    snap = repo_snapshot(root)
    monkeypatch.setattr(schema, "SCHEMA_VERSION", "1.3")
    monkeypatch.setattr(markdown, "SCHEMA_VERSION", "1.3")
    with pytest.raises(Exception) as raised:
        service.decisions.get(ids[0])
    assert "upgrade" in str(raised.value).lower() and "1.4" in str(raised.value)
    assert repo_snapshot(root) == snap
