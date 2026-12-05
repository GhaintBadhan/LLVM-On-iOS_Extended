#!/usr/bin/env python3
"""Create and verify a versioned compiler release manifest."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

TAG = re.compile(r"toolchain-[0-9a-f]{12}-[0-9]+-[0-9]+")
SHA = re.compile(r"[0-9a-f]{64}")
COMMIT = re.compile(r"[0-9a-f]{40}")
PART = re.compile(r"toolchain\.tar\.gz\.part-[a-z]{3}")
REPORT_STATUS = "static checks and host CMark compile/link passed"

def require(ok, message):
    if not ok:
        raise ValueError(message)

def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

def run(*args):
    return subprocess.check_output(args, text=True).strip()

def record(path):
    require(path.is_file() and not path.is_symlink(), f"Missing/nonregular asset: {path}")
    return {"name": path.name, "size": path.stat().st_size, "sha256": digest(path)}

def parts(directory):
    result = sorted(directory.glob("toolchain.tar.gz.part-*"))
    require(result and len(result) <= 1000, "Missing or excessive archive parts")
    for i, path in enumerate(result):
        expected = "".join(chr(97 + (i // div) % 26) for div in (676, 26, 1))
        require(path.name == "toolchain.tar.gz.part-" + expected, "Noncontiguous archive parts")
    return result

def create(directory, root, tag, commit, repository, profile):
    require(TAG.fullmatch(tag) and COMMIT.fullmatch(commit), "Invalid tag or commit")
    require(tag.startswith("toolchain-" + commit[:12] + "-"), "Tag/commit mismatch")
    require(profile in ("true", "false"), "Invalid runtime profile")
    report = json.loads((directory / "verification-report.json").read_text())
    require(report["status"] == REPORT_STATUS, "Required artifact verification not passed")
    require(report["device_execution"] == "not tested" and report["full_nyxian_abi"] == "not tested",
            "Unexpected verification claims")
    require(report.get("runtime_dependencies", {}).get("status") == "static package dependency audit passed",
            "Missing or failed runtime dependency audit")
    require(report["runtime_dependencies"].get("device_dependency_closure") == "not certified",
            "Unexpected runtime certification")
    require(report.get("sdk_platforms", {}).get("status") == "required iOS host SDK probes passed",
            "Missing or failed SDK/platform audit")
    require(report["sdk_platforms"].get("embedded_compiler") == "not tested", "Unexpected embedded compiler claim")
    require(report.get("swiftpm_compatibility", {}).get("status") == "host local package fixture passed",
            "Missing or failed host SwiftPM compatibility probe")
    require(report["swiftpm_compatibility"].get("native_swiftpm") == "not tested", "Unexpected native SwiftPM claim")
    backend_profile = os.environ.get("LLVM_BACKEND_PROFILE", "baseline")
    require(backend_profile in ("baseline", "apple-arm64") and report.get("backend_profile") == backend_profile,
            "Backend verification profile mismatch")
    require(set(report.get("configured_llvm_backends", {})) == {"llvm-macosx-arm64", "llvm-iphoneos-arm64"},
            "Missing backend configuration inventory")
    optimization_profile = os.environ.get("LLVM_OPTIMIZATION_PROFILE", "release")
    require(optimization_profile in ("release", "thinlto") and report.get("compiler_optimization_profile") == optimization_profile,
            "Compiler optimization verification profile mismatch")
    require(set(report.get("compiler_lto_caches", {})) == {"llvm-macosx-arm64", "llvm-iphoneos-arm64", "swift-macosx-arm64", "swift-iphoneos-arm64"},
            "Missing compiler LTO configuration inventory")
    require(report.get("compiler_performance") == "not benchmarked on device", "Unexpected performance claim")
    language_profile = os.environ.get("LLVM_LANGUAGE_SERVICES", "off")
    require(language_profile in ("off", "sourcekit", "clangd", "both") and report.get("language_service_profile") == language_profile,
            "Language service verification profile mismatch")
    swift_tag = os.environ.get("SWIFT_BRANCH", "swift-6.4.0-RELEASE")
    versions = json.loads((root / "Scripts/compiler-versions.json").read_text())
    require(swift_tag in versions, "Unreviewed Swift release")
    version = versions[swift_tag]
    require((root / "build/LLVMClangSwift_iphoneos/.nyxian-swift-release").read_text().strip() == swift_tag,
            "Compiler release stamp mismatch")
    sources = {}
    for path in sorted(root.iterdir()):
        if path.is_dir() and (path / ".git").exists():
            sources[path.name] = {
                "commit": run("git", "-C", str(path), "rev-parse", "HEAD"),
                "tracked_diff_sha256": hashlib.sha256(subprocess.check_output(
                    ["git", "-C", str(path), "diff", "--binary", "HEAD"])).hexdigest(),
            }
    require({"swift", "llvm-project"} <= sources.keys(), "Missing compiler source provenance")
    for item in sources.values():
        require(COMMIT.fullmatch(item["commit"]), "Invalid source commit")
    for name in ("swift", "llvm-project"):
        require(sources[name]["commit"] == version[name], "Locked compiler revision mismatch: " + name)
    config = {name: digest(root / name) for name in
              ("Makefile", "Scripts/swift-ios-toolchain-presets.ini",
               "Scripts/build-swift-toolchain.sh", "Scripts/apply-compiler-fixes.py", "Scripts/backend-profile.py", "Scripts/compiler-version.py", "Scripts/compiler-versions.json", "Scripts/language-services.py", "Scripts/complete-toolchain.py", "Scripts/runtime-dependencies.py", "Scripts/sdk-platforms.py", "Scripts/swiftpm-compatibility.py")}
    metadata = {
        "schema": 1, "tag": tag, "repository": repository, "commit": commit,
        "kind": "completed-toolchain-candidate", "production_approved": False,
        "swift_source_tag": swift_tag, "llvm_source_version": version["llvm_version"], "host_platform": "iphoneos",
        "architecture": "arm64", "compiler_deployment_floor": "17.0",
        "modern_runtime_targets": profile == "true",
        "backend_profile": backend_profile,
        "compiler_optimization_profile": optimization_profile,
        "compiler_lto_caches": report["compiler_lto_caches"],
        "compiler_performance": report["compiler_performance"],
        "language_service_profile": language_profile,
        "language_services_device_test": "not tested",
        "language_services_packaging": "not certified",
        "configured_llvm_backends": report["configured_llvm_backends"],
        "effective_preset_sha256": digest(root / "build/LLVMClangSwift_iphoneos/.nyxian-backend-preset.ini"),
        "build_environment": {
            "xcode": run("xcodebuild", "-version"),
            "iphoneos_sdk": run("xcrun", "--sdk", "iphoneos", "--show-sdk-version"),
            "iphoneos_sdk_build": run("xcrun", "--sdk", "iphoneos", "--show-sdk-build-version"),
            "macos_sdk": run("xcrun", "--sdk", "macosx", "--show-sdk-version"),
            "macos_sdk_build": run("xcrun", "--sdk", "macosx", "--show-sdk-build-version"),
            "macos": run("sw_vers", "-productVersion"),
            "runner_image": os.environ.get("ImageOS", ""),
            "runner_image_version": os.environ.get("ImageVersion", ""),
            "cmake": run("cmake", "--version"), "ninja": run("ninja", "--version"),
        },
        "sources": sources, "config_sha256": config,
        "swiftpm_host_probe": report["swiftpm_compatibility"]["status"],
        "native_swiftpm": "not tested",
        "sdk_platform_audit": report["sdk_platforms"]["status"],
        "sdk_platform_results": {name: item["status"] for name, item in report["sdk_platforms"]["targets"].items()},
        "runtime_dependency_audit": report["runtime_dependencies"]["status"],
        "device_dependency_closure": "not certified",
        "verification": report["status"],
        "device_execution": "not tested", "full_nyxian_abi": "not tested",
        "assets": [record(directory / "verification-report.json")] + [record(p) for p in parts(directory)],
    }
    (directory / "manifest.json").write_text(json.dumps(metadata, sort_keys=True, indent=2) + "\n")

def inspect(directory, expected_sha, tag, repository, commit):
    path = directory / "manifest.json"
    require(SHA.fullmatch(expected_sha) and digest(path) == expected_sha, "Pinned manifest digest mismatch")
    data = json.loads(path.read_text())
    require(data["schema"] == 1 and data["kind"] == "completed-toolchain-candidate", "Wrong release format")
    require(TAG.fullmatch(tag) and data["tag"] == tag, "Release tag mismatch")
    require(data["repository"] == repository, "Repository mismatch")
    require(COMMIT.fullmatch(commit) and data["commit"] == commit and tag.startswith("toolchain-" + commit[:12] + "-"),
            "Compiler source revision mismatch")
    require(data["host_platform"] == "iphoneos" and data["architecture"] == "arm64", "Wrong toolchain target")
    require(data["verification"] == REPORT_STATUS and data["production_approved"] is False,
            "Unexpected verification state")
    names = [a["name"] for a in data["assets"]]
    require(len(names) == len(set(names)) and names.count("verification-report.json") == 1, "Duplicate/missing asset")
    names = sorted(n for n in names if n != "verification-report.json")
    require(0 < len(names) <= 1000, "Missing or excessive parts")
    for i, name in enumerate(names):
        suffix = "".join(chr(97 + (i // div) % 26) for div in (676, 26, 1))
        require(PART.fullmatch(name) and name == "toolchain.tar.gz.part-" + suffix, "Unexpected part name")
    for a in data["assets"]:
        require(isinstance(a["size"], int) and a["size"] > 0 and SHA.fullmatch(a["sha256"]), "Invalid asset record")
    return data

def verify(directory, expected_sha, tag, repository, commit):
    data = inspect(directory, expected_sha, tag, repository, commit)
    for asset in data["assets"]:
        require(record(directory / asset["name"]) == asset, f"Asset integrity mismatch: {asset['name']}")
    report = json.loads((directory / "verification-report.json").read_text())
    require(report["status"] == REPORT_STATUS, "Verification report mismatch")
    require(report["device_execution"] == "not tested" and report["full_nyxian_abi"] == "not tested",
            "Unexpected verification claims")
    print("Pinned release manifest and every asset verified.")

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("create", "inspect", "verify"))
    p.add_argument("--directory", type=Path, required=True)
    p.add_argument("--root", type=Path)
    p.add_argument("--tag", required=True)
    p.add_argument("--commit", required=True)
    p.add_argument("--repository", required=True)
    p.add_argument("--profile", default="false")
    p.add_argument("--manifest-sha256", default="")
    a = p.parse_args()
    try:
        if a.mode == "create":
            create(a.directory, a.root, a.tag, a.commit, a.repository, a.profile)
        elif a.mode == "inspect":
            for item in inspect(a.directory, a.manifest_sha256, a.tag, a.repository, a.commit)["assets"]:
                print(item["name"])
        else:
            verify(a.directory, a.manifest_sha256, a.tag, a.repository, a.commit)
    except (ValueError, OSError, KeyError, TypeError, subprocess.CalledProcessError) as e:
        p.exit(1, f"Release verification failed: {e}\n")

if __name__ == "__main__":
    main()
