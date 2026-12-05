#!/usr/bin/env python3
"""Inventory external Apple SDKs and run host-only target compilation probes."""
import argparse
import hashlib
import json
from pathlib import Path
import plistlib
import re
import struct
import subprocess
import tempfile

# SDK, SDKSettings SupportedTargets key, architecture, Mach-O platform, OS,
# desired minimum deployment version, target environment.
TARGETS = {
    "ios": ("iphoneos", "iphoneos", "arm64", 2, "ios", "16.0", ""),
    "ios-simulator": ("iphonesimulator", "iphonesimulator", "arm64", 7, "ios", "16.0", "-simulator"),
    "macos": ("macosx", "macosx", "arm64", 1, "macos", "13.0", ""),
    "tvos": ("appletvos", "appletvos", "arm64", 3, "tvos", "16.0", ""),
    "tvos-simulator": ("appletvsimulator", "appletvsimulator", "arm64", 8, "tvos", "16.0", "-simulator"),
    "watchos": ("watchos", "watchos", "arm64_32", 4, "watchos", "9.0", ""),
    "watchos-simulator": ("watchsimulator", "watchsimulator", "arm64", 9, "watchos", "9.0", "-simulator"),
    "visionos": ("xros", "xros", "arm64", 11, "xros", "1.0", ""),
    "visionos-simulator": ("xrsimulator", "xrsimulator", "arm64", 12, "xros", "1.0", "-simulator"),
}
CPU = {"arm64": 0x0100000c, "arm64_32": 0x0200000c}
STATUS = "required iOS host SDK probes passed"

def require(ok, message):
    if not ok:
        raise ValueError(message)

def ver(text):
    require(isinstance(text, str) and re.fullmatch(r"\d+(?:\.\d+){0,2}", text), f"Invalid version: {text}")
    n = tuple(int(x) for x in text.split("."))
    return n + (0,) * (3 - len(n))

def run(args):
    result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)
    if result.returncode:
        raise ValueError(f"{args[0]} {' '.join(args[1:4])}: {result.stdout[-6000:]}")
    return result.stdout.strip()

def metadata(path):
    for name in ("SDKSettings.json", "SDKSettings.plist"):
        p = path / name
        if p.is_file():
            raw = p.read_bytes()
            data = json.loads(raw) if name.endswith(".json") else plistlib.loads(raw)
            require(isinstance(data, dict), "SDK settings are not a mapping")
            return data, hashlib.sha256(raw).hexdigest()
    raise ValueError("Missing SDKSettings.json/plist")

def sdk_info(path, target, expected_version=None):
    sdk, key, arch, platform, osname, requested, env = TARGETS[target]
    require(path.is_dir(), f"SDK directory missing: {path}")
    data, digest = metadata(path)
    canonical = data.get("CanonicalName")
    require(isinstance(canonical, str) and re.fullmatch(re.escape(sdk) + r"\d*(?:\.\d+)*", canonical),
            f"Expected {sdk} SDK, got {canonical}")
    sdk_version = data.get("Version")
    ver(sdk_version)
    if expected_version is not None:
        require(ver(sdk_version) == ver(expected_version), "xcrun and SDK metadata versions differ")
    supported = data.get("SupportedTargets", {})
    require(isinstance(supported, dict), "Invalid SupportedTargets")
    entry = supported.get(key)
    require(isinstance(entry, dict), f"Missing supported target metadata: {key}")
    arches = entry.get("Archs", [])
    require(isinstance(arches, list) and arch in arches, f"SDK lacks architecture {arch}")
    minimum = entry.get("MinimumDeploymentTarget")
    maximum = entry.get("MaximumDeploymentTarget") or sdk_version
    if minimum is not None:
        ver(minimum)
    ver(maximum)
    # Preserve the requested floor wherever the SDK supports it; never silently
    # claim compatibility at that floor if the SDK forces a higher target.
    effective = max((x for x in (requested, minimum) if x is not None), key=ver)
    require(ver(effective) <= ver(maximum) and ver(effective) <= ver(sdk_version), "Deployment target exceeds SDK maximum")
    framework = path / "System/Library/Frameworks/Foundation.framework"
    require(framework.is_dir(), "Foundation framework missing")
    require(any((path / "usr/lib" / n).is_file() for n in ("libSystem.tbd", "libSystem.B.tbd", "libSystem.dylib")), "libSystem stub missing")
    return {"sdk": sdk, "canonical_name": canonical, "sdk_version": sdk_version,
            "sdk_settings_sha256": digest, "architecture": arch, "platform_id": platform,
            "requested_deployment": requested, "effective_deployment": effective,
            "deployment_raised": ver(effective) > ver(requested),
            "triple": f"{arch}-apple-{osname}{effective}{env}"}

