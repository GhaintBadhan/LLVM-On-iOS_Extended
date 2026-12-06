#!/usr/bin/env python3
"""Stage and verify native compiler tools that the basic package check misses."""
import argparse
import importlib.util
import json
import os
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

def stage_tools(root, build, profile):
    dirs = [root / "bin", build / "swift-iphoneos-arm64/bin", build / "llvm-iphoneos-arm64/bin"]
    tools = dict(TOOLS)
    if profile in ("clangd", "both"):
        tools["clangd"] = ("clangd",)
    selected = {}
    missing = []
    for name, aliases in tools.items():
        candidates = [directory / alias for alias in aliases for directory in dirs]
        source = next((p for p in candidates if native(p) and os.access(p, os.X_OK)), None)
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
    files = binaries + resource_headers(root)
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
        stage(root, build, "off")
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
        assert len(verify(root, archive, "off")["files"]) == len(TOOLS) + 1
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
    p.add_argument("mode", choices=("stage", "verify", "test"))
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
        else:
            report = json.loads(a.report.read_text())
            report["package_completeness"] = verify(a.root.resolve(), a.archive, a.profile)
            a.report.write_text(json.dumps(report, indent=2) + "\n")
    except (OSError, ValueError, KeyError, struct.error, zipfile.BadZipFile) as e:
        p.exit(1, f"Toolchain completeness failed: {e}\n")

if __name__ == "__main__":
    main()
