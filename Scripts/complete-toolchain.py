#!/usr/bin/env python3
"""Stage and verify native compiler tools that the basic package check misses."""
import argparse
import importlib.util
import json
import os
import re
import subprocess
from pathlib import Path
import shutil
import stat
import struct
import tempfile
import zipfile

def load(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

v = load("verify-toolchain")
services = load("language-services")
# These are part of the inherited compiler install-component list, or
# compiler driver aliases. Keep Swift/LLVM versions and build flags unchanged.
TOOLS = {
    # Swift 6.4 tools/driver/CMakeLists.txt explicitly aliases both names to
    # swift-frontend when a standalone early Swift driver is unavailable.
    # Keep native dedicated drivers preferred; never copy a macOS executable.
    "swift": ("swift", "swift-frontend"), "swiftc": ("swiftc", "swift-frontend"),
    "swift-frontend": ("swift-frontend",), "clang": ("clang",),
    "clang++": ("clang++", "clang"), "ld64.lld": ("ld64.lld", "lld"),
    "llvm-ar": ("llvm-ar",), "llvm-ranlib": ("llvm-ranlib", "llvm-ar"),
    "llvm-nm": ("llvm-nm",), "llvm-objdump": ("llvm-objdump",),
    "llvm-objcopy": ("llvm-objcopy",), "llvm-profdata": ("llvm-profdata",),
    "llvm-cov": ("llvm-cov",), "llvm-symbolizer": ("llvm-symbolizer",),
}
# llvm-ranlib is the upstream argv[0] alias for llvm-ar, not a separate
# compilation target. LLVM_BUILD_TOOLS=OFF excludes tools from the default
# build, but explicit targets remain available when their directories are enabled.
UTILITY_TARGETS = {
    "llvm-ar": "llvm-ar", "llvm-ranlib": "llvm-ar",
    "llvm-nm": "llvm-nm", "llvm-objdump": "llvm-objdump",
    "llvm-objcopy": "llvm-objcopy", "llvm-profdata": "llvm-profdata",
    "llvm-cov": "llvm-cov", "llvm-symbolizer": "llvm-symbolizer",
}
PREFIX = "SwiftToolchain/usr/"
SERVICE_DIR = "lib/nyxian-language-services"

def require(ok, message):
    if not ok:
        raise ValueError(message)

def native(path, kind=v.MH_EXECUTE):
    try:
        v.check_binary(path, kind)
        return True
    except (OSError, ValueError, struct.error):
        return False

def copy_binary(source, dest):
    source = source.resolve(strict=True)
    if dest.is_file() and not dest.is_symlink() and source == dest.resolve():
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    # Never write through an existing symlink. Preserve executable mode.
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as f:
        tmp = Path(f.name)
    try:
        shutil.copy2(source, tmp)
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)

def cache_entries(path):
    entries = {}
    for line in path.read_text().splitlines():
        match = re.match(r"^([^#/:][^:]*):[^=]+=(.*)$", line)
        if match:
            entries[match[1]] = match[2]
    return entries

def utility_plan(build, missing):
    require(missing and set(missing) <= UTILITY_TARGETS.keys(),
            "Only missing LLVM utility targets may be repaired")
    llvm = build / "llvm-iphoneos-arm64"
    cache = cache_entries(llvm / "CMakeCache.txt")
    source = build.parents[1] / "llvm-project/llvm"
    require(source.is_dir() and Path(cache["CMAKE_HOME_DIRECTORY"]).resolve() == source.resolve(),
            "Unexpected LLVM source tree in existing cache")
    require(cache["CMAKE_GENERATOR"] == "Ninja", "Expected existing Ninja LLVM build")
    require(re.fullmatch(r"arm64-apple-ios17(?:[.]0+)?", cache["LLVM_HOST_TRIPLE"]),
            "Unexpected LLVM host triple")
    require(cache["CMAKE_OSX_ARCHITECTURES"] == "arm64", "Expected arm64 LLVM build")
    require("iPhoneOS" in cache["CMAKE_OSX_SYSROOT"] and "iPhoneSimulator" not in cache["CMAKE_OSX_SYSROOT"],
            "Expected iPhoneOS SDK, not macOS or simulator")
    require((llvm / "build.ninja").is_file(), "Missing existing Ninja graph")
    targets = sorted({UTILITY_TARGETS[name] for name in missing})
    overrides = []
    for target in targets:
        key = "LLVM_TOOL_" + target.upper().replace("-", "_") + "_BUILD"
        if cache.get(key, "").upper() not in ("ON", "TRUE", "YES", "1"):
            overrides.append("-D" + key + ":BOOL=ON")
    return llvm, source, targets, overrides

