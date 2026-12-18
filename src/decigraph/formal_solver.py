"""Full-snapshot linear SMT verification; never reads or writes decision storage."""
from __future__ import annotations

from fractions import Fraction
import re
from typing import Any
from time import perf_counter

from decigraph.formal_model import Expr, Snapshot

# Canonical units are bytes and seconds. Scalars are dimensionless.
UNITS = {
    "scalar": ("scalar", Fraction(1)), "B": ("memory", Fraction(1)),
    "KiB": ("memory", Fraction(1024)), "MiB": ("memory", Fraction(1024**2)),
    "GiB": ("memory", Fraction(1024**3)), "ms": ("time", Fraction(1, 1000)),
    "s": ("time", Fraction(1)),
}


class CompileError(ValueError):
    pass


def exact(value: int | str) -> Fraction:
    text = str(value)
    if len(text) > 80 or not re.fullmatch(r"-?\d+(?:/\d+|\.\d+)?", text):
        raise CompileError("expected bounded exact integer, decimal or fraction")
    try:
        return Fraction(text)
    except (ValueError, ZeroDivisionError) as exc:
        raise CompileError("invalid exact number") from exc


class Compiler:
    """Compile a closed expression grammar with dimensional and sort checks."""

    def __init__(self, snapshot: Snapshot, z3, ctx):
        self.z3, self.ctx = z3, ctx
        self.symbols = {}
        self.nodes = 0
        self.enums = {}
        for i, s in enumerate(sorted(snapshot.symbols, key=lambda s: s.name)):
            dimension, _ = UNITS[s.unit]
            if s.sort == "enum":
                labels = sorted(s.choices)
                sort, values = z3.EnumSort(f"enum{i}", [f"e{i}_{j}" for j in range(len(labels))], ctx=ctx)
                self.enums[s.name] = dict(zip(labels, values))
                self.symbols[s.name] = (z3.Const(f"v{i}", sort), f"enum:{s.name}")
                continue
            constructor = {"bool": z3.Bool, "int": z3.Int, "rational": z3.Real}[s.sort]
            self.symbols[s.name] = (constructor(f"v{i}", ctx=ctx), dimension if s.sort != "bool" else "bool")

    def compile(self, expr: Expr, depth: int = 0):
        self.nodes += 1
        if depth > 32 or self.nodes > 250000:
            raise CompileError("expression complexity limit exceeded")
        z3, ctx, op = self.z3, self.ctx, expr.op
        if op == "var":
            if expr.name not in self.symbols:
                raise CompileError(f"undeclared symbol: {expr.name}")
            return self.symbols[expr.name]
        if op == "enum":
            choices = self.enums.get(expr.name, {})
            if expr.value not in choices:
                raise CompileError(f"unknown enum literal: {expr.name}.{expr.value}")
            return choices[expr.value], f"enum:{expr.name}"
        if op == "bool":
            return z3.BoolVal(expr.value, ctx), "bool"
        if op == "number":
            dimension, factor = UNITS[expr.unit]
            v = exact(expr.value) * factor
            term = (z3.IntVal(v.numerator, ctx) if v.denominator == 1
                    else z3.RealVal(f"{v.numerator}/{v.denominator}", ctx))
            return term, dimension
        children = [self.compile(child, depth + 1) for child in expr.args]
        terms, dims = zip(*children)
        if op in ("and", "or", "not", "implies"):
            if any(d != "bool" for d in dims):
                raise CompileError(f"{op} requires Boolean operands")
            return {"and": z3.And, "or": z3.Or, "not": z3.Not, "implies": z3.Implies}[op](*terms), "bool"
        if op == "mul":
            if not any(child.op == "number" for child in expr.args):
                raise CompileError("nonlinear multiplication is unsupported")
            if any(d == "bool" or d.startswith("enum:") for d in dims) or "scalar" not in dims:
                raise CompileError("multiplication requires a scalar and numeric operands")
            return terms[0] * terms[1], dims[1] if dims[0] == "scalar" else dims[0]
        if len(set(dims)) != 1:
            raise CompileError(f"incompatible dimensions for {op}: {', '.join(dims)}")
        if op == "eq":
            return terms[0] == terms[1], "bool"
        if op == "ne":
            return terms[0] != terms[1], "bool"
        if op == "in":
            return z3.Or(*(terms[0] == term for term in terms[1:])), "bool"
        if dims[0] == "bool" or dims[0].startswith("enum:"):
            raise CompileError(f"{op} requires numeric operands")
        a, b = terms[:2]
        if op == "add":
            return sum(terms[1:], terms[0]), dims[0]
        if op == "sub":
            return a - b, dims[0]
        return {"lt": lambda: a < b, "le": lambda: a <= b,
                "gt": lambda: a > b, "ge": lambda: a >= b}[op](), "bool"


