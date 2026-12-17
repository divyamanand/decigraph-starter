"""Versioned, solver-independent input for experimental read-only verification.

This is a supplied snapshot, not an authoritative decision or approval record.
"""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr, model_validator

Name = Annotated[str, Field(strict=True, min_length=1, max_length=160,
                            pattern=r"^[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*$")]
Text = Annotated[str, Field(strict=True, min_length=1, max_length=4000)]
Unit = Literal["scalar", "B", "KiB", "MiB", "GiB", "ms", "s"]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Symbol(Model):
    # Fully-qualified name, e.g. payment.memory_budget.
    name: Name
    sort: Literal["bool", "int", "rational", "enum"]
    unit: Unit = "scalar"
    choices: tuple[Name, ...] = Field(default=(), max_length=128)

    @model_validator(mode="after")
    def valid_unit(self):
        if "." not in self.name:
            raise ValueError("symbol must be fully qualified")
        if self.sort != "rational" and self.unit != "scalar":
            raise ValueError("quantities require rational sort")
        if self.sort == "enum":
            if not self.choices or len(set(self.choices)) != len(self.choices):
                raise ValueError("enum requires distinct choices")
        elif self.choices:
            raise ValueError("choices are only valid for enum symbols")
        return self


class Expr(Model):
    op: Literal["var", "bool", "number", "enum", "in", "eq", "ne", "lt", "le", "gt", "ge",
                "and", "or", "not", "implies", "add", "sub", "mul"]
    args: tuple[Expr, ...] = Field(default=(), max_length=32)
    name: Name | None = None
    value: StrictBool | StrictInt | StrictStr | None = None
    unit: Unit = "scalar"

    @model_validator(mode="after")
    def shape(self):
        if self.op == "var":
            valid = self.name is not None and self.value is None and not self.args and self.unit == "scalar"
        elif self.op == "enum":
            valid = self.name is not None and type(self.value) is str and not self.args and self.unit == "scalar"
        elif self.op == "bool":
            valid = type(self.value) is bool and self.name is None and not self.args and self.unit == "scalar"
        elif self.op == "number":
            valid = type(self.value) in (int, str) and self.name is None and not self.args
        else:
            arity = len(self.args)
            valid = self.name is None and self.value is None and self.unit == "scalar"
            valid = valid and (arity >= 2 if self.op in ("and", "or", "add", "in")
                               else arity == (1 if self.op == "not" else 2))
        if not valid:
            raise ValueError(f"invalid operands or fields for {self.op}")
        return self


class Constraint(Model):
    id: Name
    decision_id: Name
    revision: Annotated[int, Field(strict=True, ge=1)]
    description: Text
    source_statement: Text
    scope: Name
    kind: Literal["fact", "capability", "requirement", "invariant", "resource_limit",
                  "prohibition", "conditional"]
    formalization: Literal["draft", "reviewed"] = "draft"
    expression: Expr


class DecisionCoverage(Model):
    decision_id: Name
    revision: Annotated[int, Field(strict=True, ge=1)]
    coverage: Literal["complete", "partial", "unformalized"]


class Snapshot(Model):
    schema_version: Literal["1"] = "1"
    decisions: tuple[DecisionCoverage, ...] = Field(max_length=10000)
    symbols: tuple[Symbol, ...] = Field(max_length=10000)
    constraints: tuple[Constraint, ...] = Field(max_length=20000)

    @model_validator(mode="after")
    def identities(self):
        for label, keys in (
            ("decision", [d.decision_id for d in self.decisions]),
            ("symbol", [s.name for s in self.symbols]),
            ("constraint", [c.id for c in self.constraints]),
        ):
            if len(keys) != len(set(keys)):
                raise ValueError(f"duplicate {label} identity")
        versions = {d.decision_id: d for d in self.decisions}
        owners = {c.decision_id for c in self.constraints}
        for c in self.constraints:
            d = versions.get(c.decision_id)
            if d is None or d.revision != c.revision or d.coverage == "unformalized":
                raise ValueError(f"invalid decision attribution for {c.id}")
        for d in self.decisions:
            if d.coverage == "complete" and d.decision_id not in owners:
                raise ValueError(f"complete decision has no constraints: {d.decision_id}")
        return self


class LocalConstraint(Model):
    """Approval-bound assertion with an identity local to its decision.

    The decision ID and current record revision are derived on export, never
    supplied by the author. This keeps an unchanged formalization stable
    through journaled approvals and other non-content revision increments.
    """
    id: Annotated[str, Field(strict=True, min_length=1, max_length=96,
                            pattern=r"^[A-Za-z0-9_-]+(?:\\.[A-Za-z0-9_-]+)*$")]
    description: Text
    source_statement: Text
    scope: Name
    kind: Literal["fact", "capability", "requirement", "invariant", "resource_limit",
                  "prohibition", "conditional"]
    formalization: Literal["draft", "reviewed"] = "draft"
    expression: Expr

    def bind(self, decision_id: str, revision: int) -> Constraint:
        return Constraint(**{**self.model_dump(mode="python"),
                             "id": f"{decision_id}.{self.id}",
                             "decision_id": decision_id, "revision": revision})


class DecisionFormalization(Model):
    """Canonical decision content; distinct from a caller-supplied snapshot."""
    schema_version: Literal["1"] = "1"
    coverage: Literal["complete", "partial"]
    symbols: tuple[Symbol, ...] = Field(default=(), max_length=1000)
    constraints: tuple[LocalConstraint, ...] = Field(default=(), max_length=2000)

    @model_validator(mode="after")
    def local_integrity(self):
        names = {s.name for s in self.symbols}
        if len(names) != len(self.symbols):
            raise ValueError("duplicate local symbol declaration")
        if len({c.id for c in self.constraints}) != len(self.constraints):
            raise ValueError("duplicate local constraint identity")
        if self.coverage == "complete" and not self.constraints:
            raise ValueError("complete formalization requires constraints")
        for c in self.constraints:
            pending = [(c.expression, 0)]
            nodes = 0
            while pending:
                expr, depth = pending.pop()
                nodes += 1
                if depth > 32 or nodes > 250000:
                    raise ValueError("expression complexity limit exceeded")
                if expr.op in ("var", "enum") and expr.name not in names:
                    raise ValueError(f"{c.id}: declare referenced symbol {expr.name} in this decision")
                pending.extend((arg, depth + 1) for arg in expr.args)
        return self

    def canonical_content(self) -> dict:
        """Stable JSON content, including every declaration and source statement."""
        data = self.model_dump(mode="json")
        for symbol in data["symbols"]:
            symbol["choices"].sort()
        data["symbols"].sort(key=lambda s: s["name"])
        data["constraints"].sort(key=lambda c: c["id"])
        return data
