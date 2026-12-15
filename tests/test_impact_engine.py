from types import SimpleNamespace as Record
import random

import pytest

from decigraph.graph.impact import analyze_impact


def scope(paths=(), components=()):
    return Record(paths=list(paths), components=list(components))


def decision(identifier, status='accepted', paths=(), components=()):
    return Record(id=identifier, status=status, scope=scope(paths, components))


def edge(source, target, relation='depends_on'):
    return Record(source_id=source, target_id=target, relation=relation, edge_id=f'{source}:{relation}:{target}')


def test_diamond_and_direction():
    records = [decision(n) for n in 'abcdeu']
    edges = [edge('a', 'b'), edge('a', 'c'), edge('b', 'd'), edge('c', 'd'), edge('d', 'u')]
    report = analyze_impact(records, edges, 'd')
    assert report.directly_affected == ['b', 'c']
    assert report.transitively_affected == ['a']
    assert report.upstream_dependencies == ['u']
    assert report.downstream_dependents == ['a', 'b', 'c']
    assert report.dependency_path('a') == ['a', 'b', 'd']
    assert report.dependency_path('u', upstream=True) == ['d', 'u']
    assert report.no_identified_impact == ['e']
    assert report.invalidated_explicit_requirements == []
    for seed in range(5):
        rng = random.Random(seed)
        rng.shuffle(records); rng.shuffle(edges)
        assert analyze_impact(records, edges, 'd') == report


def test_context_does_not_propagate_and_scope_is_conservative():
    records = [decision('a', paths=['src/db']), decision('b'), decision('c'), decision('d'),
               decision('e', paths=['src/db/api.py']), decision('f')]
    edges = [edge('b', 'a', 'related_to'), edge('c', 'b'), edge('a', 'd', 'conflicts_with'), edge('f', 'd')]
    report = analyze_impact(records, edges, 'a')
    assert report.directly_affected == []
    assert report.relationship_context['related_to'] == ['b']
    assert report.relationship_context['conflicts_with'] == ['d']
    assert report.scope_candidates == ['e']
    assert report.revalidation_required == ['d', 'e']
    assert report.no_identified_impact == ['c', 'f']
    assert report.potentially_affected_paths == ['src/db', 'src/db/api.py']


def test_remove_explicit_dependency_only_and_no_mutation():
    records = [decision('a'), decision('b'), decision('c'), decision('d', status='deprecated')]
    edges = [edge('b', 'a'), edge('c', 'b'), edge('d', 'a')]
    report = analyze_impact(records, edges, 'a', operation='remove')
    assert report.directly_affected == ['b', 'd']
    assert report.transitively_affected == ['c']
    assert report.revalidation_required == ['b', 'c']
    assert report.invalidated_explicit_requirements == [dict(decision_id='b', edge_id='b:depends_on:a', requirement='depends_on', missing_target='a')]
    assert report.proposed_downstream_dependents == []
    assert report.dependency_path('c') == ['c', 'b', 'a']
    assert report.dependency_path('c', proposed=True) is None
    assert records[0].status == 'accepted' and len(edges) == 3


def test_supersession_does_not_rewire_dependencies():
    records = [decision('old'), decision('new', status='proposed'), decision('consumer')]
    edges = [edge('consumer', 'old'), edge('old', 'new', 'supersedes')]
    report = analyze_impact(records, edges, 'old', operation='supersede', replacement_id='new')
    assert report.directly_affected == ['consumer']
    assert report.revalidation_required == ['consumer', 'new']
    assert report.proposed_downstream_dependents == ['consumer']
    assert report.invalidated_explicit_requirements == []
    assert any('cycle' in item for item in report.simulation_issues)
    assert records[0].status == 'accepted' and len(edges) == 2


def test_change_scope_and_dependency_simulation():
    records = [decision('a', paths=['old']), decision('b'), decision('c', paths=['new/file']), decision('d')]
    edges = [edge('a', 'b'), edge('c', 'a')]
    report = analyze_impact(records, edges, 'a', proposed_scope=scope(['new']), proposed_dependencies=['d', 'c'])
    assert report.upstream_dependencies == ['b']
    assert report.proposed_upstream_dependencies == ['c', 'd']
    assert report.dependency_path('d', upstream=True, proposed=True) == ['a', 'd']
    assert report.scope_candidates == ['c']
    assert any('cycle' in item for item in report.simulation_issues)
    assert records[0].scope.paths == ['old'] and len(edges) == 2


