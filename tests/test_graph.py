from datetime import datetime, timezone
from decigraph.graph import Edge, GraphBuilder, GraphValidator, JSONEdgeRepository, MergeAnalyzer, RelationType
from decigraph.repositories.filesystem import MarkdownDecisionRepository
from decigraph.schema import Decision, DecisionStatus
from conftest import decision

def setup_graph(tmp_path):
    decisions = MarkdownDecisionRepository(tmp_path)
    edges = JSONEdgeRepository(tmp_path)
    return decisions, edges

def test_builder_creates_incoming_outgoing_and_relation_indexes(tmp_path, make_decision):
    decisions, edges = setup_graph(tmp_path)
    a = decisions.create(make_decision("Payment processing"))
    b = decisions.create(make_decision("Authentication"))
    edge = edges.create(Edge.create(a.id, "depends_on", b.id))
    graph = GraphBuilder(tmp_path, decisions, edges).build()
    assert graph.adjacency.outgoing[a.id] == [edge.edge_id]
    assert graph.adjacency.incoming[b.id] == [edge.edge_id]
    assert graph.adjacency.by_relation["depends_on"] == [edge.edge_id]
    assert (tmp_path / ".decisions/graph/index/graph.json").exists()

def test_undirected_edge_is_traversable_from_both_nodes(tmp_path, make_decision):
    decisions, edges = setup_graph(tmp_path)
    a = decisions.create(make_decision("Decision A"))
    b = decisions.create(make_decision("Decision B"))
    edge = edges.create(Edge.create(a.id, "conflicts_with", b.id))
    graph = GraphBuilder(tmp_path, decisions, edges).build(write=False)
    assert edge.edge_id in graph.adjacency.outgoing[a.id]
    assert edge.edge_id in graph.adjacency.outgoing[b.id]
    assert edge.edge_id in graph.adjacency.incoming[a.id]
    assert edge.edge_id in graph.adjacency.incoming[b.id]

def test_dangling_edge_is_structural_error(make_decision):
    a = make_decision("Decision A")
    missing = "dec_" + "f" * 32
    edge = Edge.create(a.id, "depends_on", missing)
    report = GraphValidator().validate([a], [edge])
    assert not report.is_valid
    assert any(issue.code == "dangling_edge" for issue in report.errors)

def test_dependency_cycle_is_rejected(make_decision):
    a, b, c = [make_decision(f"Decision {x}") for x in "ABC"]
    edges = [Edge.create(a.id, "depends_on", b.id), Edge.create(b.id, "depends_on", c.id), Edge.create(c.id, "depends_on", a.id)]
    report = GraphValidator().validate([a, b, c], edges)
    issue = next(issue for issue in report.errors if issue.code == "depends_on_cycle")
    assert issue.cycle_path[0] == issue.cycle_path[-1]
    assert set(issue.cycle_path[:-1]) == {a.id, b.id, c.id}

def test_supersedes_cycle_is_rejected(make_decision):
    a, b = [make_decision(f"Decision {x}") for x in "AB"]
    edges = [Edge.create(a.id, "supersedes", b.id), Edge.create(b.id, "supersedes", a.id)]
    report = GraphValidator().validate([a, b], edges)
    assert any(issue.code == "supersedes_cycle" for issue in report.errors)

def test_conflict_triangle_cycle_is_allowed(make_decision):
    a, b, c = [make_decision(f"Decision {x}") for x in "ABC"]
    edges = [Edge.create(a.id, "conflicts_with", b.id), Edge.create(b.id, "conflicts_with", c.id), Edge.create(c.id, "conflicts_with", a.id)]
    report = GraphValidator().validate([a, b, c], edges)
    assert report.is_valid

def test_related_to_triangle_cycle_is_allowed(make_decision):
    a, b, c = [make_decision(f"Decision {x}") for x in "ABC"]
    edges = [Edge.create(a.id, "related_to", b.id), Edge.create(b.id, "related_to", c.id), Edge.create(c.id, "related_to", a.id)]
    assert GraphValidator().validate([a, b, c], edges).is_valid

