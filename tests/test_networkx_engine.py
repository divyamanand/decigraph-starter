import random

import networkx as nx
import pytest

from decigraph.graph.engine import closing_cycle_path, cyclic_components, relationship_projection


def directed(nodes=(), pairs=()):
    return relationship_projection(nodes, pairs, directed=True)


def production_witness(graph):
    components = list(cyclic_components(graph))
    return list(components[0][2]) if components else None


def test_empty_and_disconnected():
    assert production_witness(directed()) is None
    graph = directed(['a', 'b', 'c'], [('a', 'b')])
    assert production_witness(graph) is None
    assert set(graph) == {'a', 'b', 'c'}
    assert closing_cycle_path(graph, 'c', 'a') is None
    assert closing_cycle_path(graph, 'missing', 'a') is None


def test_self_loop():
    assert production_witness(directed([], [('a', 'a')])) == ['a', 'a']
    assert closing_cycle_path(directed(), 'a', 'a') == ['a', 'a']


def test_independent_relationship_projections():
    depends = directed(['a', 'b'], [('a', 'b')])
    supersedes = directed(['a', 'b'], [('b', 'a')])
    related = relationship_projection(['a', 'b', 'c'], [('b', 'a'), ('b', 'c'), ('c', 'a')], directed=False)
    assert production_witness(depends) is None
    assert production_witness(supersedes) is None
    assert not related.is_directed()
    assert set(related.neighbors('a')) == {'b', 'c'}


def test_deterministic_cycle_and_candidate_path():
    pairs = [('a', 'b'), ('a', 'c'), ('b', 'd'), ('c', 'd'), ('d', 'a')]
    expected = production_witness(directed('abcd', pairs))
    assert expected == ['a', 'b', 'd', 'a']
    for seed in range(20):
        rng = random.Random(seed)
        shuffled = pairs[:]
        rng.shuffle(shuffled)
        nodes = list('abcd')
        rng.shuffle(nodes)
        assert production_witness(directed(nodes, shuffled)) == expected
        graph = directed(nodes, [p for p in shuffled if p != ('d', 'a')])
        before = set(graph.edges)
        assert closing_cycle_path(graph, 'd', 'a') == ['d', 'a', 'b', 'd']
        assert set(graph.edges) == before


def test_candidate_detects_new_cycle_even_with_existing_cycle():
    graph = directed('abcd', [('a', 'b'), ('b', 'a'), ('c', 'd')])
    assert closing_cycle_path(graph, 'd', 'c') == ['d', 'c', 'd']


@pytest.mark.parametrize('size', [5000, 25000])
def test_long_chain(size):
    ids = [f'{i:06}' for i in range(size)]
    graph = directed(ids, zip(ids, ids[1:]))
    assert production_witness(graph) is None
    witness = closing_cycle_path(graph, ids[-1], ids[0])
    assert witness == [ids[-1], *ids]
    graph.add_edge(ids[-1], ids[0])
    assert production_witness(graph) == [*ids, ids[0]]


def test_projection_preserves_reference_to_unknown_node_for_diagnostics():
    graph = directed(['known'], [('known', 'missing')])
    assert set(graph) == {'known', 'missing'}
    assert nx.has_path(graph, 'known', 'missing')


def cyclic_edges(pairs):
    return {edge for _, edges, _ in cyclic_components(directed([], pairs)) for edge in edges}


def test_separate_cycles():
    old = [('a', 'b'), ('b', 'a')]
    added = [('c', 'd'), ('d', 'c')]
    assert cyclic_edges(old + added) - cyclic_edges(old) == set(added)


def test_new_chord_in_same_scc():
    old = [('a', 'b'), ('b', 'c'), ('c', 'a')]
    assert cyclic_edges(old + [('a', 'c')]) - cyclic_edges(old) == {('a', 'c')}


def test_split_is_not_new_cycle():
    old = [('a', 'b'), ('b', 'a'), ('b', 'c'), ('c', 'b')]
    assert not cyclic_edges(old[:2]) - cyclic_edges(old)


def test_new_bridge_merges_sccs():
    old = [('a', 'b'), ('b', 'a'), ('c', 'd'), ('d', 'c'), ('b', 'c')]
    assert cyclic_edges(old + [('d', 'a')]) - cyclic_edges(old) == {('b', 'c'), ('d', 'a')}


def test_self_loop_and_disconnected_cyclic_components():
    assert cyclic_edges([('a', 'a'), ('b', 'c')]) == {('a', 'a')}
    assert not cyclic_edges([])


@pytest.mark.parametrize('seed', range(20))
def test_differential_against_simple_cycles(seed):
    rng = random.Random(seed)
    pairs = [(str(a), str(b)) for a in range(7) for b in range(7) if rng.random() < .25]
    g = directed([], pairs)
    expected = set()
    for c in nx.simple_cycles(g):
        expected.update(zip(c, c[1:] + c[:1]))
    assert cyclic_edges(pairs) == expected
    first = list(cyclic_components(g))
    rng.shuffle(pairs)
    assert first == list(cyclic_components(directed([], pairs)))