def test_dangling_duplicate_and_invalid_simulation():
    records = [decision('a'), decision('b')]
    with pytest.raises(ValueError, match='Dangling'):
        analyze_impact(records, [edge('a', 'missing')], 'a')
    with pytest.raises(ValueError, match='Duplicate edge'):
        analyze_impact(records, [edge('a', 'b')]*2, 'a')
    with pytest.raises(ValueError, match='Proposed dependencies'):
        analyze_impact(records, [], 'a', proposed_dependencies=['a'])
    with pytest.raises(ValueError, match='Replacement'):
        analyze_impact(records, [], 'a', operation='supersede', replacement_id='a')


def test_long_chain_has_linear_explanation_storage():
    size = 10000
    ids = [f'{n:06}' for n in range(size)]
    report = analyze_impact([decision(n) for n in ids], [edge(a,b) for a,b in zip(ids,ids[1:])], ids[-1])
    assert len(report.dependency_next_hop) == size-1
    assert report.dependency_path(ids[0]) == ids
    assert len(report.revalidation_required) == size-1


def test_valid_supersession_projects_status_and_dependency_revalidation():
    records = [decision('old'), decision('new', status='proposed'), decision('consumer'), decision('indirect')]
    edges = [edge('consumer', 'old'), edge('indirect', 'consumer')]
    report = analyze_impact(records, edges, 'old', operation='supersede', replacement_id='new')
    assert report.proposed_status_changes == {'old': 'superseded', 'new': 'accepted'}
    assert report.supersession.approval_required
    assert report.supersession.relationship == {'source_id': 'new', 'relation': 'supersedes', 'target_id': 'old'}
    assert report.supersession.dependency_revalidations[0]['decision_id'] == 'consumer'
    assert report.revalidation_required == ['consumer', 'indirect', 'new']
    assert report.simulation_blockers == []
    assert records[0].status == 'accepted' and records[1].status == 'proposed'


def test_dependency_order_is_prerequisite_first_and_cycle_is_reported():
    records = [decision(n) for n in 'abcd']
    edges = [edge('a','b'), edge('a','c'), edge('b','d'), edge('c','d')]
    report = analyze_impact(records, edges, 'a')
    assert report.dependency_order_before == ['d','b','c','a']
    assert report.dependency_order_after == ['d','b','c','a']
    cyclic = analyze_impact(records, [*edges, edge('d','a')], 'a')
    assert cyclic.dependency_order_before is None


@pytest.mark.parametrize('reverse', [False, True])
def test_conditional_replacement_conflicts_do_not_propagate(reverse):
    records = [decision('old'), decision('new', status='proposed'),
               decision('x', paths=['src/x']), decision('y')]
    a, b = ('x', 'new') if reverse else ('new', 'x')
    edges = [edge(a, b, 'conflicts_with'), edge('y', 'x')]
    result = analyze_impact(records, edges, 'old', operation='supersede', replacement_id='new')
    assert result.relationship_context['replacement_conflicts_with'] == ['x']
    assert result.revalidation_required == ['new', 'x']
    assert result.no_identified_impact == ['y']
    assert result.potentially_affected_paths == ['src/x']
    blocked = analyze_impact(records, edges + [edge('old', 'new', 'supersedes')], 'old',
                             operation='supersede', replacement_id='new')
    assert blocked.simulation_blockers and 'replacement_conflicts_with' not in blocked.relationship_context


def test_new_dependency_on_retired_target_is_advisory():
    report = analyze_impact([decision('a'), decision('b', status='deprecated')], [], 'a', proposed_dependencies=['b'])
    assert any('deprecated' in issue for issue in report.simulation_issues)


def test_many_cycle_blockers_share_one_witness_tree():
    import json
    ids = [f'{n:06}' for n in range(2000)]
    report = analyze_impact([decision(n) for n in ids], [edge(a,b) for a,b in zip(ids,ids[1:])], ids[-1],
                            proposed_dependencies=ids[:-1])
    assert report.simulation_cycle_targets == ids[:-1]
    assert len(report.simulation_blockers) == len(ids) - 1
    assert report.simulation_cycle_path(ids[0]) == [ids[-1], *ids]
    assert report.simulation_cycle_path(ids[-1]) is None
    assert len(json.dumps(report.to_json())) < 1_000_000


def test_conditional_acceptance_rechecks_retired_prerequisite():
    records = [decision('old'), decision('new', status='proposed'), decision('prior', status='deprecated')]
    edges = [edge('new', 'prior')]
    result = analyze_impact(records, edges, 'old', operation='supersede', replacement_id='new')
    assert result.proposed_status_changes['new'] == 'accepted'
    assert any('prior' in issue and 'deprecated' in issue for issue in result.simulation_issues)
    assert not result.simulation_blockers
    assert 'prior' not in result.revalidation_required
    blocked = analyze_impact(records, edges + [edge('old', 'new', 'supersedes')], 'old',
                             operation='supersede', replacement_id='new')
    assert blocked.simulation_blockers and not any('prior' in issue for issue in blocked.simulation_issues)