def repair_llvm_utilities(build, missing):
    llvm, source, targets, overrides = utility_plan(build, missing)
    print("Native LLVM utility recovery: " + ", ".join(targets), flush=True)
    # Do not enable all tools or change the compiler, SDK, deployment, backend,
    # optimization flags, build directory or source pins. Reuse the Ninja graph.
    before = cache_entries(llvm / "CMakeCache.txt")
    if overrides:
        print("Enable only requested tool directories: " + " ".join(overrides), flush=True)
        subprocess.run(["cmake", "-S", str(source), "-B", str(llvm), *overrides], check=True)
    after = cache_entries(llvm / "CMakeCache.txt")
    for key in ("LLVM_BUILD_TOOLS", "LLVM_TARGETS_TO_BUILD", "LLVM_ENABLE_LTO",
                "LLVM_HOST_TRIPLE", "CMAKE_OSX_ARCHITECTURES", "CMAKE_OSX_SYSROOT",
                "CMAKE_OSX_DEPLOYMENT_TARGET", "CMAKE_C_COMPILER", "CMAKE_CXX_COMPILER",
                "CMAKE_C_COMPILER_TARGET", "CMAKE_CXX_COMPILER_TARGET", "CMAKE_BUILD_TYPE",
                "CMAKE_C_FLAGS", "CMAKE_CXX_FLAGS", "CMAKE_TOOLCHAIN_FILE"):
        require(before.get(key) == after.get(key), "Unexpected LLVM cache change: " + key)
    for target in targets:
        key = "LLVM_TOOL_" + target.upper().replace("-", "_") + "_BUILD"
        require(after.get(key, "").upper() in ("ON", "TRUE", "YES", "1"),
                "LLVM utility directory remains disabled: " + target)
    subprocess.run(["ninja", "-C", str(llvm), "-n", *targets], check=True)
    subprocess.run(["cmake", "--build", str(llvm), "--parallel", "2", "--target", *targets], check=True)
    print("Requested native LLVM utility build finished; checking actual Mach-O files.", flush=True)

def find_tool(dirs, aliases):
    return next((p for alias in aliases for directory in dirs
                 if native(p := directory / alias) and os.access(p, os.X_OK)), None)

def stage_tools(root, build, profile):
    dirs = [root / "bin", build / "swift-iphoneos-arm64/bin", build / "llvm-iphoneos-arm64/bin"]
    tools = dict(TOOLS)
    if profile in ("clangd", "both"):
        tools["clangd"] = ("clangd",)
    initial_missing = [name for name, aliases in tools.items() if find_tool(dirs, aliases) is None]
    # Fail closed for a missing compiler/linker or language service. Recover
    # only the known utility gap, then run the same strict inventory again.
    if initial_missing and set(initial_missing) <= UTILITY_TARGETS.keys():
        repair_llvm_utilities(build, initial_missing)
    selected = {}
    missing = []
    for name, aliases in tools.items():
        candidates = [directory / alias for alias in aliases for directory in dirs]
        source = find_tool(dirs, aliases)
        if source is None:
            missing.append(name)
            print(f"Native tool inventory: {name}: missing; searched " +
                  ", ".join(str(p) for p in candidates), flush=True)
        else:
            selected[name] = source.resolve(strict=True)
            print(f"Native tool inventory: {name} <- {source}", flush=True)
    require(not missing, "Missing native iPhoneOS executable(s): " + ", ".join(missing))
    for name, source in selected.items():
        dest = root / "bin" / name
        copy_binary(source, dest)
        require(native(dest) and not dest.is_symlink() and os.access(dest, os.X_OK), f"Invalid staged executable: {name}")
    if not list((root / "lib/clang").glob("*/include/stddef.h")):
        source = build / "llvm-iphoneos-arm64/lib/clang"
        if source.is_dir():
            shutil.copytree(source, root / "lib/clang", dirs_exist_ok=True)
    resource_headers(root)

def resource_headers(root):
    headers = sorted((root / "lib/clang").glob("*/include/stddef.h"))
    require(headers, "Missing Clang resource headers (stddef.h)")
    require(any(p.is_file() and p.stat().st_size for p in headers), "Empty Clang resource headers")
    require((root / "lib/swift").is_dir() and any((root / "lib/swift").iterdir()), "Missing Swift resources")
    return [p for p in headers if p.is_file() and p.stat().st_size]