def test_candidate_edge_cycle_check_returns_path(make_decision):
    a, b, c = [make_decision(f"Decision {x}") for x in "ABC"]
    existing = [Edge.create(a.id, "depends_on", b.id), Edge.create(b.id, "depends_on", c.id)]
    cycle = GraphValidator().would_create_cycle(existing, Edge.create(c.id, "depends_on", a.id))
    assert cycle == [c.id, a.id, b.id, c.id]

def test_two_branch_edges_can_form_cycle_after_merge(make_decision):
    a, b, c = [make_decision(f"Decision {x}") for x in "ABC"]
    branch_a = [Edge.create(a.id, "depends_on", b.id)]
    branch_b = [Edge.create(b.id, "depends_on", c.id), Edge.create(c.id, "depends_on", a.id)]
    assert GraphValidator().validate([a, b, c], branch_a).is_valid
    assert GraphValidator().validate([a, b, c], branch_b).is_valid
    merged = GraphValidator().validate([a, b, c], branch_a + branch_b)
    assert not merged.is_valid
    assert any(issue.code == "depends_on_cycle" for issue in merged.errors)

def test_superseded_status_requires_supersedes_edge(make_decision):
    old = make_decision("Old decision", status=DecisionStatus.SUPERSEDED)
    report = GraphValidator().validate([old], [])
    assert any(issue.code == "missing_superseding_edge" for issue in report.errors)

def test_merge_analyzer_flags_accepted_explicit_conflict(make_decision):
    a = make_decision("PostgreSQL", status=DecisionStatus.ACCEPTED, components=["payments"])
    b = make_decision("MongoDB", status=DecisionStatus.ACCEPTED, components=["payments"])
    edge = Edge.create(a.id, "conflicts_with", b.id)
    result = MergeAnalyzer().analyze([a, b], [edge])
    assert any(issue.code == "accepted_decisions_conflict" for issue in result.findings)

def test_merge_analyzer_flags_scope_overlap_but_keeps_it_as_warning(make_decision):
    a = make_decision("Decision A", status=DecisionStatus.ACCEPTED, paths=["src/payments"])
    b = make_decision("Decision B", status=DecisionStatus.ACCEPTED, paths=["src/payments/api.py"])
    result = MergeAnalyzer().analyze([a, b], [])
    assert result.is_valid
    assert any(issue.code == "accepted_scope_overlap" for issue in result.findings)

def test_unconfirmed_agent_decision_is_a_warning(make_decision):
    now = datetime.now(timezone.utc)
    base = make_decision("Agent choice", status=DecisionStatus.ACCEPTED).model_dump(mode="python")
    agent = Decision.model_validate({**base, "approval": {"mode": "agent"}})
    report = GraphValidator().validate([agent], [])
    assert report.is_valid
    assert [i.code for i in report.warnings] == ["unconfirmed_agent_decision"]
    confirmed = Decision.model_validate({**base, "approval": {"mode": "agent", "confirmed_by": "human:divyam", "confirmed_at": now}})
    assert GraphValidator().validate([confirmed], []).warnings == []


def test_new_cycle_inside_existing_component_is_detected(make_decision):
    a, b, c = [make_decision(f"Decision {x}") for x in "ABC"]
    edges = [Edge.create(a.id, "depends_on", b.id), Edge.create(b.id, "depends_on", c.id),
             Edge.create(c.id, "depends_on", a.id)]
    validator = GraphValidator()
    before = validator.validate([a, b, c], edges)
    chord = Edge.create(a.id, "depends_on", c.id)
    after = validator.validate([a, b, c], [*edges, chord])
    assert len(after.new_errors_since(before)) == 1
    assert chord.edge_id in after.errors[0].cycle_edge_ids
    assert before.new_errors_since(after) == []


