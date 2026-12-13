import random

import networkx as nx
import pytest

from decigraph.graph.engine import closing_cycle_path, cycle_path, relationship_projection


def directed(nodes=(), pairs=()):
    return relationship_projection(nodes, pairs, directed=True)


def test_empty_and_disconnected():
    assert cycle_path(directed()) is None
    graph = directed(['a', 'b', 'c'], [('a', 'b')])
    assert cycle_path(graph) is None
    assert set(graph) == {'a', 'b', 'c'}
    assert closing_cycle_path(graph, 'c', 'a') is None
    assert closing_cycle_path(graph, 'missing', 'a') is None


def test_self_loop():
    assert cycle_path(directed([], [('a', 'a')])) == ['a', 'a']
    assert closing_cycle_path(directed(), 'a', 'a') == ['a', 'a']


def test_independent_relationship_projections():
    depends = directed(['a', 'b'], [('a', 'b')])
    supersedes = directed(['a', 'b'], [('b', 'a')])
    related = relationship_projection(['a', 'b', 'c'], [('b', 'a'), ('b', 'c'), ('c', 'a')], directed=False)
    assert cycle_path(depends) is None
    assert cycle_path(supersedes) is None
    assert not related.is_directed()
    assert set(related.neighbors('a')) == {'b', 'c'}


def test_deterministic_cycle_and_candidate_path():
    pairs = [('a', 'b'), ('a', 'c'), ('b', 'd'), ('c', 'd'), ('d', 'a')]
    expected = cycle_path(directed('abcd', pairs))
    assert expected == ['a', 'b', 'd', 'a']
    for seed in range(20):
        rng = random.Random(seed)
        shuffled = pairs[:]
        rng.shuffle(shuffled)
        nodes = list('abcd')
        rng.shuffle(nodes)
        assert cycle_path(directed(nodes, shuffled)) == expected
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
    assert cycle_path(graph) is None
    witness = closing_cycle_path(graph, ids[-1], ids[0])
    assert witness == [ids[-1], *ids]
    graph.add_edge(ids[-1], ids[0])
    assert cycle_path(graph) == [*ids, ids[0]]


def test_projection_preserves_reference_to_unknown_node_for_diagnostics():
    graph = directed(['known'], [('known', 'missing')])
    assert set(graph) == {'known', 'missing'}
    assert nx.has_path(graph, 'known', 'missing')
