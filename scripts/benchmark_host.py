"""Linux CI diagnostics outside the measured pytest process. Never dump the environment."""
import hashlib
import importlib.metadata as metadata
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET


def read(path):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return None


def output(*args):
    return subprocess.run(args, text=True, capture_output=True, timeout=10).stdout.strip()


def snapshot():
    return {
        "epoch": time.time(), "load": os.getloadavg(),
        "cpu_ticks": (read("/proc/stat") or "").splitlines()[:1],
        "memory_kib": {k: int(v.split()[0]) for k, v in
                       (row.split(":") for row in (read("/proc/meminfo") or "").splitlines())
                       if k in ("MemTotal", "MemAvailable", "SwapFree", "Cached", "Dirty")},
        "pressure": {k: read("/proc/pressure/" + k) for k in ("cpu", "io", "memory")},
        "cgroup_v2": {k: read("/sys/fs/cgroup/" + k) for k in
                      ("cpu.max", "cpu.stat", "memory.max", "memory.current", "memory.events", "io.stat")},
        "cpu0_khz": read("/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq"),
        "filesystem": {name: {"type": output("stat", "-f", "-c", "%T", path),
                              "free_bytes": shutil.disk_usage(path).free}
                       for name, path in (("checkout", "."), ("temp", tempfile.gettempdir()))},
    }


def environment():
    packages = sorted((d.name, d.version) for d in metadata.distributions())
    start = time.perf_counter()
    subprocess.run([sys.executable, "-c", "pass"], check=True)
    startup = time.perf_counter() - start
    return {
        "runner": {k: os.getenv(k) for k in ("ImageOS", "ImageVersion", "RUNNER_OS", "RUNNER_ARCH",
                                            "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT", "PYTHONHASHSEED",
                                            "PYTHONDONTWRITEBYTECODE", "OMP_NUM_THREADS")},
        "kernel": platform.release(), "arch": platform.machine(), "cores": os.cpu_count(),
        "allowed_cores": len(os.sched_getaffinity(0)), "nice": os.getpriority(os.PRIO_PROCESS, 0),
        "scheduler": os.sched_getscheduler(0),
        "cpu": [line for line in (read("/proc/cpuinfo") or "").split("\n\n")[0].splitlines()
                if line.startswith(("model name", "cpu MHz", "vendor_id", "CPU implementer",
                                    "CPU architecture", "CPU variant", "CPU part", "CPU revision", "Hardware"))],
        "cpu_inventory": output("lscpu"),
        "python": sys.version, "startup_seconds": startup, "networkx": metadata.version("networkx"),
        "packages_sha256": hashlib.sha256(json.dumps(packages).encode()).hexdigest(),
        "checkout": output("git", "rev-parse", "HEAD"), "git": output("git", "--version"),
        "git_config": {k: output("git", "config", "--type=bool", "--get", k)
                       for k in ("commit.gpgsign", "core.preloadindex", "core.fscache")},
        "git_identity_set": all(output("git", "config", "--get", k) for k in ("user.email", "user.name")),
        "cache_override": "DECIGRAPH_CACHE_DIR" in os.environ,
        "bytecode_cache_present": Path("src/decigraph/__pycache__").is_dir(),
    }


def run(prefix, args):
    path = prefix.with_suffix(".host.json")
    data = {"execution": prefix.name, "environment": environment(), "before": snapshot()}
    path.write_text(json.dumps(data, indent=2))
    result = subprocess.run(["/usr/bin/time", "-q", "-f", "%M", "-o", str(prefix.with_suffix(".rss-kib")),
                             sys.executable, "-m", "pytest", *args])
    data.update(after=snapshot(), exit=result.returncode)
    path.write_text(json.dumps(data, indent=2))
    print("BENCHMARK_HOST", json.dumps(data))
    return result.returncode


def report(root, suite):
    """Keep failed baseline qualification separate from absolute candidate results."""
    paired = suite == "scale"
    revisions = {}
    packages = set()
    for revision in ("baseline", "candidate"):
        rows = []
        for suffix in (["scale-1", "scale-2", "scale-3"] if paired else ["supplemental"]):
            prefix = root / f"{revision}-{suffix}"
            data = json.loads(prefix.with_suffix(".host.json").read_text())
            packages.add(data["environment"]["packages_sha256"])
            cases = ET.parse(prefix.with_suffix(".xml")).findall(".//testcase")
            passed = (data["exit"] == 0 and len(cases) == (2 if paired else 4)
                      and all(c.find("failure") is None and c.find("error") is None
                              and c.find("skipped") is None for c in cases))
            rss = int(prefix.with_suffix(".rss-kib").read_text())
            rows.append({"run": prefix.name, "started": data["before"]["epoch"], "exit": data["exit"],
                         "peak_rss_kib": rss, "passed": passed and rss > 0})
        revisions[revision] = rows
    baseline = all(r["passed"] for r in revisions["baseline"])
    candidate = all(r["passed"] for r in revisions["candidate"])
    return {"baseline_qualified": baseline, "candidate_absolute_pass": candidate,
            "comparison_qualified": baseline and candidate and len(packages) == 1,
            "same_packages": len(packages) == 1, "runs": revisions}


if __name__ == "__main__":
    if sys.argv[1] == "--report":
        result = report(Path.cwd(), sys.argv[2])
        print(json.dumps(result, indent=2))
        sys.exit(int(not result["comparison_qualified"]))
    sys.exit(run(Path(sys.argv[1]), sys.argv[2:]))
