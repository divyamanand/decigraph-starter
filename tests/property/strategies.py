"""Constructive bounded domain generators and independent reference operations."""
from datetime import datetime, timezone
from hypothesis import strategies as st
from decigraph.schema import Decision, Scope
from decigraph.graph.models import Edge

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
ids = st.integers(min_value=0, max_value=2**128-1).map(lambda i: f"dec_{i:032x}")
invalid_ids = st.one_of(st.just(""), st.just("dec_" + "A"*32),
                        st.text(alphabet="xyz/.", min_size=1, max_size=40),
                        st.integers(0, 31).map(lambda n: "dec_" + "a"*n))
words = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=1, max_size=24)
statuses = st.sampled_from(["proposed", "accepted", "rejected", "deprecated", "superseded"])
relations = st.sampled_from(["depends_on", "supersedes", "conflicts_with", "related_to"])
scopes = st.builds(Scope, components=st.lists(words, max_size=4),
                   paths=st.lists(words.map(lambda s: "src/" + s), max_size=4),
                   tags=st.lists(words, max_size=4))

@st.composite
def decisions(draw):
    status = draw(statuses)
    return Decision(id=draw(ids), title="Decision " + draw(words), summary=draw(words),
                    status=status, scope=draw(scopes), created_at=T0, updated_at=T0,
                    decided_by="human:author" if status in ("accepted", "rejected") else None,
                    decided_at=T0 if status in ("accepted", "rejected") else None)

@st.composite
def graphs(draw, *, dag=False, loops=False, min_nodes=1):
    n = draw(st.integers(min_nodes, 7))
    nodes = tuple(f"dec_{i:032x}" for i in range(n))
    possible = [(a, b) for a in nodes for b in nodes
                if (loops or a != b) and (not dag or a < b)]
    if not possible:
        return nodes, frozenset()
    mode = draw(st.sampled_from(["empty", "dense", "arbitrary"]))
    if mode == "empty":
        edges = set()
    elif mode == "dense":
        edges = set(possible) - draw(st.sets(st.sampled_from(possible), max_size=min(5, len(possible))))
    else:
        edges = draw(st.sets(st.sampled_from(possible)))
    return nodes, frozenset(edges)

def reachable(pairs, source):
    """Finite fixed point, not a NetworkX traversal. Excludes zero-length paths."""
    reached = {b for a, b in pairs if a == source}
    while True:
        more = reached | {b for a, b in pairs if a in reached}
        if more == reached:
            return reached
        reached = more

def cyclic_edges(pairs):
    return {(a, b) for a, b in pairs if a in reachable(pairs, b)}

def records(nodes, pairs, relation="depends_on"):
    return ([Decision(id=n, title=f"Decision {i}", summary="S", created_at=T0, updated_at=T0)
             for i, n in enumerate(nodes)],
            [Edge.create(a, relation, b) for a, b in sorted(pairs)])
