"""Representative isolated formal-engine benchmarks; no repository writes.

Run on Linux: uv run --locked --extra dev python scripts/benchmark_formal.py
Each size/workload runs in a fresh process so peak RSS is comparable.
"""
from __future__ import annotations

import argparse
import json
import resource
import subprocess
import sys
from time import perf_counter

from decigraph.formal_model import Snapshot
from decigraph.formal_solver import verify_constraints


def make_snapshot(size, workload):
    symbols = [{"name": f"app.v{i}", "sort": "int"}
               for i in range(size if workload == "sparse" else 1)]
    decisions, constraints = [], []
    for i in range(size):
        decision = f"d{i}"
        decisions.append({"decision_id": decision, "revision": 1, "coverage": "complete"})
        name = f"app.v{i if workload == 'sparse' else 0}"
        comparison = "ge" if workload != "conflict" or i != size - 1 else "lt"
        value = i if workload == "dense" else (0 if comparison == "lt" else 1)
        constraints.append({
            "id": f"c{i}", "decision_id": decision, "revision": 1,
            "description": f"benchmark rule {i}", "source_statement": f"synthetic rule {i}",
            "scope": "app", "kind": "requirement", "formalization": "reviewed",
            "expression": {"op": comparison, "args": [
                {"op": "var", "name": name}, {"op": "number", "value": value}]},
        })
    return Snapshot.model_validate({"decisions": decisions, "symbols": symbols,
                                    "constraints": constraints})


def run(size, workload):
    started = perf_counter()
    snap = make_snapshot(size, workload)
    constructed = perf_counter()
    result = verify_constraints(snap, timeout_ms=15000, include_timings=True)
    expected = "UNSAT" if workload == "conflict" else "SAT"
    assert result["status"] == expected, result.get("reason", result["status"])
    return {"decisions": size, "workload": workload, "status": result["status"],
            "snapshot_build_ms": (constructed - started) * 1000,
            **result["timings_ms"], "total_ms": (perf_counter() - started) * 1000,
            "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            "core_size": len(result.get("constraint_ids", []))}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--size", type=int)
    parser.add_argument("--workload", choices=["sparse", "dense", "conflict"])
    args = parser.parse_args()
    if args.size is not None:
        if args.workload is None or args.size < 2:
            parser.error("size >= 2 and workload required")
        print(json.dumps(run(args.size, args.workload)))
        return
    rows = []
    for size in (100, 1000, 5000):
        for workload in ("sparse", "dense", "conflict"):
            output = subprocess.check_output([sys.executable, __file__, "--size", str(size),
                                              "--workload", workload], text=True, timeout=90)
            rows.append(json.loads(output))
    print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    main()
