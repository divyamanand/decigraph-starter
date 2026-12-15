import pytest
from decigraph import Decision, Edge, GraphValidator, RelationType
from decigraph.repositories.errors import DecisionAlreadyExists
from decigraph.service import GraphRuleViolation, InvalidAction, NotFound, PolicyViolation
from conftest import repo_snapshot

def propose_many(service, make_decision, actor, letters):
    return [service.propose(make_decision(f"{t} title"), actor=actor).decisions[0] for t in letters]

def accepted(service, make_decision, human, title):
    d = service.propose(make_decision(title), actor=human).decisions[0]
    return service.accept(d.id, actor=human).decisions[0]

def test_link_creates_edge_with_actor_and_journal(service, make_decision, human, agent):
    a, b = propose_many(service, make_decision, human, "AB")
    result = service.link(a.id, "depends_on", b.id, actor=agent, note="needs auth")
    edge = result.edges[0]
    assert (edge.source_id, edge.relation, edge.target_id, edge.created_by, edge.note) == (a.id, RelationType.DEPENDS_ON, b.id, "agent:claude-code", "needs auth")
    assert edge.created_at is not None and service.edges.get(edge.edge_id) == edge
    c = result.event.changes[0]
    assert (c.kind, c.change, c.before_revision, c.after_revision, c.before_status, c.after_status) == ("edge", "created", None, None, None, None)
    assert result.event.edge_ids == [edge.edge_id] and sorted(result.event.decision_ids) == sorted([a.id, b.id])

def test_link_is_idempotent_and_order_free_for_undirected(service, make_decision, human):
    a, b = propose_many(service, make_decision, human, "AB")
    first = service.link(a.id, "conflicts_with", b.id, actor=human)
    before = repo_snapshot(service.repository_root)
    again = service.link(b.id, RelationType.CONFLICTS_WITH, a.id, actor=human, note="different note")
    assert again.event is None and again.edges == first.edges
    assert repo_snapshot(service.repository_root) == before

def test_link_refuses_cycle_with_path_and_writes_nothing(service, make_decision, human):
    a, b, c = propose_many(service, make_decision, human, "ABC")
    service.link(a.id, "depends_on", b.id, actor=human); service.link(b.id, "depends_on", c.id, actor=human)
    before = repo_snapshot(service.repository_root)
    with pytest.raises(GraphRuleViolation) as info:
        service.link(c.id, "depends_on", a.id, actor=human)
    assert info.value.issues[0].code == "depends_on_cycle"
    assert info.value.issues[0].cycle_path == (c.id, a.id, b.id, c.id)
    assert repo_snapshot(service.repository_root) == before

def test_second_cycle_is_refused_even_when_one_already_exists(service, make_decision, human):
    a, b, c, d = propose_many(service, make_decision, human, "ABCD")
    for s, t in ((a, b), (b, a)):                      # pre-existing cycle, written without going through the service
        service.edges.create(Edge.create(s.id, "depends_on", t.id))
    service.link(c.id, "depends_on", d.id, actor=human)
    with pytest.raises(GraphRuleViolation):
        service.link(d.id, "depends_on", c.id, actor=human)

def test_cycles_allowed_for_undirected_relations(service, make_decision, human):
    a, b, c = propose_many(service, make_decision, human, "ABC")
    for s, t in ((a, b), (b, c), (c, a)):
        service.link(s.id, "related_to", t.id, actor=human)
    assert len(service.edges.list_all()) == 3

def test_link_input_errors(service, make_decision, human):
    a, b = propose_many(service, make_decision, human, "AB")
    before = repo_snapshot(service.repository_root)
    with pytest.raises(InvalidAction, match="supersede"):
        service.link(a.id, "supersedes", b.id, actor=human)
    with pytest.raises(InvalidAction):
        service.link(a.id, "blocks", b.id, actor=human)
    with pytest.raises(InvalidAction):
        service.link(a.id, "related_to", a.id, actor=human)
    with pytest.raises(NotFound):
        service.link(a.id, "related_to", "dec_" + "f" * 32, actor=human)
    with pytest.raises(NotFound):
        service.link("nonsense", "related_to", b.id, actor=human)
    assert repo_snapshot(service.repository_root) == before

def test_unlink(service, make_decision, human, agent):
    a, b = propose_many(service, make_decision, human, "AB")
    edge = service.link(a.id, "related_to", b.id, actor=human).edges[0]
    result = service.unlink(b.id, "related_to", a.id, actor=agent)
    assert result.removed_edges == [edge.edge_id] and service.edges.get(edge.edge_id) is None
    assert result.event.changes[0].change == "deleted"
    with pytest.raises(NotFound):
        service.unlink(a.id, "related_to", b.id, actor=human)
    with pytest.raises(NotFound):
        service.unlink("nonsense", "related_to", b.id, actor=human)
    with pytest.raises(InvalidAction):
        service.unlink(a.id, "supersedes", b.id, actor=human)