def runtime_path(root):
    headers = resource_headers(root)
    versions = {p.parent.parent for p in headers}
    require(len(versions) == 1, "Expected exactly one Clang resource version")
    return next(iter(versions)) / "lib/darwin/libclang_rt.ios.a"

def check_ios_builtins(path):
    # This is the same target archive format validated by the separate
    # checkpoint recovery workflow. Never copy a host macOS runtime.
    require(path.is_file() and not path.is_symlink(), "Missing iOS builtins: " + str(path))
    data = path.read_bytes()
    require(len(data) >= 8, "Truncated runtime archive")
    magic, count = struct.unpack_from(">II", data)
    require(magic in (0xcafebabe, 0xcafebabf) and 1 <= count <= 32,
            "Expected universal iOS builtins archive")
    record = ">IIIII" if magic == 0xcafebabe else ">IIQQII"
    stride = struct.calcsize(record)
    end = 8 + stride * count
    require(end <= len(data), "Truncated runtime architecture table")
    ranges = []
    arm = set()
    for i in range(count):
        cpu, subtype, offset, size, alignment, *_ = struct.unpack_from(record, data, 8 + i * stride)
        require(offset >= end and size > 8 and offset + size <= len(data),
                "Invalid runtime slice bounds")
        require(data[offset:offset + 8] == b"!<arch>\n", "Runtime slice is not a static archive")
        require(all(offset + size <= start or offset >= stop for start, stop in ranges),
                "Overlapping runtime slices")
        ranges.append((offset, offset + size))
        if cpu == 0x0100000c:
            arm.add(subtype & 0x00ffffff)
    require({0, 2} <= arm, "Missing arm64 or arm64e iOS builtins slice")
    return path

def stage_ios_builtins(root, build):
    dest = runtime_path(root)
    version = dest.parents[2].name
    # The cross-compiler resource tree lacks this target archive. It is
    # produced by the host LLVM build's separate Darwin builtins target.
    source = build / "llvm-macosx-arm64/lib/clang" / version / "lib/darwin/libclang_rt.ios.a"
    check_ios_builtins(source)
    copy_binary(source, dest)
    require(v.hash_file(source) == v.hash_file(check_ios_builtins(dest)),
            "Staged iOS builtins differ from matching build")
    print("Staged iOS builtins from " + str(source), flush=True)

def stage_sourcekit(root, build):
    binary = services.unique_sourcekit(build / "swift-iphoneos-arm64")
    require(native(binary, v.MH_DYLIB), "SourceKit is not a native iPhoneOS library")
    framework = next((p for p in binary.parents if p.name == "sourcekitdInProc.framework"), None)
    directory = root / SERVICE_DIR
    directory.mkdir(parents=True, exist_ok=True)
    if framework:
        for path in framework.rglob("*"):
            if path.is_symlink():
                require(path.resolve(strict=True).is_relative_to(framework.resolve()), f"External framework symlink: {path}")
        dest = directory / framework.name
        require(not dest.exists() and not dest.is_symlink(), f"Unexpected existing SourceKit framework: {dest}")
        shutil.copytree(framework, dest, symlinks=True)
    else:
        copy_binary(binary, directory / "libsourcekitdInProc.dylib")
    sourcekit_binary(root)

def sourcekit_binary(root):
    path = services.unique_sourcekit(root / SERVICE_DIR)
    require(path.is_relative_to(root.resolve()), "SourceKit package path escapes toolchain")
    require(native(path, v.MH_DYLIB), "Packaged SourceKit binary is not native iPhoneOS")
    return path

def stage(root, build, profile):
    require(profile in services.PROFILES, "Unknown language service profile")
    stage_tools(root, build, profile)
    stage_ios_builtins(root, build)
    if profile in ("sourcekit", "both"):
        stage_sourcekit(root, build)

