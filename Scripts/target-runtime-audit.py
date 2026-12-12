#!/usr/bin/env python3
"""Stage matching device runtime outputs; do not bundle Apple SDKs or host binaries."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import zipfile

REQUIRED = {
    "libclang_rt.ios.a",
    "libclang_rt.profile_ios.a",
    "libclang_rt.asan_ios_dynamic.dylib",
    "libclang_rt.ubsan_ios_dynamic.dylib",
}
PATTERN = re.compile(r"libclang_rt\.(?:ios|[a-zA-Z0-9_]+_ios(?:_dynamic)?)\.(?:a|dylib)")
PREFIX = "SwiftToolchain/usr/"

def require(ok, message):
    if not ok:
        raise ValueError(message)

def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def resource_dir(root):
    versions = sorted({p.parent.parent for p in (root / "lib/clang").glob("*/include/stddef.h") if p.is_file()})
    require(len(versions) == 1, "Expected exactly one Clang resource directory")
    return versions[0]

def inventory(directory):
    files = {p.name: p for p in directory.iterdir()
             if p.is_file() and PATTERN.fullmatch(p.name)
             and not p.name.startswith("libclang_rt.cc_kext")}
    require(REQUIRED <= files.keys(), "Missing required device runtimes: " + ", ".join(sorted(REQUIRED-files.keys())))
    return files

def validate_metadata(text):
    platforms = re.findall(r"(?m)^\s*platform\s+(\S+)\s*$", text)
    legacy = re.findall(r"(?m)^\s*cmd\s+(LC_VERSION_MIN_\S+)\s*$", text)
    require(platforms or legacy, "No platform metadata in runtime")
    require(all(p.upper() in {"2", "IOS", "IPHONEOS"} for p in platforms),
            "Non-iOS platform metadata: " + repr(platforms))
    require(all(p == "LC_VERSION_MIN_IPHONEOS" for p in legacy),
            "Non-iOS legacy platform metadata: " + repr(legacy))

def validate_file(path):
    require(path.is_file() and not path.is_symlink(), "Missing or symlinked runtime: " + str(path))
    archs = subprocess.check_output(["xcrun", "lipo", "-archs", str(path)], text=True).split()
    require("arm64" in archs, "ARM64 device slice missing: " + str(path))
    require(set(archs) <= {"arm64", "arm64e"}, "Unexpected runtime architecture: " + str(archs))
    for arch in archs:
        meta = subprocess.check_output(["xcrun", "otool", "-arch", arch, "-l", str(path)], text=True)
        validate_metadata(meta)
    return {"architectures": archs, "sha256": digest(path), "bytes": path.stat().st_size}

def stage(root, build):
    resource = resource_dir(root)
    source = build / "llvm-macosx-arm64/lib/clang" / resource.name / "lib/darwin"
    dest = resource / "lib/darwin"
    files = inventory(source)
    dest.mkdir(parents=True, exist_ok=True)
    for name, path in sorted(files.items()):
        record = validate_file(path)
        output = dest / name
        require(not output.is_symlink(), "Refusing to overwrite a runtime symlink")
        shutil.copy2(path, output)
        require(digest(output) == record["sha256"], "Runtime staging digest mismatch")
        print("Staged target runtime:", name, flush=True)

def link_probes(root, build):
    """Use the matching macOS-host Clang and explicit candidate resource tree.
    This tests native iOS linking only; the emitted executables are not run.
    """
    resource = resource_dir(root)
    clang = build / "llvm-macosx-arm64/bin/clang"
    require(clang.is_file(), "Matching host Clang missing")
    sdk = subprocess.check_output(["xcrun", "--sdk", "iphoneos", "--show-sdk-path"], text=True).strip()
    ld = subprocess.check_output(["xcrun", "--sdk", "iphoneos", "--find", "ld"], text=True).strip()
    probes = {}
    cases = [
        ("builtins", ["-O0"], "libclang_rt.ios.a",
         "extern __int128 __muloti4(__int128,__int128,int*);\nvolatile __int128 a=6,b=7;\nint main(void){int ov=0;return __muloti4(a,b,&ov)!=42||ov;}\n"),
        ("coverage", ["-O0","-fprofile-instr-generate","-fcoverage-mapping"], "libclang_rt.profile_ios.a",
         "volatile int a=2;\nint main(void){return a==2?0:1;}\n"),
        ("address_sanitizer", ["-O0","-fsanitize=address"], "libclang_rt.asan_ios_dynamic.dylib",
         "volatile int testIndex=1;\nint main(void){volatile int a[3]={1,2,3};return a[testIndex]!=2;}\n"),
        ("undefined_behavior_sanitizer", ["-O0","-fsanitize=undefined"], "libclang_rt.ubsan_ios_dynamic.dylib",
         "volatile int a=40,b=2;\nint main(void){return a+b!=42;}\n"),
    ]
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        for name, flags, library, source in cases:
            src, out, linkmap = work / (name+".c"), work / name, work / (name+".map")
            src.write_text(source)
            cmd = [str(clang), "-target", "arm64-apple-ios17.0", "-isysroot", sdk,
                   "-resource-dir", str(resource), "-fuse-ld="+ld, "-Wl,-map,"+str(linkmap),
                   *flags, str(src)]
            if name == "builtins":
                cmd.append(str(resource / "lib/darwin" / library))
            cmd.extend(["-o", str(out)])
            subprocess.run(cmd, check=True)
            platform = subprocess.check_output(["xcrun","vtool","-show-build",str(out)], text=True)
            validate_metadata(platform)
            dependencies = subprocess.check_output(["xcrun","otool","-L",str(out)], text=True)
            if library.endswith(".a"):
                require(str(resource / "lib/darwin" / library) in linkmap.read_text(),
                        "Candidate archive not used by linker: " + library)
            else:
                require(library in dependencies, "Expected runtime dependency missing: " + library)
                # Confirm Clang selected this package's runtime, rather than Xcode's.
                trace = subprocess.check_output(cmd + ["-###"], stderr=subprocess.STDOUT, text=True)
                require(str(resource / "lib/darwin" / library) in trace,
                        "Compiler did not select candidate runtime: " + library)
            probes[name] = {"status": "host compile/link passed", "runtime": library,
                            "flags": flags, "device_execution": "not tested"}
            print("Matching compiler host link probe passed:", name, flush=True)
    return probes

SWIFT_COMPAT = (
    "libswiftCompatibility50.a", "libswiftCompatibility51.a", "libswiftCompatibility56.a",
    "libswiftCompatibilityConcurrency.a", "libswiftCompatibilityDynamicReplacements.a",
    "libswiftCompatibilityPacks.a",
)

def swift_resources(root, archive):
    swift = root / "lib/swift"
    paths = [(swift / "iphoneos" / arch / name, arch)
             for arch in ("arm64", "arm64e") for name in SWIFT_COMPAT]
    paths += [(swift / "iphoneos" / name, "arm64") for name in SWIFT_COMPAT]
    records = {}
    with zipfile.ZipFile(archive) as z:
        for path, arch in paths:
            require(path.is_file() and not path.is_symlink(), "Missing Swift compatibility archive: " + str(path))
            subprocess.run(["xcrun", "lipo", "-verify_arch", arch, str(path)], check=True)
            rel = path.relative_to(root).as_posix()
            pin = digest(path)
            with z.open(PREFIX + rel) as f:
                require(hashlib.file_digest(f, "sha256").hexdigest() == pin, "Swift resource ZIP mismatch: " + rel)
            records[rel] = {"sha256": pin, "required_architecture": arch}
        for rel in ("shims/module.modulemap", "module.modulemap", "swiftToCxx/_SwiftCxxInteroperability.h",
                    "swiftToCxx/_SwiftStdlibCxxOverlay.h", "iphoneos/libcxxshim.modulemap",
                    "iphoneos/layouts-arm64.yaml", "iphoneos/layouts-arm64e.yaml"):
            path = swift / rel
            require(path.is_file() and path.stat().st_size > 0, "Missing Swift resource: " + rel)
            relative = path.relative_to(root).as_posix()
            pin = digest(path)
            with z.open(PREFIX + relative) as f:
                require(hashlib.file_digest(f, "sha256").hexdigest() == pin, "Swift resource ZIP mismatch: " + rel)
            records[relative] = {"sha256": pin}
    return records

def verify(root, archive):
    resource = resource_dir(root)
    files = inventory(resource / "lib/darwin")
    records = {}
    with zipfile.ZipFile(archive) as z:
        names = z.namelist()
        require(len(names) == len(set(names)), "Duplicate packaged paths")
        packaged = {n.rsplit("/",1)[-1] for n in names
                    if n.startswith(PREFIX + (resource / "lib/darwin").relative_to(root).as_posix() + "/")
                    and PATTERN.fullmatch(n.rsplit("/",1)[-1])
                    and not n.rsplit("/",1)[-1].startswith("libclang_rt.cc_kext")}
        require(packaged == set(files), "Packaged target runtime set differs from staged files")
        for name, path in sorted(files.items()):
            info = validate_file(path)
            entry = PREFIX + path.relative_to(root).as_posix()
            with z.open(entry) as f:
                require(hashlib.file_digest(f, "sha256").hexdigest() == info["sha256"], "Runtime ZIP mismatch: " + name)
            records[name] = info
    swift = root / "lib/swift"
    return {"status": "required device runtime files packaged and platform metadata checked",
            "files": records, "swift_compatibility_and_interop_resources": swift_resources(root, archive),
            "swift_resource_subdirectories": sorted(p.name for p in swift.iterdir() if p.is_dir()),
            "swift_target_interfaces": {p.name: sum(1 for _ in p.rglob("*.swiftinterface")) for p in swift.iterdir() if p.is_dir()},
            "swift_stdlib_rebuild": "not requested; system Swift runtime and external SDK compatibility remain separate",
            "target_runtime_link_and_execution": "requires dedicated compiler/link/device tests",
            "tsan_device_support": "not certified even if a runtime file exists",
            "other_platforms": "not certified by this iPhoneOS runtime gate"}

def selftest():
    def reject(fn):
        try:
            fn()
        except ValueError:
            return
        raise AssertionError("Expected rejection")
    validate_metadata(" platform IOS\n platform 2\n")
    validate_metadata(" cmd LC_VERSION_MIN_IPHONEOS\n")
    reject(lambda: validate_metadata(" platform IOSSIMULATOR\n"))
    reject(lambda: validate_metadata(" platform 7\n"))
    reject(lambda: validate_metadata(" cmd LC_VERSION_MIN_MACOSX\n"))
    reject(lambda: validate_metadata(""))
    with tempfile.TemporaryDirectory() as td:
        directory = Path(td)
        for name in REQUIRED:
            (directory / name).write_bytes(b"fixture")
        for name in ("libclang_rt.osx.a", "libclang_rt.iossim.a", "libclang_rt.asan_iossim_dynamic.dylib", "libclang_rt.cc_kext_ios.a"):
            (directory / name).write_bytes(b"fixture")
        assert set(inventory(directory)) == REQUIRED
        (directory / "libclang_rt.profile_ios.a").unlink()
        reject(lambda: inventory(directory))
    print("Runtime selection and platform rejection fixtures passed; no compiler executed.")

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("stage","verify","test"))
    p.add_argument("--root", type=Path)
    p.add_argument("--build-dir", type=Path)
    p.add_argument("--archive", type=Path)
    p.add_argument("--report", type=Path)
    a = p.parse_args()
    try:
        if a.mode == "test":
            selftest()
        elif a.mode == "stage":
            stage(a.root.resolve(), a.build_dir.resolve())
        else:
            result = verify(a.root.resolve(), a.archive)
            if a.build_dir is not None:
                result["matching_host_link_probes"] = link_probes(a.root.resolve(), a.build_dir.resolve())
            report = json.loads(a.report.read_text())
            report["device_target_runtime_inventory"] = result
            a.report.write_text(json.dumps(report, indent=2) + "\n")
            print("Device target runtime inventory and package hashes verified.")
    except (ValueError, OSError, subprocess.CalledProcessError, KeyError, zipfile.BadZipFile) as e:
        p.exit(1, "Target runtime audit failed: " + str(e) + "\n")

if __name__ == "__main__":
    main()