def test_unlink_can_remove_a_dangling_edge(service, make_decision, human):
    (a,) = propose_many(service, make_decision, human, "A")
    ghost = "dec_" + "0" * 32
    edge = service.edges.create(Edge.create(a.id, "related_to", ghost))
    assert service.unlink(a.id, "related_to", ghost, actor=human).removed_edges == [edge.edge_id]
    assert service.edges.list_all() == []

def test_supersede_writes_three_records_and_one_event(service, make_decision, human):
    old = accepted(service, make_decision, human, "Use MySQL")
    events_before = len(service.journal.list_all())
    result = service.supersede(old.id, make_decision("Use PostgreSQL"), actor=human, note="scaling")
    new, old_after = result.decisions
    edge = result.edges[0]
    assert (new.status, new.revision, new.decided_by, new.approval.mode) == ("accepted", 1, "human:divyam", "human")
    assert (old_after.status, old_after.revision) == ("superseded", old.revision + 1)
    assert (edge.source_id, edge.relation, edge.target_id) == (new.id, RelationType.SUPERSEDES, old.id)
    events = service.journal.list_all()
    assert len(events) == events_before + 1 and events[-1].action == "supersede" and events[-1].note == "scaling"
    assert sorted((c.kind, c.change) for c in events[-1].changes) == [("decision", "created"), ("decision", "updated"), ("edge", "created")]
    assert GraphValidator().validate(*service._load()).errors == []

def test_supersede_by_agent_follows_the_switch(service, make_decision, human, agent):
    old = accepted(service, make_decision, human, "Use MySQL")
    (service.base_dir / "config.yaml").write_text("allow_agent_accept: false\n", encoding="utf-8")
    with pytest.raises(PolicyViolation):
        service.supersede(old.id, make_decision("Use PostgreSQL"), actor=agent)
    (service.base_dir / "config.yaml").write_text("allow_agent_accept: true\n", encoding="utf-8")
    result = service.supersede(old.id, make_decision("Use PostgreSQL"), actor=agent)
    assert result.decisions[0].approval.mode == "agent"
    assert [w.code for w in result.warnings] == ["unconfirmed_agent_decision"]

def test_supersede_wrong_state_or_ids(service, make_decision, human):
    prop = service.propose(make_decision("Only proposed"), actor=human).decisions[0]
    old = accepted(service, make_decision, human, "Use MySQL")
    before = repo_snapshot(service.repository_root)
    with pytest.raises(InvalidAction):
        service.supersede(prop.id, make_decision("New one"), actor=human)
    with pytest.raises(NotFound):
        service.supersede("dec_" + "f" * 32, make_decision("New one"), actor=human)
    with pytest.raises(DecisionAlreadyExists):
        service.supersede(old.id, Decision(id=prop.id, title="Reused id", summary="S"), actor=human)
    assert repo_snapshot(service.repository_root) == before

def test_supersede_failure_mid_commit_restores_everything(service, make_decision, human, monkeypatch):
    old = accepted(service, make_decision, human, "Use MySQL")
    before = repo_snapshot(service.repository_root)
    from decigraph.service import unit_of_work as m
    real, calls = m.os.replace, {"n": 0}
    def flaky(src, dst):
        calls["n"] += 1
        if calls["n"] == 3: raise OSError("disk full")
        return real(src, dst)
    monkeypatch.setattr(m.os, "replace", flaky)
    with pytest.raises(OSError):
        service.supersede(old.id, make_decision("Use PostgreSQL"), actor=human)
    monkeypatch.setattr(m.os, "replace", real)
    assert repo_snapshot(service.repository_root) == before


def test_impact_leaves_authoritative_records_unchanged(service, make_decision, human):
    a, b, c = propose_many(service, make_decision, human, "ABC")
    service.link(b.id, "depends_on", a.id, actor=human)
    service.link(c.id, "depends_on", b.id, actor=human)
    before = repo_snapshot(service.repository_root)
    result = service.impact(a.id, operation="remove")
    assert result.directly_affected == [b.id]
    assert result.transitively_affected == [c.id]
    assert result.dependency_path(c.id) == [c.id, b.id, a.id]
    assert result.invalidated_explicit_requirements[0]["decision_id"] == b.id
    assert repo_snapshot(service.repository_root) == before


def test_supersession_impact_projects_lifecycle_without_approval_or_writes(service, make_decision, human):
    old = accepted(service, make_decision, human, "Old database")
    new, consumer = propose_many(service, make_decision, human, "NC")
    service.link(consumer.id, "depends_on", old.id, actor=human)
    before = repo_snapshot(service.repository_root)
    result = service.impact(old.id, operation="supersede", replacement_id=new.id)
    assert result.proposed_status_changes == {old.id: "superseded", new.id: "accepted"}
    assert result.supersession.approval_required
    assert result.supersession.dependency_revalidations[0]["decision_id"] == consumer.id
    assert repo_snapshot(service.repository_root) == before