def verify(root, archive, profile):
    require(profile in services.PROFILES, "Unknown language service profile")
    tools = list(TOOLS)
    if profile in ("clangd", "both"):
        tools.append("clangd")
    binaries = [root / "bin" / name for name in tools]
    for path in binaries:
        require(not path.is_symlink() and native(path) and os.access(path, os.X_OK), f"Invalid packaged tool: {path.name}")
    if profile in ("sourcekit", "both"):
        binaries.append(sourcekit_binary(root))
    files = binaries + resource_headers(root) + [check_ios_builtins(runtime_path(root))]
    inventory = {}
    with zipfile.ZipFile(archive) as package:
        names = package.namelist()
        require(len(names) == len(set(names)), "Duplicate ZIP paths")
        for path in files:
            rel = path.relative_to(root).as_posix()
            entry = package.getinfo(PREFIX + rel)
            mode = entry.external_attr >> 16
            require(not stat.S_ISLNK(mode), f"Unexpected ZIP symlink: {rel}")
            if path in binaries and path.parent == root / "bin":
                require(bool(mode & 0o111), f"ZIP executable mode missing: {rel}")
            digest = v.hash_file(path)
            with package.open(entry) as f:
                require(v.hash_stream(f) == digest, f"ZIP content differs: {rel}")
            inventory[rel] = digest
    return {"status": "selected native tools and resource bytes verified",
            "files": inventory, "device_execution": "not tested",
            "dependency_closure": "not certified", "sdk": "external; not packaged"}