def verify_constraints(snapshot: Snapshot, *, timeout_ms: int = 5000,
                       include_timings: bool = False) -> dict[str, Any]:
    """Verify supplied assertions, not their natural-language meaning or authority.

    Complete coverage is only a caller declaration, never an approval guarantee.
    Invalid input raises CompileError rather than returning SAT.
    """
    if type(timeout_ms) is not int or not 1 <= timeout_ms <= 60000:
        raise CompileError("timeout must be 1..60000 ms")
    import z3

    started = perf_counter()
    ctx = z3.Context()
    compiler = Compiler(snapshot, z3, ctx)
    solver = z3.Solver(ctx=ctx)
    solver.set(timeout=timeout_ms)
    tracked = {}
    for i, c in enumerate(sorted(snapshot.constraints, key=lambda c: c.id)):
        try:
            assertion, dimension = compiler.compile(c.expression)
            if dimension != "bool":
                raise CompileError("constraint root must be Boolean")
        except CompileError as exc:
            raise CompileError(f"{c.id}: {exc}") from exc
        tag = f"track{i}"
        tracked[tag] = c
        solver.assert_and_track(assertion, z3.Bool(tag, ctx=ctx))
    incomplete = sorted(d.decision_id for d in snapshot.decisions if d.coverage != "complete")
    drafts = sorted(c.id for c in snapshot.constraints if c.formalization != "reviewed")
    result = {"coverage": "incomplete" if incomplete or drafts or not snapshot.decisions else "declared_complete",
              "unformalized_decisions": incomplete, "draft_constraints": drafts,
              "constraint_count": len(tracked), "authoritative": False}
    compile_finished = perf_counter()
    status = solver.check()
    solve_finished = perf_counter()

    def finish(report):
        if include_timings:
            report["timings_ms"] = {
                "compile": (compile_finished - started) * 1000,
                "solve": (solve_finished - compile_finished) * 1000,
                "explain": (perf_counter() - solve_finished) * 1000,
            }
        return report
    if status == z3.sat:
        model = solver.model()
        witness = {}
        for name, (term, dim) in compiler.symbols.items():
            value = model.eval(term, model_completion=True)
            label = next((label for label, choice in compiler.enums.get(name, {}).items()
                          if value.eq(choice)), str(value))
            witness[name] = {"value": label, "dimension": dim}
        return finish({**result, "status": "SAT", "witness": witness})
    if status == z3.unsat:
        core = sorted((tracked[str(tag)] for tag in solver.unsat_core()), key=lambda c: c.id)
        return finish({**result, "status": "UNSAT", "constraint_ids": [c.id for c in core],
                "decision_ids": sorted({c.decision_id for c in core}),
                "core": [c.model_dump(mode="json") for c in core],
                "explanation": "These tracked constraints cannot all hold simultaneously: "
                               + "; ".join(f"{c.id} ({c.decision_id}): {c.description}" for c in core)})
    return finish({**result, "status": "UNKNOWN", "reason": solver.reason_unknown()})
