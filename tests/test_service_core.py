from datetime import datetime, timezone
import pytest
from decigraph import Decision, DecisionService, DecisionStatus, Edge, JSONEdgeRepository, RelationType
from decigraph.repositories.errors import DecisionAlreadyExists
from decigraph.service import NotFound, RepositoryUnreadable
from conftest import repo_snapshot

T0 = datetime(2026, 11, 18, 10, 0, tzinfo=timezone.utc)

def test_propose_forces_proposed_and_records_actor(tmp_path, make_decision, agent):
    service = DecisionService(tmp_path, clock=lambda: T0)
    result = service.propose(make_decision("Use PostgreSQL"), actor=agent)
    saved = result.decisions[0]
    assert (saved.status, saved.revision, saved.proposed_by) == ("proposed", 1, "agent:claude-code")
    assert saved.created_at == saved.updated_at == T0 and saved.approval is None
    assert service.get(saved.id) == saved
    assert result.action == "propose" and result.edges == [] and result.warnings == []

def test_propose_ignores_incoming_status(service, make_decision, human):
    saved = service.propose(make_decision("Pre-accepted", status=DecisionStatus.ACCEPTED), actor=human).decisions[0]
    assert saved.status == "proposed" and saved.decided_by is None and saved.decided_at is None

def test_propose_writes_one_journal_event_and_index(tmp_path, make_decision, human):
    service = DecisionService(tmp_path, clock=lambda: T0)
    result = service.propose(make_decision("Use PostgreSQL"), actor=human)
    events = service.journal.list_all()
    assert events == [result.event]
    assert (events[0].action, events[0].actor.label(), events[0].timestamp) == ("propose", "human:divyam", T0)
    change = events[0].changes[0]
    assert (change.kind, change.change, change.before_revision, change.after_revision, change.after_status) == ("decision", "created", None, 1, "proposed")
    assert (tmp_path / ".decisions" / "graph" / "index" / "graph.json").exists()

def test_propose_existing_id_is_refused_and_changes_nothing(service, make_decision, human):
    first = service.propose(make_decision("Use PostgreSQL"), actor=human).decisions[0]
    before = repo_snapshot(service.repository_root)
    clash = Decision(id=first.id, title="Something else", summary="S")
    with pytest.raises(DecisionAlreadyExists):
        service.propose(clash, actor=human)
    assert repo_snapshot(service.repository_root) == before

@pytest.mark.parametrize("bad_id", ["abc", "", "dec_" + "f" * 32, "../../etc/passwd"])
def test_get_unknown_or_malformed_id_is_not_found(service, bad_id):
    with pytest.raises(NotFound):
        service.get(bad_id)

def test_preexisting_dangling_edge_does_not_block_propose(service, make_decision, human):
    a = service.propose(make_decision("A title"), actor=human).decisions[0]
    ghost = "dec_" + "0" * 32
    JSONEdgeRepository(service.repository_root).create(Edge.create(a.id, RelationType.RELATED_TO, ghost))
    assert service.propose(make_decision("B title"), actor=human).decisions[0].title == "B title"

def test_unreadable_files_block_writes_and_reads_and_are_all_named(service, make_decision, human):
    service.propose(make_decision("A title"), actor=human)
    bad_dec = service.decisions.storage_dir / ("dec_" + "1" * 32 + ".md")
    bad_edge = service.edges.storage_dir / ("edge_" + "2" * 32 + ".json")
    bad_dec.write_text("<<<<<<< HEAD\n", encoding="utf-8"); bad_edge.write_text("not json", encoding="utf-8")
    before = repo_snapshot(service.repository_root)
    with pytest.raises(RepositoryUnreadable) as info:
        service.propose(make_decision("B title"), actor=human)
    assert set(info.value.paths) == {bad_dec, bad_edge}
    assert repo_snapshot(service.repository_root) == before
    with pytest.raises(RepositoryUnreadable):
        service.get("dec_" + "1" * 32)

def test_schema_11_file_is_saved_as_current_on_next_write(service, make_decision, human):
    saved = service.propose(make_decision("Old record"), actor=human).decisions[0]
    path = service.decisions.path_for(saved.id)
    path.write_text(path.read_text(encoding="utf-8").replace("schema_version: '1.4'", "schema_version: '1.1'"), encoding="utf-8")
    assert "schema_version: '1.1'" in path.read_text(encoding="utf-8")
    service.accept(saved.id, actor=human)
    assert "schema_version: '1.4'" in path.read_text(encoding="utf-8")

def test_failed_commit_leaves_repository_unchanged(service, make_decision, human, monkeypatch):
    service.propose(make_decision("A title"), actor=human)
    before = repo_snapshot(service.repository_root)
    from decigraph.service import unit_of_work as m
    real, calls = m.os.replace, {"n": 0}
    def flaky(src, dst):
        calls["n"] += 1
        if calls["n"] == 2: raise OSError("disk full")
        return real(src, dst)
    monkeypatch.setattr(m.os, "replace", flaky)
    with pytest.raises(OSError):
        service.propose(make_decision("B title"), actor=human)
    monkeypatch.setattr(m.os, "replace", real)
    assert repo_snapshot(service.repository_root) == before