def selftest():
    def mach(platform=2, kind=v.MH_EXECUTE):
        cmd = struct.pack("<6I", 0x32, 24, platform, 0x100000, 0x100000, 0)
        return struct.pack("<8I", 0xFEEDFACF, v.ARM64, 0, kind, 1, len(cmd), 0, 0) + cmd
    def put(path, data, mode=0o755):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        path.chmod(mode)
    def reject(fn):
        try:
            fn()
        except (ValueError, KeyError):
            return
        raise AssertionError("Expected completeness check to fail")
    # Exercise the actual recovery plan against a synthetic existing iOS cache.
    # No compilation or external tool invocation is needed for these fixtures.
    with tempfile.TemporaryDirectory() as td:
        workspace = Path(td)
        build = workspace / "build/LLVMClangSwift_iphoneos"
        llvm = build / "llvm-iphoneos-arm64"
        source = workspace / "llvm-project/llvm"
        source.mkdir(parents=True)
        llvm.mkdir(parents=True)
        (llvm / "build.ninja").touch()
        cache = llvm / "CMakeCache.txt"
        content = ("CMAKE_HOME_DIRECTORY:INTERNAL=" + str(source) + "\n"
                   "CMAKE_GENERATOR:INTERNAL=Ninja\n"
                   "LLVM_HOST_TRIPLE:STRING=arm64-apple-ios17.0\n"
                   "CMAKE_OSX_ARCHITECTURES:STRING=arm64\n"
                   "CMAKE_OSX_SYSROOT:PATH=/SDKs/iPhoneOS27.1.sdk\n"
                   "LLVM_BUILD_TOOLS:BOOL=NO\n"
                   "LLVM_TOOL_LLVM_AR_BUILD:BOOL=NO\n"
                   "LLVM_TOOL_LLVM_NM_BUILD:BOOL=ON\n")
        cache.write_text(content)
        _, _, targets, overrides = utility_plan(build, ["llvm-ar", "llvm-ranlib", "llvm-nm"])
        assert targets == ["llvm-ar", "llvm-nm"]
        assert overrides == ["-DLLVM_TOOL_LLVM_AR_BUILD:BOOL=ON"]
        reject(lambda: utility_plan(build, ["clang"]))
        cache.write_text(content.replace("arm64-apple-ios17.0", "arm64-apple-macosx17.0"))
        reject(lambda: utility_plan(build, ["llvm-ar"]))
        cache.write_text(content)
        from unittest.mock import patch
        def fake_run(command, **kwargs):
            if command[:2] == ["cmake", "-S"]:
                cache.write_text(content.replace("LLVM_TOOL_LLVM_AR_BUILD:BOOL=NO",
                                                 "LLVM_TOOL_LLVM_AR_BUILD:BOOL=ON"))
        with patch.object(subprocess, "run", side_effect=fake_run) as run:
            repair_llvm_utilities(build, ["llvm-ar", "llvm-ranlib", "llvm-nm"])
            assert run.call_count == 3
            assert run.call_args_list[0].args[0][-1] == overrides[0]
            assert run.call_args_list[1].args[0][-2:] == targets
            assert run.call_args_list[2].args[0][-2:] == targets
        # Check that all reported missing utility names map to real build targets.
        assert set(UTILITY_TARGETS) <= set(TOOLS)
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "installed"
        build = Path(td) / "build"
        llvm = build / "llvm-iphoneos-arm64/bin"
        for name in TOOLS:
            if name not in ("swift", "swiftc", "clang++", "ld64.lld", "llvm-ranlib"):
                put(llvm / name, mach())
        # A host swift alias must not win over the native frontend.
        put(root / "bin/swift", mach(1))
        # No swiftc in any search path: exercise native frontend fallback.
        put(build / "swift-iphoneos-arm64/bin/swift-frontend", mach() + b"native-frontend")
        (llvm / "swift-frontend").unlink()
        put(llvm / "lld", mach())
        put(root / "bin/clang", mach(1))
        put(root / "lib/swift/resource", b"swift", 0o644)
        put(build / "llvm-iphoneos-arm64/lib/clang/21/include/stddef.h", b"header", 0o644)
        slice_data = b"!<arch>\n" + b"fixture"
        fat = struct.pack(">II", 0xcafebabe, 2)
        fat += struct.pack(">IIIII", 0x0100000c, 0, 48, len(slice_data), 0)
        fat += struct.pack(">IIIII", 0x0100000c, 0x80000002, 48 + len(slice_data), len(slice_data), 0)
        fat += slice_data * 2
        runtime = build / "llvm-macosx-arm64/lib/clang/21/lib/darwin/libclang_rt.ios.a"
        reject(lambda: stage(root, build, "off"))
        put(runtime, fat, 0o644)
        stage(root, build, "off")
        assert runtime_path(root).read_bytes() == fat
        put(runtime, fat[:-1], 0o644)
        reject(lambda: stage(root, build, "off"))
        put(runtime, fat, 0o644)
        assert (root / "bin/swift").read_bytes() == mach() + b"native-frontend"
        assert (root / "bin/swiftc").read_bytes() == mach() + b"native-frontend"
        assert not (root / "bin/swift").is_symlink() and not (root / "bin/swiftc").is_symlink()
        # A real native driver, when present, takes precedence over the alias.
        put(build / "swift-iphoneos-arm64/bin/swift", mach() + b"native-driver")
        (root / "bin/swift").unlink()
        stage(root, build, "off")
        assert (root / "bin/swift").read_bytes() == mach() + b"native-driver"
        assert native(root / "bin/clang") and native(root / "bin/clang++")
        assert native(root / "bin/ld64.lld") and native(root / "bin/llvm-ranlib")
        archive = Path(td) / "tools.zip"
        def pack(omit=None):
            with zipfile.ZipFile(archive, "w") as z:
                for p in root.rglob("*"):
                    if p.is_file() and p.name != omit:
                        z.write(p, PREFIX + p.relative_to(root).as_posix())
        pack()
        assert len(verify(root, archive, "off")["files"]) == len(TOOLS) + 2
        pack("libclang_rt.ios.a")
        reject(lambda: verify(root, archive, "off"))
        pack("llvm-ar")
        reject(lambda: verify(root, archive, "off"))
        pack()
        put(root / "bin/llvm-nm", mach() + b"modified")
        reject(lambda: verify(root, archive, "off"))
        reject(lambda: stage(root, build, "clangd"))
        put(llvm / "clangd", mach())
        stage(root, build, "clangd")
        pack()
        assert "bin/clangd" in verify(root, archive, "clangd")["files"]
        reject(lambda: stage(root, build, "sourcekit"))
        sourcekit = build / "swift-iphoneos-arm64/lib/libsourcekitdInProc.dylib"
        put(sourcekit, mach(kind=v.MH_DYLIB))
        stage(root, build, "both")
        pack()
        assert SERVICE_DIR + "/libsourcekitdInProc.dylib" in verify(root, archive, "both")["files"]
        pack("libsourcekitdInProc.dylib")
        reject(lambda: verify(root, archive, "both"))
    print("Toolchain completeness fixtures passed (no compiler executed).")

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("stage", "verify", "runtime", "test"))
    p.add_argument("--root", type=Path)
    p.add_argument("--build-dir", type=Path)
    p.add_argument("--archive", type=Path)
    p.add_argument("--report", type=Path)
    p.add_argument("--profile", choices=services.PROFILES, default="off")
    a = p.parse_args()
    try:
        if a.mode == "test":
            selftest()
        elif a.mode == "stage":
            stage(a.root.resolve(), a.build_dir.resolve(), a.profile)
        elif a.mode == "runtime":
            print("Required iOS builtins: " + str(check_ios_builtins(runtime_path(a.root.resolve()))))
        else:
            report = json.loads(a.report.read_text())
            report["package_completeness"] = verify(a.root.resolve(), a.archive, a.profile)
            a.report.write_text(json.dumps(report, indent=2) + "\n")
    except (OSError, ValueError, KeyError, struct.error, zipfile.BadZipFile, subprocess.CalledProcessError) as e:
        p.exit(1, f"Toolchain completeness failed: {e}\n")

if __name__ == "__main__":
    main()
