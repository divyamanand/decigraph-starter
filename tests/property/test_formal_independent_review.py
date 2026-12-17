"""Reconstructed mixed-domain oracle from the independent review description.

This is not the unpublished Codex test source. Its expected sets are
computed independently of Z3 using a complete finite representative domain.
"""
from itertools import combinations, product

from decigraph.formal_solver import verify_constraints
from decigraph.formal_simulation import compare_snapshots
from .test_formal_constraints import enum, num, op, snapshot, var


def test_mixed_domain_oracle_all_nonempty_subsets():
    a, b, db, x = map(var, ("app.a", "app.b", "app.db", "app.x"))
    symbols = [
        {"name": "app.a", "sort": "bool"},
        {"name": "app.b", "sort": "bool"},
        {"name": "app.db", "sort": "enum", "choices": ["postgres", "sqlite"]},
        {"name": "app.x", "sort": "int"},
    ]
    formulas = [
        a,
        op("implies", a, op("eq", db, enum("app.db", "postgres"))),
        op("eq", db, enum("app.db", "sqlite")),
        b,
        op("implies", b, op("ge", x, num(0))),
        op("implies", b, op("le", x, num(1))),
        op("and", op("ne", x, num(0)), op("ne", x, num(1))),
    ]
    assignments = list(product((False, True), (False, True),
                               ("postgres", "sqlite"), (-1, 0, 1, 2)))

    def checks(a, b, db, x):
        return (a, not a or db == "postgres", db == "sqlite",
                b, not b or x >= 0, not b or x <= 1, x not in (0, 1))

    def unsat(indices):
        return not any(all(checks(*values)[i] for i in indices) for values in assignments)

    cores = set()
    for size in range(1, 8):
        for ids in combinations(range(7), size):
            if unsat(ids) and all(not unsat(tuple(j for j in ids if j != i)) for i in ids):
                cores.add(tuple(f"c{i}" for i in ids))
    assert cores == {("c0", "c1", "c2"), ("c3", "c4", "c5", "c6")}

    complete = snapshot(formulas, symbols)
    result = verify_constraints(complete)
    assert result["status"] == "UNSAT"
    assert unsat(tuple(int(cid[1:]) for cid in result["constraint_ids"]))
    comparison = compare_snapshots(snapshot([], symbols), complete, max_checks=256)
    assert comparison["comparison_complete"]
    assert {tuple(c["constraint_ids"]) for c in comparison["new_conflicts"]} == cores
    for ids in combinations(range(3), 2):
        assert not unsat(ids)
        assert verify_constraints(snapshot([formulas[i] for i in ids], symbols))["status"] == "SAT"