def check_macho(path, arch, platform, deployment):
    with path.open("rb") as f:
        raw = f.read(28)
        require(len(raw) == 28, "Truncated Mach-O")
        magic, cpu, subtype, kind, ncmd, size, flags = struct.unpack("<7I", raw)
        require(magic in (0xfeedface, 0xfeedfacf) and cpu == CPU[arch] and kind == 2,
                "Unexpected Mach-O executable architecture/type")
        if magic == 0xfeedfacf:
            require(len(f.read(4)) == 4, "Truncated Mach-O reserved field")
        require(size <= path.stat().st_size - f.tell() and ncmd <= size // 8, "Invalid load-command table")
        data = f.read(size)
    offset = 0
    builds = []
    for _ in range(ncmd):
        require(offset + 8 <= len(data), "Truncated Mach-O command")
        cmd, length = struct.unpack_from("<II", data, offset)
        require(length >= 8 and length % 4 == 0 and offset + length <= len(data), "Invalid Mach-O command size")
        if cmd == 0x32:
            require(length >= 24, "Truncated LC_BUILD_VERSION")
            builds.append(struct.unpack_from("<II", data, offset + 8))
        offset += length
    require(offset == len(data) and len(builds) == 1, "Expected exactly one LC_BUILD_VERSION")
    p, minimum = builds[0]
    actual = (minimum >> 16, (minimum >> 8) & 255, minimum & 255)
    require(p == platform and actual == ver(deployment), "Unexpected Mach-O target platform/deployment")

def host_probe(path, target, info):
    sdk, key, arch, platform, osname, requested, env = TARGETS[target]
    triple = info["triple"]
    floor = info["effective_deployment"]
    sources = {
        "c": ("main.c", "#include <stddef.h>\n#include <stdio.h>\nint main(void){return puts(\"SDK probe\")<0;}\n", "clang", []),
        "cxx": ("main.cpp", "#include <vector>\nint main(){std::vector<int> v{1,2}; return v.size()!=2;}\n", "clang++", ["-std=c++17"]),
        "objc": ("main.m", "#import <Foundation/Foundation.h>\nint main(){@autoreleasepool {return [@\"SDK\" length]!=3;}}\n", "clang", ["-fobjc-arc", "-framework", "Foundation"]),
        "objcxx": ("main.mm", "#import <Foundation/Foundation.h>\n#include <vector>\nint main(){@autoreleasepool {std::vector<int> v{1}; return v.size()!=1;}}\n", "clang++", ["-std=c++17", "-fobjc-arc", "-framework", "Foundation"]),
        "swift": ("main.swift", "import Foundation\nprint(Date().timeIntervalSince1970)\n", "swiftc", []),
    }
    results = {}
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        for name, (filename, source, compiler, flags) in sources.items():
            src, out = root / filename, root / (name + "-probe")
            src.write_text(source)
            sdkflag = "-sdk" if compiler == "swiftc" else "-isysroot"
            try:
                run(["xcrun", "--sdk", sdk, compiler, "-target", triple, sdkflag, str(path),
                     str(src), *flags, "-o", str(out)])
                check_macho(out, arch, platform, floor)
                results[name] = {"status": "host compile/link passed", "sha256": hashlib.sha256(out.read_bytes()).hexdigest()}
            except (ValueError, OSError, subprocess.TimeoutExpired, struct.error) as e:
                results[name] = {"status": "failed", "error": str(e)}
    return results

def resources(root):
    # Inventory only: target libraries can come from SDK or separate toolchain
    # resources. Do not assume a file's name establishes its ABI or platform.
    installed = root / "SwiftToolchain-iphoneos"
    clang = installed / "lib/clang"
    swift = installed / "lib/swift"
    require(clang.is_dir() and swift.is_dir(), "Compiler resource directories missing")
    return {"clang_resource_versions": sorted(p.name for p in clang.iterdir() if p.is_dir()),
            "clang_runtime_archives": sorted(p.relative_to(installed).as_posix() for p in clang.rglob("libclang_rt*.a") if p.is_file()),
            "swift_resource_subdirectories": sorted(p.name for p in swift.iterdir() if p.is_dir()),
            "swift_interfaces_by_platform": {p.name: sum(1 for f in p.rglob("*.swiftinterface") if f.is_file()) for p in swift.iterdir() if p.is_dir()},
            "target_runtime_abi": "not certified"}

def discover(target, override=None):
    sdk = TARGETS[target][0]
    if override is not None:
        return override.resolve(), None
    path = Path(run(["xcrun", "--sdk", sdk, "--show-sdk-path"])).resolve()
    version = run(["xcrun", "--sdk", sdk, "--show-sdk-version"])
    return path, version

def audit(root=None, host=True):
    result = {"status": "pending", "targets": {},
              "compiler_resources": resources(root) if root is not None else "not inspected; host-only probe",
              "probe_compiler": "Xcode host tools only", "embedded_compiler": "not tested",
              "sdk_distribution": "external; no SDK files copied", "device_execution": "not tested",
              "ipad_os": "shares iOS SDK and target triple; iPad-specific execution not tested"}
    for name in TARGETS:
        try:
            path, version = discover(name)
            entry = sdk_info(path, name, version)
            entry["probes"] = host_probe(path, name, entry) if host else {}
            entry["status"] = ("host probes passed" if all(x["status"] == "host compile/link passed" for x in entry["probes"].values())
                               else "host probe failure") if host else "metadata checked"
        except (OSError, ValueError, subprocess.TimeoutExpired, struct.error) as e:
            entry = {"status": "unavailable or invalid SDK", "error": str(e)}
        result["targets"][name] = entry
    ios = result["targets"]["ios"]
    result["status"] = STATUS if ios["status"] == "host probes passed" and not ios["deployment_raised"] else "required iOS host SDK probes failed"
    return result

def selftest():
    def reject(fn):
        try:
            fn()
        except (ValueError, OSError, struct.error):
            return
        raise AssertionError("Expected validation failure")
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        sdk = root / "iPhoneOS.sdk"
        (sdk / "System/Library/Frameworks/Foundation.framework").mkdir(parents=True)
        (sdk / "usr/lib").mkdir(parents=True)
        (sdk / "usr/lib/libSystem.tbd").write_text("fixture")
        settings = {"CanonicalName":"iphoneos27.2","Version":"27.2","SupportedTargets":
                    {"iphoneos":{"Archs":["arm64"],"MinimumDeploymentTarget":"15.0","MaximumDeploymentTarget":"27.2"}}}
        p = sdk / "SDKSettings.json"
        p.write_text(json.dumps(settings))
        info = sdk_info(sdk, "ios", "27.2.0")
        assert info["triple"] == "arm64-apple-ios16.0" and not info["deployment_raised"]
        reject(lambda: sdk_info(sdk, "ios-simulator"))
        reject(lambda: sdk_info(sdk, "ios", "27.1"))
        settings["SupportedTargets"]["iphoneos"]["MinimumDeploymentTarget"] = "17.0"
        p.write_text(json.dumps(settings))
        assert sdk_info(sdk, "ios")["deployment_raised"]
        settings["SupportedTargets"]["iphoneos"]["Archs"] = ["x86_64"]
        p.write_text(json.dumps(settings))
        reject(lambda: sdk_info(sdk, "ios"))
        p.unlink()
        (sdk / "SDKSettings.plist").write_bytes(plistlib.dumps({"CanonicalName":"watchos27.2","Version":"27.2",
             "SupportedTargets":{"watchos":{"Archs":["arm64_32"],"MinimumDeploymentTarget":"9.0"}}}))
        assert sdk_info(sdk, "watchos")["triple"] == "arm64_32-apple-watchos9.0"
        exe = root / "probe"
        for arch, platform, deployment, magic in (("arm64",2,"16.0",0xfeedfacf),("arm64_32",4,"9.0",0xfeedface)):
            n = ver(deployment)[0] << 16
            cmd = struct.pack("<6I",0x32,24,platform,n,n,0)
            header = struct.pack("<7I",magic,CPU[arch],0,2,1,len(cmd),0)
            exe.write_bytes(header + (b"\0"*4 if magic == 0xfeedfacf else b"") + cmd)
            check_macho(exe, arch, platform, deployment)
            reject(lambda: check_macho(exe, arch, 7, deployment))
            reject(lambda: check_macho(exe, arch, platform, "18.0"))
        install = root / "SwiftToolchain-iphoneos"
        (install / "lib/clang/21/lib/darwin").mkdir(parents=True)
        (install / "lib/clang/21/lib/darwin/libclang_rt.ios.a").write_bytes(b"fixture")
        (install / "lib/swift/iphoneos").mkdir(parents=True)
        (install / "lib/swift/iphoneos/Swift.swiftinterface").write_text("fixture")
        assert resources(root)["swift_interfaces_by_platform"]["iphoneos"] == 1
        assert len(resources(root)["clang_runtime_archives"]) == 1
    print("SDK metadata, target, Mach-O and resource fixtures passed; no SDK/compiler required.")

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("test","inspect","probe","verify"))
    p.add_argument("--root", type=Path)
    p.add_argument("--report", type=Path)
    p.add_argument("--target", choices=tuple(TARGETS), default="ios")
    p.add_argument("--sdk", type=Path)
    a = p.parse_args()
    try:
        if a.mode == "test":
            selftest()
        elif a.mode == "inspect":
            path, version = discover(a.target, a.sdk)
            print(json.dumps(sdk_info(path, a.target, version), indent=2))
        elif a.mode == "probe":
            result = audit()
            output = json.dumps(result, indent=2) + "\n"
            if a.report is not None:
                a.report.write_text(output)
            else:
                print(output, end="")
            require(result["status"] == STATUS, "Required iOS host SDK probe failed")
        else:
            require(a.root is not None and a.report is not None, "verify requires --root and --report")
            data = json.loads(a.report.read_text())
            result = audit(a.root.resolve())
            data["sdk_platforms"] = result
            a.report.write_text(json.dumps(data, indent=2) + "\n")
            require(result["status"] == STATUS, "Required iOS SDK probe failed; inspect report")
            print("Required host iOS SDK probes passed. Other targets and embedded execution are reported separately.")
    except (ValueError, OSError, KeyError, struct.error, subprocess.TimeoutExpired) as e:
        p.exit(1, f"SDK validation failed: {e}\n")

if __name__ == "__main__":
    main()
