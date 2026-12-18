"""Initial independent-oracle properties for the experimental formal engine."""
from itertools import combinations

import pytest
from hypothesis import given, settings, strategies as st

from decigraph.formal_model import Snapshot
from decigraph.formal_solver import CompileError, verify_constraints

import z3  # Required dependency: missing solver must fail collection.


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


def enum(name, value):
    return {"op": "enum", "name": name, "value": value}


def test_enum_membership_and_domain_isolation():
    symbols = [{"name": "app.db", "sort": "enum", "choices": ["postgres", "sqlite", "mysql"]},
               {"name": "other.db", "sort": "enum", "choices": ["postgres", "sqlite"]}]
    db = var("app.db")
    choices = op("in", db, enum("app.db", "postgres"), enum("app.db", "sqlite"))
    result = verify_constraints(snapshot([choices, op("ne", db, enum("app.db", "sqlite"))], symbols))
    assert result["status"] == "SAT"
    assert result["witness"]["app.db"]["value"] == "postgres"
    assert verify_constraints(snapshot([choices, op("eq", db, enum("app.db", "mysql"))], symbols))["status"] == "UNSAT"
    with pytest.raises(CompileError, match="incompatible"):
        verify_constraints(snapshot([op("eq", db, var("other.db"))], symbols))
    with pytest.raises(CompileError, match="unknown enum"):
        verify_constraints(snapshot([op("eq", db, enum("app.db", "redis"))], symbols))


def test_invalid_json_and_numeric_sort():
    from decigraph.formal_io import parse_snapshot
    from pydantic import ValidationError
    with pytest.raises(CompileError, match="Unicode"):
        parse_snapshot('\ud800')
    with pytest.raises(CompileError, match="invalid"):
        parse_snapshot(b'\xff')
    with pytest.raises(CompileError, match="duplicate JSON"):
        parse_snapshot('{"symbols": [], "symbols": []}')
    with pytest.raises(ValidationError):
        snapshot([{"op": "number", "value": 0.1}])
    with pytest.raises(CompileError, match="invalid exact number"):
        verify_constraints(snapshot([op("eq", var("app.x"), num("1/0"))]))
    with pytest.raises(CompileError, match="Boolean"):
        verify_constraints(snapshot([op("and", var("app.x"), {"op": "bool", "value": True})]))
    assert verify_constraints(snapshot([op("eq", var("app.x"), num("1/2"))]))["status"] == "UNSAT"


def test_existing_unsat_does_not_hide_new_and_resolved_conflicts():
    from decigraph.formal_simulation import compare_snapshots
    symbols = [{"name": "app.x", "sort": "int"}, {"name": "other.x", "sort": "int"}]
    a, b = var("app.x"), var("other.x")
    base = snapshot([op("eq", a, num(0)), op("eq", a, num(1)),
                     op("eq", b, num(0)), op("eq", b, num(0))], symbols)
    proposed = snapshot([op("eq", a, num(0)), op("eq", a, num(1)),
                         op("eq", b, num(0)), op("eq", b, num(1))], symbols)
    before = base.model_dump_json(), proposed.model_dump_json()
    result = compare_snapshots(base, proposed)
    assert result["comparison_complete"]
    assert result["base"]["status"] == result["proposed"]["status"] == "UNSAT"
    assert [c["constraint_ids"] for c in result["existing_conflicts"]] == [["c0", "c1"]]
    assert [c["constraint_ids"] for c in result["new_conflicts"]] == [["c2", "c3"]]
    assert result["resolved_conflicts"] == []
    reverse = compare_snapshots(proposed, base)
    assert [c["constraint_ids"] for c in reverse["resolved_conflicts"]] == [["c2", "c3"]]
    assert before == (base.model_dump_json(), proposed.model_dump_json())
    limited = compare_snapshots(base, proposed, max_checks=1)
    assert not limited["comparison_complete"]
    assert limited["proposed"]["status"] == "UNSAT"


def test_unknown_and_incomplete_never_exit_success(monkeypatch):
    from decigraph.formal_io import result_exit_code
    from decigraph.formal_simulation import compare_snapshots
    monkeypatch.setattr(z3.Solver, "check", lambda self, *args: z3.unknown)
    monkeypatch.setattr(z3.Solver, "reason_unknown", lambda self: "timeout")
    s = snapshot([op("eq", var("app.x"), num(1))])
    result = verify_constraints(s)
    assert result["status"] == "UNKNOWN"
    assert result["reason"] == "timeout"
    assert result_exit_code(result) == 2
    assert not compare_snapshots(s, s)["comparison_complete"]
    assert result_exit_code({"status": "SAT", "coverage": "incomplete"}) == 2


def test_cli_full_snapshot_focus_and_no_writes(tmp_path, capsys):
    import json
    from decigraph.cli import main
    s = snapshot([op("eq", var("app.x"), num(1)), op("eq", var("app.x"), num(2))])
    path = tmp_path / "snapshot.json"
    path.write_text(s.model_dump_json(), encoding="utf-8")
    before = path.read_bytes()
    assert main(["verify-constraints", "--snapshot", str(path), "--decision", "d0", "--json"]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["constraint_ids"] == ["c0", "c1"]
    assert result["focus_decision_id"] == "d0"
    assert path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [path]


@given(st.lists(st.tuples(st.sampled_from(["eq", "ne"]), st.booleans(), st.booleans()),
                min_size=0, max_size=7))
@settings(max_examples=40, deadline=None)
def test_conditional_logic_against_truth_table(rules):
    from itertools import product
    symbols = [{"name": "app.enabled", "sort": "bool"}, {"name": "app.flag", "sort": "bool"}]
    boolean = lambda v: {"op": "bool", "value": v}
    expressions = [op("implies", op("eq", var("app.enabled"), boolean(condition)),
                      op(kind, var("app.flag"), boolean(value))) for kind, condition, value in rules]
    candidates = [(a, b) for a, b in product((False, True), repeat=2)
                  if all(a != cond or ((b == val) if kind == "eq" else (b != val))
                         for kind, cond, val in rules)]
    result = verify_constraints(snapshot(expressions, symbols))
    assert result["status"] == ("SAT" if candidates else "UNSAT")
    if candidates:
        witness = tuple(result["witness"][name]["value"] == "True" for name in ("app.enabled", "app.flag"))
        assert witness in candidates


@given(st.lists(st.tuples(st.sampled_from(["eq", "ne"]), st.integers(0, 1)),
                min_size=0, max_size=4))
@settings(max_examples=30, deadline=None)
def test_minimal_core_enumeration_against_independent_subsets(rules):
    from decigraph.formal_simulation import compare_snapshots
    x = var("app.x")
    s = snapshot([op(kind, x, num(n)) for kind, n in rules])
    empty = snapshot([])
    # Constants 0 and 1: 2 represents every other integer.
    def unsat(indices):
        return not any(all((v == rules[i][1]) if rules[i][0] == "eq" else (v != rules[i][1])
                           for i in indices) for v in (0, 1, 2))
    expected = set()
    for size in range(1, len(rules) + 1):
        for ids in combinations(range(len(rules)), size):
            if unsat(ids) and all(not unsat(tuple(j for j in ids if j != i)) for i in ids):
                expected.add(tuple(f"c{i}" for i in ids))
    result = compare_snapshots(empty, s, max_checks=128)
    assert result["comparison_complete"]
    assert {tuple(c["constraint_ids"]) for c in result["new_conflicts"]} == expected
