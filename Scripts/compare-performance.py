"""Compare matched clean build reports or paired device CSV files."""
import csv
import json
import math
from pathlib import Path
from statistics import median
import sys


def show(name, a, b):
    if not all(math.isfinite(x) and x > 0 for x in (a, b)):
        raise ValueError("Invalid or missing measurement for " + name)
    print(f"{name}: original {a:.3f}, Extended {b:.3f}, change {100*(b/a-1):+.2f}%")


def device(path):
    with path.open() as f:
        rows = list(csv.DictReader(f))
    if [r["iteration"] for r in rows] != list(map(str, range(8))):
        raise ValueError("Expected one first invocation and seven repetitions")
    times = [float(r["elapsed_ms"]) for r in rows]
    if not all(math.isfinite(x) and x > 0 for x in times):
        raise ValueError("Invalid device timing")
    return {"First call ms": times[0], "Repeat median ms": median(times[1:]),
            "Process lifetime peak MiB": max(int(r["process_high_water_bytes"]) for r in rows)/2**20}


def build(path):
    data = json.loads((path/"metrics.json").read_text())
    if data["exit_code"] or (path/"result.txt").read_text().strip() != "complete" or data.get("sample_error"):
        raise ValueError("Incomplete measurement")
    return data


def main(a, b):
    if a.is_file() and b.is_file():
        x, y = device(a), device(b)
        for key in x:
            show(key, x[key], y[key])
        return
    x, y = build(a), build(b)
    for key in ("system", "machine", "cpus", "cpu", "memory", "xcode", "sdk"):
        if not x.get(key) or x[key] != y[key]:
            raise ValueError("Unmatched build hosts: " + key)
    for key in ("ImageVersion", "RUNNER_IMAGE", "GITHUB_RUN_ID"):
        if not x["environment"].get(key) or x["environment"][key] != y["environment"][key]:
            raise ValueError("Unmatched runner environment: " + key)
    for key in ("wall_seconds", "child_cpu_seconds", "sampled_tree_rss_bytes",
                "workspace_allocated_bytes", "framework_allocated_bytes"):
        show(key, x[key], y[key])


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
