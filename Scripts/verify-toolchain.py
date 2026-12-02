#!/usr/bin/env python3
"""Verify native iOS compiler deliverables without executing them on macOS."""
import argparse
import hashlib
import json
import plistlib
import struct
import subprocess
import zipfile
from pathlib import Path

ARM64 = 0x0100000C
IOS = 2
MH_OBJECT, MH_EXECUTE, MH_DYLIB = 1, 2, 6

def require(condition, message):
    if not condition:
        raise ValueError(message)

def macho(stream, offset, size, kind, allow_untagged=False):
    stream.seek(offset)
    header = stream.read(min(size, 32))
    require(len(header) == 32, "Truncated Mach-O header")
    magic, cpu, subtype, filetype, ncmds, cmdsize, flags, reserved = struct.unpack("<8I", header)
    require(magic == 0xFEEDFACF and cpu == ARM64, "Expected thin little-endian ARM64 Mach-O")
    require(filetype == kind, f"Unexpected Mach-O file type {filetype}, expected {kind}")
    require(cmdsize <= size - 32 and ncmds <= cmdsize // 8, "Invalid load command table")
    end = offset + 32 + cmdsize
    platforms = set()
    for _ in range(ncmds):
        start = stream.tell()
        require(start + 8 <= end, "Truncated load command")
        cmd, length = struct.unpack("<II", stream.read(8))
        require(length >= 8 and length % 8 == 0 and start + length <= end, "Invalid load command size")
        if cmd == 0x32:  # LC_BUILD_VERSION
            require(length >= 24, "Short LC_BUILD_VERSION")
            platforms.add(struct.unpack("<I", stream.read(4))[0])
        elif cmd in (0x24, 0x25, 0x2F, 0x30):  # legacy minimum-version commands
            require(length >= 16, "Short LC_VERSION_MIN")
            platforms.add({0x24: 1, 0x25: 2, 0x2F: 3, 0x30: 4}[cmd])
        stream.seek(start + length)
    require(stream.tell() == end, "Load command count does not match size")
    require(platforms == {IOS} or (allow_untagged and not platforms),
            f"Not an iPhoneOS Mach-O: platforms={sorted(platforms)}")
    return bool(platforms)

def check_binary(path, kind):
    require(path.is_file() and path.stat().st_size > 0, f"Missing binary: {path}")
    with path.open("rb") as stream:
        macho(stream, 0, path.stat().st_size, kind)

def check_archive(path):
    counts = {"ios_objects": 0, "untagged_arm64_objects": 0, "bitcode_members": 0}
    total = path.stat().st_size
    with path.open("rb") as stream:
        require(stream.read(8) == b"!<arch>\n", "Expected regular BSD archive, not thin/fat archive")
        pos = 8
        while pos < total:
            stream.seek(pos)
            header = stream.read(60)
            require(len(header) == 60 and header[58:] == b"\x60\n", f"Invalid archive member at {pos}")
            size = int(header[48:58].decode("ascii").strip())
            start = pos + 60
            require(size >= 0 and start + size <= total, "Truncated archive member")
            name = header[:16].decode("ascii").strip()
            data, payload = start, size
            if name.startswith("#1/"):
                namesize = int(name[3:])
                require(0 < namesize <= size and namesize <= 65536, "Invalid BSD member name")
                name = stream.read(namesize).rstrip(b"\0").decode("utf-8", errors="replace")
                data, payload = start + namesize, size - namesize
            name = name.rstrip("/") if name not in ("/", "//", "/SYM64/") else name
            if name not in ("/", "//", "/SYM64/") and not name.startswith("__.SYMDEF"):
                stream.seek(data)
                magic = stream.read(min(4, payload))
                if magic in (b"BC\xc0\xde", b"\xde\xc0\x17\x0b"):
                    counts["bitcode_members"] += 1
                else:
                    try:
                        tagged = macho(stream, data, payload, MH_OBJECT, allow_untagged=True)
                    except ValueError as error:
                        raise ValueError(f"Archive member {name}: {error}") from error
                    counts["ios_objects" if tagged else "untagged_arm64_objects"] += 1
            pos = start + size + (size % 2)
        require(pos == total, "Invalid archive padding")
    require(counts["ios_objects"] > 0, "No platform-tagged iOS objects in compiler archive")
    return counts

def hash_stream(stream):
    digest = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(chunk)
    return digest.hexdigest()

def hash_file(path):
    with path.open("rb") as stream:
        return hash_stream(stream)

def dependencies(path):
    result = subprocess.run(["xcrun", "otool", "-L", str(path)], check=True, capture_output=True, text=True)
    return result.stdout.splitlines()[1:]

def verify(root):
    framework = root / "LLVM.xcframework"
    with (framework / "Info.plist").open("rb") as stream:
        info = plistlib.load(stream)
    libraries = info["AvailableLibraries"]
    require(len(libraries) == 1, "Expected exactly one device library slice")
    lib = libraries[0]
    require(lib["SupportedPlatform"] == "ios" and not lib.get("SupportedPlatformVariant")
            and lib["SupportedArchitectures"] == ["arm64"], "XCFramework must be arm64 iPhoneOS")
    slice_dir = framework / lib["LibraryIdentifier"]
    archive = slice_dir / lib["LibraryPath"]
    headers = slice_dir / lib["HeadersPath"]
    require(archive.resolve().is_relative_to(framework.resolve()), "Archive path escapes XCFramework")
    require(headers.resolve().is_relative_to(framework.resolve()), "Headers path escapes XCFramework")
    require((headers / "llvm/Support/raw_ostream.h").is_file(), "Missing LLVM C++ headers")
    require((headers / "llvm-c/Core.h").is_file(), "Missing LLVM C API headers")
    require((headers / "clang/Basic/Version.h").is_file(), "Missing Clang headers")
    require((headers / "lld/Common/Driver.h").is_file(), "Missing LLD headers")
    require((headers / "swift/FrontendTool/FrontendTool.h").is_file(), "Missing Swift frontend headers")
    counts = check_archive(archive)
    subprocess.run(["bash", str(root / "Scripts/verify-cmark.sh"), str(archive)], check=True)
    support = sorted((root / "CoreCompilerSupportLibs").glob("lib_Compiler*.dylib"))
    require(support, "No compiler support dynamic libraries")
    installed = root / "SwiftToolchain-iphoneos"
    report = {"schema": 1, "status": "static-and-host-probe-pending",
              "archive": str(archive.relative_to(root)), "archive_sha256": hash_file(archive),
              "archive_members": counts, "support_libraries": {}, "primary_compilers": {},
              "warnings": [], "device_execution": "not tested", "full_nyxian_abi": "not tested"}
    for dylib in support:
        check_binary(dylib, MH_DYLIB)
        report["support_libraries"][dylib.name] = {"sha256": hash_file(dylib), "load_commands": dependencies(dylib)}
    zip_path = root / "SwiftToolchain.zip"
    with zipfile.ZipFile(zip_path) as package:
        names = package.namelist()
        require(len(names) == len(set(names)), "Duplicate ZIP paths")
        for name in ("swiftc", "swift-frontend", "clang"):
            binary = installed / "bin" / name
            check_binary(binary, MH_EXECUTE)
            digest = hash_file(binary)
            with package.open("SwiftToolchain/usr/bin/" + name) as stream:
                require(hash_stream(stream) == digest, f"Packaged compiler differs from built binary: {name}")
            report["primary_compilers"][name] = {"sha256": digest, "load_commands": dependencies(binary)}
    report["toolchain_zip_sha256"] = hash_file(zip_path)
    if counts["untagged_arm64_objects"]:
        report["warnings"].append("Some ARM64 object members have no platform load command; their platform is unproven.")
    if counts["bitcode_members"]:
        report["warnings"].append("Bitcode members were counted, not independently target-validated.")
    report["status"] = "static checks passed"
    return report

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = verify(args.root.resolve())
    except (OSError, ValueError, KeyError, struct.error, subprocess.CalledProcessError, zipfile.BadZipFile) as error:
        parser.exit(1, f"Toolchain verification failed: {error}\n")
    args.report.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report["archive_members"]))
    print("Static verification passed; native execution and full ABI remain untested.")

if __name__ == "__main__":
    main()
