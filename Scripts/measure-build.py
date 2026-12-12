"""Measure one build command. RSS is a sampled sum and may double-count shared pages."""
import argparse
import json
import os
from pathlib import Path
import platform
import resource
import shutil
import subprocess
import time


def sample(pid):
    rows = subprocess.check_output(["ps", "-axo", "pid=,ppid=,rss="], text=True, timeout=3)
    children = {}
    rss = {}
    for row in rows.splitlines():
        child, parent, size = map(int, row.split())
        children.setdefault(parent, []).append(child)
        rss[child] = size * 1024
    pending = [pid]
    seen = set()
    while pending:
        child = pending.pop()
        if child not in seen:
            seen.add(child)
            pending.extend(children.get(child, ()))
    return sum(rss[k] for k in seen if k in rss)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("report", type=Path)
    parser.add_argument("root", type=Path)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    root = args.root.resolve()
    report = dict(schema=1, system=platform.platform(), machine=platform.machine(),
                  cpus=os.cpu_count(), command=args.command,
                  environment={k: os.getenv(k) for k in (
                      "GITHUB_SHA", "GITHUB_RUN_ID", "GITHUB_JOB", "ImageVersion", "RUNNER_IMAGE",
                      "SWIFT_BRANCH", "LLVM_BACKEND_PROFILE", "LLVM_OPTIMIZATION_PROFILE",
                      "LLVM_LANGUAGE_SERVICES", "COMPILER_GOAL", "CHECKPOINT_TAG")})
    if platform.system() == "Darwin":
        for name, cmd in {"xcode": ["xcodebuild", "-version"], "sdk": ["xcrun", "--sdk", "iphoneos", "--show-sdk-version"],
                          "memory": ["sysctl", "-n", "hw.memsize"], "cpu": ["sysctl", "-n", "machdep.cpu.brand_string"]}.items():
            report[name] = subprocess.getoutput(" ".join(cmd))
    def free_space():
        try:
            return shutil.disk_usage(root).free
        except OSError:
            report["sample_error"] = True
            return 0
    start_free = free_space()
    low = start_free
    peak = None
    started = time.monotonic()
    proc = subprocess.Popen(args.command)
    # Subtract sampler subprocess CPU from the reaped-child totals.
    sampler = 0
    def cpu():
        usage = resource.getrusage(resource.RUSAGE_CHILDREN)
        return usage.ru_utime + usage.ru_stime
    initial = cpu()
    while proc.poll() is None:
        before = cpu()
        try:
            peak = max(peak or 0, sample(proc.pid))
        except (OSError, ValueError, subprocess.SubprocessError):
            report["sample_error"] = True
        sampler += cpu() - before
        low = min(low, free_space())
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
    elapsed = time.monotonic() - started
    report.update(wall_seconds=elapsed, child_cpu_seconds=max(0, cpu()-initial-sampler),
                  sampled_tree_rss_bytes=peak, exit_code=proc.returncode,
                  sampled_free_space_drop_bytes=start_free-min(low, free_space()))
    for key, folder in (("workspace", root), ("framework", root / "LLVM.xcframework")):
        if folder.exists():
            try:
                size = subprocess.run(["du", "-sk", str(folder)], capture_output=True,
                                      text=True, timeout=60, check=True)
                report[key + "_allocated_bytes"] = int(size.stdout.split()[0])*1024
            except (OSError, subprocess.SubprocessError, ValueError, IndexError):
                report["sample_error"] = True
    try:
        args.report.write_text(json.dumps(report, indent=2) + "\n")
    except OSError as exc:
        print(f"::warning::Cannot save optional build measurements: {exc}")
    try:
        if os.getenv("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
                print(f"Measured command took {elapsed:.1f} s. Exit code {proc.returncode}. "
                      f"Sampled process tree RSS high of {peak} bytes. See {args.report.name} for details.", file=f)
    except OSError as exc:
        print(f"::warning::Cannot append optional measurement summary: {exc}")
    raise SystemExit(proc.returncode if proc.returncode >= 0 else 128-proc.returncode)


if __name__ == "__main__":
    main()
