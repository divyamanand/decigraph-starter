"""Initial independent-oracle properties for the experimental formal engine."""
from itertools import combinations

import pytest
from hypothesis import given, strategies as st

from decigraph.formal_model import Snapshot
from decigraph.formal_solver import CompileError, verify_constraints

pytest.importorskip("z3", reason="run the Phase 03 isolated solver workflow to exercise these tests")


def var(name):
    return {"op": "var", "name": name}


def num(value, unit="scalar"):
    return {"op": "number", "value": value, "unit": unit}


def op(name, *args):
    return {"op": name, "args": args}


def snapshot(expressions, symbols=None):
    return Snapshot.model_validate({
        "decisions": [{"decision_id": f"d{i}", "revision": 1, "coverage": "complete"}
                      for i in range(len(expressions))],
        "symbols": symbols if symbols is not None else [{"name": "app.x", "sort": "int"}],
        "constraints": [
            {"id": f"c{i}", "decision_id": f"d{i}", "revision": 1,
             "description": f"requirement {i}", "source_statement": f"statement {i}",
             "scope": "app", "kind": "requirement", "formalization": "reviewed",
             "expression": expression}
            for i, expression in enumerate(expressions)
        ],
    })


def test_three_way_resource_conflict():
    symbols = [{"name": "app.replicas", "sort": "int"},
               {"name": "app.total_memory", "sort": "rational", "unit": "GiB"}]
    r, m = var("app.replicas"), var("app.total_memory")
    expressions = [op("ge", r, num(3)),
                   op("ge", m, op("mul", r, num(2, "GiB"))),
                   op("le", m, num(4096, "MiB"))]
    result = verify_constraints(snapshot(expressions, symbols))
    assert result["status"] == "UNSAT"
    assert result["decision_ids"] == ["d0", "d1", "d2"]
    assert result["constraint_ids"] == ["c0", "c1", "c2"]
    for pair in combinations(expressions, 2):
        assert verify_constraints(snapshot(pair, symbols))["status"] == "SAT"
    expressions[-1] = op("le", m, num(6, "GiB"))
    result = verify_constraints(snapshot(expressions, symbols))
    assert result["status"] == "SAT"
    assert result["witness"]["app.replicas"]["value"] == "3"


def test_invalid_and_incomplete():
    with pytest.raises(CompileError, match="undeclared"):
        verify_constraints(snapshot([op("eq", var("other.x"), num(1))]))
    with pytest.raises(CompileError, match="nonlinear"):
        verify_constraints(snapshot([op("eq", op("mul", var("app.x"), var("app.x")), num(1))]))
    with pytest.raises(CompileError, match="incompatible"):
        verify_constraints(snapshot([op("eq", var("app.x"), num(1, "GiB"))]))
    empty = Snapshot(decisions=({"decision_id": "d1", "revision": 1, "coverage": "unformalized"},),
                     symbols=(), constraints=())
    result = verify_constraints(empty)
    assert result["status"] == "SAT"
    assert result["coverage"] == "incomplete"
    assert result["authoritative"] is False


def test_namespaces_and_exact_units():
    symbols = [{"name": "payment.memory", "sort": "rational", "unit": "GiB"},
               {"name": "notification.memory", "sort": "rational", "unit": "MiB"}]
    result = verify_constraints(snapshot([
        op("eq", var("payment.memory"), num("1/2", "GiB")),
        op("eq", var("notification.memory"), num(1024, "MiB")),
        op("ne", var("payment.memory"), var("notification.memory")),
    ], symbols))
    assert result["status"] == "SAT"
    assert result["witness"]["payment.memory"]["value"] == "536870912"
    assert result["witness"]["notification.memory"]["value"] == "1073741824"


@given(st.lists(st.tuples(st.sampled_from(["ge", "le", "eq", "ne"]),
                          st.integers(-8, 8)), max_size=12))
def test_solver_against_exhaustive_integer_oracle(rules):
    checks = {"ge": lambda x, y: x >= y, "le": lambda x, y: x <= y,
              "eq": lambda x, y: x == y, "ne": lambda x, y: x != y}
    x = var("app.x")
    bounded = [("ge", -5), ("le", 5)] + rules
    expressions = [op(k, x, num(n)) for k, n in bounded]
    candidates = [i for i in range(-5, 6)
                  if all(checks[k](i, n) for k, n in bounded)]
    snap = snapshot(expressions)
    before = snap.model_dump_json()
    result = verify_constraints(snap)
    assert result["status"] == ("SAT" if candidates else "UNSAT")
    assert snap.model_dump_json() == before
    assert verify_constraints(snapshot(expressions[::-1]))["status"] == result["status"]
    if candidates:
        assert int(result["witness"]["app.x"]["value"]) in candidates
    else:
        core_rules = [bounded[int(c[1:])] for c in result["constraint_ids"]]
        # Core constants lie in [-8,8]; +/-9 witness any unbounded tail.
        assert not any(all(checks[k](i, n) for k, n in core_rules) for i in range(-9, 10))
