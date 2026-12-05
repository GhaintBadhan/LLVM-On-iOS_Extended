#!/usr/bin/env python3
"""Keep code-generation backend selection explicit and checkpoint-compatible."""
import argparse
import importlib.util
import json
from pathlib import Path
import re

BASELINE = "X86;ARM;AArch64;PowerPC;SystemZ;Mips;RISCV;WebAssembly;AVR;BPF"
PROFILES = {"baseline": BASELINE, "apple-arm64": "AArch64"}
HOSTS = ("llvm-macosx-arm64", "llvm-iphoneos-arm64")
OPTIMIZATIONS = ("release", "thinlto")
LTO_CACHES = {**{name: "LLVM_ENABLE_LTO" for name in HOSTS},
              "swift-macosx-arm64": "SWIFT_TOOLS_ENABLE_LTO",
              "swift-iphoneos-arm64": "SWIFT_TOOLS_ENABLE_LTO"}

def select_optimization(source, profile):
    require(profile in OPTIMIZATIONS, "Unknown compiler optimization profile")
    require(not re.search(r"^\s*(?:lto|llvm-max-parallel-lto-link-jobs|swift-tools-max-parallel-lto-link-jobs|.*(?:LLVM_ENABLE_LTO|SWIFT_TOOLS_ENABLE_LTO))\s*[:=]", source, re.M),
            "Preset already sets LTO; review before building")
    if profile == "release":
        return source
    anchor = "host-target=macosx-arm64"
    require(source.count(anchor) == 1, "Unexpected preset layout")
    # These are upstream Swift 6.4 driver options, not raw compiler flags.
    # Bound concurrent link jobs for the small hosted runner.
    return source.replace(anchor, "lto=thin\nllvm-max-parallel-lto-link-jobs=1\nswift-tools-max-parallel-lto-link-jobs=1\n" + anchor, 1)

def optimization_inventory(build_dir, profile):
    require(profile in OPTIMIZATIONS, "Unknown compiler optimization profile")
    preset = (build_dir / ".nyxian-backend-preset.ini").read_text()
    lto = re.findall(r"^lto=(.*)$", preset, re.M)
    require(lto == (["thin"] if profile == "thinlto" else []), "Effective LTO preset mismatch")
    result = {}
    for host, key in LTO_CACHES.items():
        path = build_dir / host / "CMakeCache.txt"
        require(path.is_file(), f"Missing compiler CMake cache: {host}")
        values = re.findall(r"^" + key + r":[^=\n]+=(.*)$", path.read_text(), re.M)
        require(len(values) == 1, f"Missing/ambiguous compiler LTO setting: {host}")
        value = values[0].strip().lower()
        require(value == "thin" if profile == "thinlto" else value in ("", "off", "false", "0", "none", "no"),
                f"Unexpected compiler LTO setting: {host}: {value}")
        result[host] = value
    return result

def require(ok, message):
    if not ok:
        raise ValueError(message)

def select_preset(source, profile):
    require(profile in PROFILES, "Unknown backend profile")
    require(not re.search(r"^\s*(?:llvm-targets-to-build|.*LLVM_TARGETS_TO_BUILD)\s*[:=]", source, re.M),
            "Preset already sets LLVM targets; review before building")
    anchor = "host-target=macosx-arm64"
    require(source.count(anchor) == 1, "Unexpected preset layout")
    # Explicit option supported by the pinned Swift 6.4 driver. No CMake override.
    return source.replace(anchor, "llvm-targets-to-build=" + PROFILES[profile] + "\n" + anchor, 1)

def configure(build_dir, source, profile, language_profile="off", optimization_profile="release"):
    require(profile in PROFILES, "Unknown backend profile")
    stamp = build_dir / ".nyxian-backend-profile"
    generated = build_dir / ".nyxian-backend-preset.ini"
    spec = importlib.util.spec_from_file_location("services", Path(__file__).with_name("language-services.py"))
    services = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(services)
    expected = select_optimization(services.configure(select_preset(source, profile), language_profile), optimization_profile)
    if stamp.exists():
        require(stamp.read_text().strip() == profile, "Backend profile changed; use a fresh workspace")
        require(generated.is_file() and generated.read_text() == expected, "Generated preset changed; use a fresh workspace")
    else:
        require(not any((build_dir / name / "CMakeCache.txt").exists() for name in HOSTS),
                "Untracked LLVM build cache; use a fresh workspace")
        build_dir.mkdir(parents=True, exist_ok=True)
        generated.write_text(expected)
        stamp.write_text(profile + "\n")
    return generated.resolve()

def inventory(build_dir, profile):
    require(profile in PROFILES, "Unknown backend profile")
    require((build_dir / ".nyxian-backend-profile").read_text().strip() == profile,
            "Backend stamp mismatch")
    result = {}
    expected = set(PROFILES[profile].split(";"))
    for host in HOSTS:
        path = build_dir / host / "CMakeCache.txt"
        text = path.read_text()
        matches = re.findall(r"^LLVM_TARGETS_TO_BUILD:[^=\n]+=(.*)$", text, re.M)
        require(len(matches) == 1, f"Missing/ambiguous LLVM target list: {host}")
        targets = matches[0].strip().split(";")
        require(len(targets) == len(set(targets)) and set(targets) == expected,
                f"Unexpected configured backends for {host}: {targets}")
        result[host] = targets
    return result

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("configure", "inventory"))
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--profile", choices=tuple(PROFILES), required=True)
    parser.add_argument("--language-profile", choices=("off", "sourcekit", "clangd", "both"), default="off")
    parser.add_argument("--optimization-profile", choices=OPTIMIZATIONS, default="release")
    parser.add_argument("--preset", type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    try:
        if args.mode == "configure":
            print(configure(args.build_dir, args.preset.read_text(), args.profile, args.language_profile, args.optimization_profile))
        else:
            targets = inventory(args.build_dir, args.profile)
            report = json.loads(args.report.read_text())
            report["backend_profile"] = args.profile
            report["configured_llvm_backends"] = targets
            report["compiler_optimization_profile"] = args.optimization_profile
            report["compiler_lto_caches"] = optimization_inventory(args.build_dir, args.optimization_profile)
            report["compiler_performance"] = "not benchmarked on device"
            report["backend_verification"] = "CMake configuration checked; device code generation not tested"
            args.report.write_text(json.dumps(report, indent=2) + "\n")
            print(json.dumps(targets))
    except (OSError, ValueError, TypeError, KeyError) as error:
        parser.exit(1, f"Backend profile rejected: {error}\n")

if __name__ == "__main__":
    main()