def test_existing_cycle_cannot_hide_an_independent_cycle(make_decision):
    a, b, c, d = [make_decision(f"Decision {x}") for x in "ABCD"]
    first = [Edge.create(a.id, "depends_on", b.id), Edge.create(b.id, "depends_on", a.id)]
    second = [Edge.create(c.id, "depends_on", d.id), Edge.create(d.id, "depends_on", c.id)]
    validator = GraphValidator()
    before = validator.validate([a, b, c, d], first)
    after = validator.validate([a, b, c, d], [*first, *second])
    assert len(after.errors) == 2
    assert len(after.new_errors_since(before)) == 1
    assert set(after.new_errors_since(before)[0].decision_ids) == {c.id, d.id}


def test_builder_keeps_multiple_relationships_and_isolated_nodes(tmp_path, make_decision):
    decisions, edges = setup_graph(tmp_path)
    a, b, isolated = [decisions.create(make_decision(f"Decision {x}")) for x in "ABC"]
    dependency = edges.create(Edge.create(a.id, "depends_on", b.id))
    related = edges.create(Edge.create(a.id, "related_to", b.id))
    builder = GraphBuilder(tmp_path, decisions, edges)
    first = builder.build(write=False)
    assert first.adjacency.outgoing[a.id] == sorted([dependency.edge_id, related.edge_id])
    assert first.adjacency.incoming[a.id] == [related.edge_id]
    assert first.adjacency.outgoing[b.id] == [related.edge_id]
    assert first.adjacency.incoming[b.id] == sorted([dependency.edge_id, related.edge_id])
    assert first.adjacency.outgoing[isolated.id] == first.adjacency.incoming[isolated.id] == []
    rows = {d.id: {"title": d.title, "status": d.status, "revision": d.revision} for d in (isolated, b, a)}
    second = builder.build(write=False, rows=rows, edges=[related, dependency])
    assert first.adjacency == second.adjacency


def test_export_indexes_match_networkx_without_importing_it_for_serialization(tmp_path, monkeypatch):
    import builtins
    from decigraph.graph.engine import record_projections

    ids = [f"dec_{i:032x}" for i in range(6)]
    edges = [Edge.create(ids[i], relation, ids[i + 1])
             for relation in RelationType for i in range(4)]
    rows = {node: {"title": "Test", "status": "proposed", "revision": 1}
            for node in ids if node != ids[4]}  # dangling endpoint and isolated node
    graphs = record_projections(rows, edges)
    expected_out = {node: [] for node in ids}
    expected_in = {node: [] for node in ids}
    for graph in graphs.values():
        for node in graph:
            forward = graph.out_edges if graph.is_directed() else graph.edges
            backward = graph.in_edges if graph.is_directed() else graph.edges
            expected_out[node].extend(e.edge_id for _, _, e in forward(node, data="record"))
            expected_in[node].extend(e.edge_id for _, _, e in backward(node, data="record"))

    real_import = builtins.__import__

    def guard(name, *args, **kwargs):
        if name.split(".")[0] == "networkx":
            raise AssertionError("index serialization must not materialize a graph")
        return real_import(name, *args, **kwargs)

    builder = GraphBuilder(tmp_path, *setup_graph(tmp_path))
    with monkeypatch.context() as patch:
        patch.setattr(builtins, "__import__", guard)
        result = builder.build(rows=rows, edges=[*reversed(edges), edges[0]])
    assert result.adjacency.outgoing == {k: sorted(v) for k, v in expected_out.items()}
    assert result.adjacency.incoming == {k: sorted(v) for k, v in expected_in.items()}
    assert result.adjacency.by_relation == {
        relation.value: sorted(e.edge_id for e in edges if e.relation == relation)
        for relation in RelationType
    }
    assert set(result.nodes) == set(rows)
    assert set(result.edges) == {e.edge_id for e in edges}
