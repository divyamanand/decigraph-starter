from copy import deepcopy
from hypothesis import given, strategies as st
import pytest
from decigraph.graph.engine import (relationship_projection, cycle_path, closing_cycle_path,
                                    cyclic_components, dependency_order)
from decigraph.graph.impact import analyze_impact
from decigraph.graph.validation import GraphValidator
from decigraph.graph.models import Edge
from .strategies import graphs, reachable, cyclic_edges, records, relations

def projection(nodes, pairs):
    return relationship_projection(nodes, pairs, directed=True)

def witness(path, pairs):
    assert path[0] == path[-1]
    assert len(path) >= 2
    assert len(set(path[:-1])) == len(path)-1
    assert set(zip(path, path[1:])) <= set(pairs)

@given(graphs(loops=True), st.data())
def test_cycle_and_candidate_against_fixed_point(case, data):
    nodes, pairs = case
    g = projection(nodes, pairs)
    expected = cyclic_edges(pairs)
    path = cycle_path(g)
    assert (path is not None) == bool(expected)
    if path:
        witness(path, pairs)
    groups = list(cyclic_components(g))
    assert {pair for _, edges, _ in groups for pair in edges} == expected
    for _, _, cycle in groups:
        witness(cycle, pairs)
    a, b = data.draw(st.tuples(st.sampled_from(nodes), st.sampled_from(nodes)))
    candidate = closing_cycle_path(g, a, b)
    assert (candidate is not None) == (a == b or a in reachable(pairs, b))
    if candidate:
        assert candidate[:2] == [a, b]
        witness(candidate, pairs | {(a,b)})
    assert set(g.edges) == pairs and set(g.nodes) == set(nodes)
    shuffled = data.draw(st.permutations(sorted(pairs)))
    shuffled_nodes = data.draw(st.permutations(nodes))
    other = projection(shuffled_nodes, shuffled)
    assert cycle_path(other) == path
    assert list(cyclic_components(other)) == groups

@given(graphs(loops=True), st.data())
def test_dependency_order(case, data):
    nodes, pairs = case
    subject = data.draw(st.sampled_from(nodes))
    subset = reachable(pairs, subject) | {subject}
    local = {(a,b) for a,b in pairs if a in subset and b in subset}
    order = dependency_order(projection(nodes,pairs), subject)
    if cyclic_edges(local):
        assert order is None
    else:
        assert len(order) == len(subset) and set(order) == subset
        assert all(order.index(b) < order.index(a) for a,b in local)

@given(graphs(), st.data())
def test_impact_direction_and_hypothetical_remove(case, data):
    nodes, pairs = case
    subject = data.draw(st.sampled_from(nodes))
    ds, es = records(nodes, pairs)
    before = deepcopy((ds, es))
    direct = {a for a,b in pairs if b == subject}
    down = reachable({(b,a) for a,b in pairs}, subject) - {subject}
    up = reachable(pairs, subject) - {subject}
    report = analyze_impact(ds, es, subject)
    assert set(report.directly_affected) == direct
    assert set(report.transitively_affected) == down - direct
    assert set(report.upstream_dependencies) == up
    assert set(report.downstream_dependents) == down
    assert analyze_impact(list(reversed(ds)), list(reversed(es)), subject) == report
    removed = analyze_impact(ds, es, subject, operation="remove")
    assert removed.proposed_status_changes == {subject: None}
    assert removed.proposed_upstream_dependencies == []
    assert removed.proposed_downstream_dependents == []
    assert (ds, es) == before

@given(graphs(min_nodes=2), relations)
def test_relation_direction_and_record_validation(case, relation):
    nodes, pairs = case
    ds, _ = records(nodes, pairs)
    a, b = nodes[:2]
    first, reverse = Edge.create(a, relation, b), Edge.create(b, relation, a)
    assert (first.edge_id == reverse.edge_id) == (relation in ("related_to","conflicts_with"))
    validator = GraphValidator()
    assert "duplicate_decision_id" in {i.code for i in validator.validate(ds+[ds[0]], []).errors}
    assert "duplicate_edge_id" in {i.code for i in validator.validate(ds, [first,first]).errors}
    assert "dangling_edge" in {i.code for i in validator.validate(ds[1:], [first]).errors}
    with pytest.raises(ValueError, match="Duplicate decision"):
        analyze_impact(ds+[ds[0]], [], a)

@given(graphs(min_nodes=2), st.data())
def test_new_cycles_cannot_be_masked_by_old_cycles(case, data):
    nodes, pairs = case
    all_pairs = [(a,b) for a in nodes for b in nodes if a != b]
    additions = data.draw(st.sets(st.sampled_from(all_pairs)))
    ds, old = records(nodes, pairs)
    _, merged = records(nodes, pairs | additions)
    validator = GraphValidator()
    before = validator.validate(ds, old)
    after = validator.validate(ds, merged)
    old_ids = {e.edge_id for e in old if (e.source_id,e.target_id) in cyclic_edges(pairs)}
    new_ids = {e.edge_id for e in merged if (e.source_id,e.target_id) in cyclic_edges(pairs | additions)} - old_ids
    findings = after.new_errors_since(before)
    found = {eid for issue in findings if issue.code=="depends_on_cycle" for eid in issue.cycle_edge_ids} - old_ids
    assert found == new_ids

@given(graphs(dag=True, min_nodes=2), st.data())
def test_dag_order_and_supersession_simulation(case, data):
    from decigraph.graph.lifecycle import plan_supersession
    from .strategies import statuses
    nodes, deps = case
    old, new = data.draw(st.permutations(nodes))[:2]
    pairs = [(a,b) for a in nodes for b in nodes if a!=b]
    supersedes = data.draw(st.sets(st.sampled_from(pairs)))
    states = {n: data.draw(statuses) for n in nodes}
    d, s = projection(nodes,deps), projection(nodes,supersedes)
    before = deepcopy(states)
    p = plan_supersession(old,new,states,d,s)
    allowed = states[old]=="accepted" and states[new] in ("accepted","proposed") and new not in reachable(supersedes,old)
    assert bool(p.blockers) == (not allowed)
    assert p.approval_required == (states[new]=="proposed")
    expected = {old:"superseded"} if allowed else {}
    if allowed and states[new]=="proposed":
        expected[new]="accepted"
    assert p.status_changes == expected
    assert p.relationship == ({"source_id":new,"relation":"supersedes","target_id":old} if allowed else None)
    upstream = reachable(deps,new)
    assert set(p.replacement_upstream) == upstream
    assert set(p.replacement_downstream) == reachable({(b,a) for a,b in deps},new)
    live_consumers = {a for a,b in deps if b==old and states[a] in ("accepted","proposed")}
    assert {v["decision_id"] for v in p.dependency_revalidations} == live_consumers
    for v in p.dependency_revalidations:
        assert not v["automatic_rewire"]
        assert v["rewire_would_cycle"] == (v["decision_id"] == new or v["decision_id"] in upstream)
    assert states == before and set(d.edges) == deps and set(s.edges) == supersedes
