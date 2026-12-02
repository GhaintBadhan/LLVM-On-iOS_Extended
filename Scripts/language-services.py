#!/usr/bin/env python3
"""Experimental, independently selectable language-service build profiles."""
import argparse
import importlib.util
import json
from pathlib import Path
import subprocess

PROFILES = ("off", "sourcekit", "clangd", "both")

def require(ok, message):
    if not ok:
        raise ValueError(message)

def replace_once(text, old, new):
    require(text.count(old) == 1, f"Unexpected preset anchor: {old}")
    return text.replace(old, new, 1)

def configure(source, profile):
    require(profile in PROFILES, "Unknown language service profile")
    if profile in ("sourcekit", "both"):
        source = replace_once(source, "-DSWIFT_BUILD_SOURCEKIT:BOOL=FALSE",
                              "-DSWIFT_BUILD_SOURCEKIT:BOOL=TRUE\n    -DSWIFT_ENABLE_DISPATCH:BOOL=TRUE")
    if profile in ("clangd", "both"):
        source = replace_once(source, "-DCLANG_ENABLE_CLANGD:BOOL=OFF",
                              "-DCLANG_ENABLE_CLANGD:BOOL=ON\n    -DCLANGD_BUILD_XPC:BOOL=OFF\n    -DCLANGD_ENABLE_REMOTE:BOOL=OFF")
        source = replace_once(source, "skip-build-clang-tools-extra\n", "")
        source = replace_once(source, ";clang-features-file;lld\n", ";clang-features-file;lld;clangd\n")
    return source

def unique_sourcekit(root):
    paths = {p.resolve() for p in root.rglob("sourcekitdInProc")
             if p.is_file() and p.parent.name == "sourcekitdInProc.framework"}
    paths |= {p.resolve() for p in root.rglob("libsourcekitdInProc.dylib") if p.is_file()}
    require(len(paths) == 1, f"Expected one device SourceKit binary, found {len(paths)}")
    return next(iter(paths))

def inventory(build_dir, profile):
    require(profile in PROFILES, "Unknown language service profile")
    if profile == "off":
        return {}
    spec = importlib.util.spec_from_file_location("verify", Path(__file__).with_name("verify-toolchain.py"))
    v = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(v)
    output = {}
    if profile in ("sourcekit", "both"):
        path = unique_sourcekit(build_dir / "swift-iphoneos-arm64")
        v.check_binary(path, v.MH_DYLIB)
        symbols = set(subprocess.check_output(["xcrun", "nm", "-gUj", str(path)], text=True).splitlines())
        require({"_sourcekitd_initialize", "_sourcekitd_send_request_sync"} <= symbols,
                "SourceKit public API symbols missing")
        output["sourcekit"] = {"path": str(path.relative_to(build_dir.resolve())),
                               "sha256": v.hash_file(path), "load_commands": v.dependencies(path)}
    if profile in ("clangd", "both"):
        path = build_dir / "llvm-iphoneos-arm64/bin/clangd"
        v.check_binary(path, v.MH_EXECUTE)
        output["clangd"] = {"path": str(path.relative_to(build_dir)), "sha256": v.hash_file(path),
                            "load_commands": v.dependencies(path)}
    return output

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--build-dir", type=Path, required=True)
    p.add_argument("--profile", choices=PROFILES, required=True)
    p.add_argument("--report", type=Path, required=True)
    a = p.parse_args()
    try:
        data = json.loads(a.report.read_text())
        data["language_service_profile"] = a.profile
        data["language_service_build_inventory"] = inventory(a.build_dir.resolve(), a.profile)
        data["language_services_device_test"] = "not tested"
        data["language_services_packaging"] = "not certified"
        a.report.write_text(json.dumps(data, indent=2) + "\n")
    except (ValueError, OSError, KeyError, subprocess.CalledProcessError) as e:
        p.exit(1, f"Language service verification failed: {e}\n")

if __name__ == "__main__":
    main()
