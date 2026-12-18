"""Measure existing CLI retrieval on generated repositories; run before and after Phase 04."""
from __future__ import annotations

import argparse
import json
import os
import platform
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from scale_repo import generate


def invoke(root, env, *args):
    start = time.perf_counter()
    proc = subprocess.run(
        [sys.executable, "-m", "decigraph", *args],
        cwd=root, env=env, check=True, capture_output=True, text=True,
    )
    return (time.perf_counter() - start) * 1000, proc.stdout


def measure(count, repeat):
    with tempfile.TemporaryDirectory(prefix="decigraph-search-bench-") as directory:
        folder = Path(directory)
        root = folder / "repo"
        root.mkdir()
        start = time.perf_counter()
        generate(root, count)
        generated_ms = (time.perf_counter() - start) * 1000
        env = dict(os.environ)
        env.pop("DECIGRAPH_NO_CACHE", None)
        env["DECIGRAPH_CACHE_DIR"] = str(folder / "cache")
        startup, _ = invoke(root, env, "--help")
        cases = [
            ("billing", [], (count + 7) // 8),
            ("billing accepted", ["--status", "accepted"], sum(
                n % 3 != 0 for n in range(0, count, 8)
            )),
        ]
        reports = []
        for label, filters, expected in cases:
            env["DECIGRAPH_CACHE_DIR"] = str(folder / ("cache-" + label.replace(" ", "-")))
            args = ("search", "billing", "--root", str(root), "--json", "--limit", "10", *filters)
            cold, first = invoke(root, env, *args)
            baseline = json.loads(first)
            assert baseline["total"] == expected, (label, baseline["total"], expected)
            assert len(baseline["decisions"]) == min(10, expected)
            assert baseline["truncated"] == (expected > 10)
            warm = []
            for _ in range(repeat):
                elapsed, output = invoke(root, env, *args)
                assert json.loads(output) == baseline, "warm result changed"
                warm.append(elapsed)
            off, output = invoke(root, dict(env, DECIGRAPH_NO_CACHE="1"), *args)
            assert json.loads(output) == baseline, "cache-off result changed"
            reports.append(dict(query=label, matches=expected, cold_ms=round(cold, 3),
                                warm_median_ms=round(statistics.median(warm), 3),
                                warm_samples_ms=[round(v, 3) for v in warm],
                                cache_off_ms=round(off, 3)))
        return dict(count=count, generation_ms=round(generated_ms, 3),
                    cli_help_ms=round(startup, 3), cases=reports)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--counts", nargs="+", type=int, default=[100, 1000, 5000])
    parser.add_argument("--repeat", type=int, default=3)
    args = parser.parse_args()
    if args.repeat < 1 or any(n < 1 for n in args.counts):
        parser.error("counts and repeat must be positive")
    print(json.dumps(dict(python=sys.version, platform=platform.platform(),
                          sqlite=sqlite3.sqlite_version)), flush=True)
    for count in args.counts:
        print(json.dumps(measure(count, args.repeat), sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
