"""Report medians and worst observed samples; the original tests remain the gate."""
import json
from pathlib import Path
from statistics import median
import sys


def summarize(root: Path) -> dict:
    summary = {}
    for revision in ("baseline", "candidate"):
        samples = {}
        missing = []
        for iteration in range(1, 4):
            prefix = root / f"{revision}-scale-{iteration}"
            operations = set()
            log = prefix.with_suffix(".log")
            if log.exists():
                for line in log.read_text(encoding="utf-8").splitlines():
                    if "SCALE_EVIDENCE " not in line:
                        continue
                    evidence = json.loads(line.split("SCALE_EVIDENCE ", 1)[1])
                    operation = evidence["operation"]
                    operations.add(operation)
                    for name, value in evidence["seconds"].items():
                        samples.setdefault(f"{operation}.{name}", []).append(value)
            if operations != {"measure", "write_timings"}:
                missing.append(f"iteration {iteration}: incomplete timings")
            rss = prefix.with_suffix(".rss-kib")
            if rss.exists():
                # GNU time's maximum resident-set size (KiB), not aggregate process-tree RSS.
                samples.setdefault("peak_rss_kib", []).append(int(rss.read_text().strip().splitlines()[-1]))
            else:
                missing.append(f"iteration {iteration}: missing RSS")
        summary[revision] = {
            "metrics": {name: {"median": median(values), "worst": max(values), "samples": values}
                        for name, values in sorted(samples.items())},
            "missing": missing,
        }
    return summary


if __name__ == "__main__":
    result = summarize(Path(sys.argv[1]))
    print(json.dumps(result, indent=2, sort_keys=True))
    sys.exit(int(any(row["missing"] for row in result.values())))
