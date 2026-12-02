#!/usr/bin/env python3
"""Verify reviewed Swift and its paired LLVM revisions, before any compiler work."""
import argparse
import json
from pathlib import Path
import re
import subprocess

LOCK = Path(__file__).with_name("compiler-versions.json")

def require(ok, message):
    if not ok:
        raise ValueError(message)

def entry(tag):
    versions = json.loads(LOCK.read_text())
    require(tag in versions, f"Unreviewed compiler release: {tag}")
    data = versions[tag]
    for name in ("swift", "llvm-project"):
        require(re.fullmatch("[0-9a-f]{40}", data[name]), f"Invalid locked commit: {name}")
    return data

def check(tag, workspace):
    data = entry(tag)
    for name in ("swift", "llvm-project"):
        path = workspace / name
        actual = subprocess.check_output(["git", "-C", str(path), "rev-parse", "HEAD"], text=True).strip()
        require(actual == data[name], f"{name} revision mismatch: expected {data[name]}, got {actual}")
    cmake = (workspace / "llvm-project/cmake/Modules/LLVMVersion.cmake").read_text()
    values = []
    for component in ("MAJOR", "MINOR", "PATCH"):
        matches = re.findall(r"set\(LLVM_VERSION_" + component + r" (\d+)\)", cmake)
        require(len(matches) == 1, "Unexpected LLVM version definition")
        values.append(matches[0])
    require(".".join(values) == data["llvm_version"], "LLVM source version mismatch")
    return data

def stamp(tag, build_dir):
    entry(tag)
    path = build_dir / ".nyxian-swift-release"
    if path.exists():
        require(path.read_text().strip() == tag, "Compiler release changed; use a fresh workspace")
    else:
        require(not any(build_dir.glob("*/CMakeCache.txt")), "Untracked CMake caches; use a fresh workspace")
        build_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(tag + "\n")

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("select", "check", "stamp"))
    p.add_argument("--tag", required=True)
    p.add_argument("--workspace", type=Path)
    p.add_argument("--build-dir", type=Path)
    a = p.parse_args()
    try:
        if a.mode == "select":
            entry(a.tag)
        elif a.mode == "check":
            print(json.dumps(check(a.tag, a.workspace), sort_keys=True))
        else:
            stamp(a.tag, a.build_dir)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as e:
        p.exit(1, f"Compiler revision rejected: {e}\n")

if __name__ == "__main__":
    main()
