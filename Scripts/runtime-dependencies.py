#!/usr/bin/env python3
"""Audit native dyld dependencies, without running or rewriting compiler binaries."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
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
complete = load("complete-toolchain")
LOADS = {0xc: "required", 0x80000018: "weak", 0x8000001f: "reexport",
         0x20: "lazy", 0x80000023: "upward"}
FLOOR = 17 << 16
PREFIX = "SwiftToolchain/usr/"

def require(ok, message):
    if not ok:
        raise ValueError(message)

def version(n):
    return f"{n >> 16}.{(n >> 8) & 255}.{n & 255}"

def command_string(raw, minimum):
    require(len(raw) >= minimum, "Truncated dylib/rpath command")
    offset = struct.unpack_from("<I", raw, 8)[0]
    require(minimum <= offset < len(raw), "Invalid load-command string offset")
    data = raw[offset:]
    require(b"\0" in data, "Unterminated load-command string")
    value = data.split(b"\0", 1)[0].decode("utf-8", errors="strict")
    require(bool(value), "Empty load-command string")
    return value

def inspect(path, kind):
    v.check_binary(path, kind)
    out = {"loads": [], "rpaths": [], "id": None, "minimum_os": None}
    floors = set()
    with path.open("rb") as f:
        header = struct.unpack("<8I", f.read(32))
        for _ in range(header[4]):
            cmd, size = struct.unpack("<II", f.read(8))
            raw = struct.pack("<II", cmd, size) + f.read(size - 8)
            if cmd in LOADS or cmd == 0xd:
                name = command_string(raw, 24)
                if cmd == 0xd:
                    require(out["id"] is None, "Multiple dylib install names")
                    out["id"] = name
                    out["id_current_version"], out["id_compatibility_version"] = struct.unpack_from("<II", raw, 16)
                else:
                    current, compat = struct.unpack_from("<II", raw, 16)
                    out["loads"].append({"name": name, "kind": LOADS[cmd],
                                         "current_version": current, "compatibility_version": compat})
            elif cmd == 0x8000001c:
                out["rpaths"].append(command_string(raw, 12))
            elif cmd == 0x32:
                floors.add(struct.unpack_from("<I", raw, 12)[0])
            elif cmd == 0x25:
                floors.add(struct.unpack_from("<I", raw, 8)[0])
    require(len(floors) == 1, f"Missing/conflicting minimum iOS version: {path}")
    floor = next(iter(floors))
    require(0 < floor <= FLOOR, f"{path.name} requires iOS {version(floor)}, exceeds declared iOS 17.0 floor")
    out["minimum_os"] = version(floor)
    if kind == v.MH_DYLIB:
        require(out["id"] is not None, f"Missing dylib install name: {path}")
        require(not out["id"].startswith("/") or system(out["id"]),
                f"Non-system absolute dylib install name: {out['id']}")
    return out

def system(name):
    return name.startswith(("/usr/lib/", "/System/Library/Frameworks/")) and ".." not in Path(name).parts

def contained(root, path):
    # Preserve lexical loader location, but reject paths and symlinks escaping root.
    p = Path(os.path.abspath(path))
    if not p.is_relative_to(root) or not p.resolve().is_relative_to(root):
        return None
    return p

def expand(value, loader, executable):
    for token, base in (("@loader_path", loader.parent),
                        ("@executable_path", executable.parent if executable else None)):
        if value == token or value.startswith(token + "/"):
            return base / value[len(token):].lstrip("/") if base is not None else None
    return None

def candidates(name, loader, executable, rpaths):
    if name.startswith("@rpath/"):
        return [p / name[len("@rpath/"):] for p in rpaths]
    p = expand(name, loader, executable)
    return [p] if p is not None else []

def audit(root, entries, archive=None, consumer=False):
    root = root.resolve()
    nodes = {}
    edges = []
    issues = []
    seen = set()
    def label(p):
        return p.relative_to(root).as_posix()
    def issue(loader, name, severity, reason):
        item = {"loader": label(loader), "dependency": name, "severity": severity, "reason": reason}
        if item not in issues:
            issues.append(item)
    def visit(path, executable, inherited, active):
        path = contained(root, path)
        require(path is not None and path.is_file(), "Missing or escaping native dependency")
        real = path.resolve()
        if real in active:
            return
        key = (path, executable, tuple(inherited))
        if key in seen:
            return
        seen.add(key)
        kind = v.MH_EXECUTE if path == executable else v.MH_DYLIB
        info = inspect(real, kind)
        nodes[label(path)] = dict(info, sha256=v.hash_file(real))
        local = []
        for raw in info["rpaths"]:
            p = expand(raw, path, executable)
            if p is not None:
                if contained(root, p) is None:
                    issue(path, raw, "error", "rpath escapes package")
                else:
                    local.append(contained(root, p))
            elif system(raw):
                issue(path, raw, "external", "system rpath needs device verification")
            elif consumer and (raw == "@executable_path" or raw.startswith("@executable_path/")):
                issue(path, raw, "integration", "consumer executable location unknown")
            else:
                issue(path, raw, "error", "unsupported or build-host rpath")
        rpaths = list(dict.fromkeys(local + list(inherited)))
        for dep in info["loads"]:
            name = dep["name"]
            if system(name):
                edges.append({"from": label(path), "name": name, "resolution": "external iOS system", "kind": dep["kind"]})
                continue
            possible = candidates(name, path, executable, rpaths)
            paths = [p for x in possible if (p := contained(root, x)) is not None and p.is_file()]
            escaping = any(contained(root, x) is None for x in possible)
            if paths:
                target = paths[0]
                target_info = inspect(target.resolve(), v.MH_DYLIB)
                if target_info["id_current_version"] < dep["compatibility_version"]:
                    issue(path, name, "error", "local dylib current version below required compatibility version")
                edges.append({"from": label(path), "name": name, "resolution": label(target), "kind": dep["kind"]})
                visit(target, executable, rpaths, active | {real})
                if len({p.resolve() for p in paths}) > 1:
                    issue(path, name, "warning", "multiple local rpath candidates; first chosen")
            elif escaping or name.startswith("/") or not name.startswith(("@rpath/", "@loader_path/", "@executable_path/")):
                issue(path, name, "error", "escaping, absolute non-system or unsupported dependency")
            elif dep["kind"] in ("weak", "lazy"):
                issue(path, name, "warning", "optional/lazy dependency not found; runtime use untested")
            elif consumer and name.startswith(("@rpath/", "@executable_path/")):
                issue(path, name, "integration", "requires Nyxian app embedding/rpath validation")
            else:
                issue(path, name, "error", "required dependency missing from modeled package")
    for p, kind in entries:
        visit(p, p if kind == v.MH_EXECUTE else None, [], set())
    if archive is not None:
        with zipfile.ZipFile(archive) as z:
            require(len(z.namelist()) == len(set(z.namelist())), "Duplicate ZIP paths")
            for name, info in nodes.items():
                p = root / name
                entry = z.getinfo(PREFIX + name)
                mode = entry.external_attr >> 16
                with z.open(entry) as f:
                    if p.is_symlink():
                        require(stat.S_ISLNK(mode), f"ZIP symlink type differs: {name}")
                        target = f.read().decode("utf-8")
                        require(target == os.readlink(p) and not os.path.isabs(target),
                                f"ZIP symlink target differs or is absolute: {name}")
                        resolved = p.resolve().relative_to(root).as_posix()
                        target_entry = z.getinfo(PREFIX + resolved)
                        require(not stat.S_ISLNK(target_entry.external_attr >> 16), f"ZIP target is not a regular file: {resolved}")
                        with z.open(target_entry) as tf:
                            require(v.hash_stream(tf) == info["sha256"], f"ZIP dependency target differs: {resolved}")
                    else:
                        require(not stat.S_ISLNK(mode) and v.hash_stream(f) == info["sha256"],
                                f"ZIP native dependency bytes differ: {name}")
    return {"nodes": nodes, "edges": edges, "issues": issues}

def verify(root, profile):
    installed = root / "SwiftToolchain-iphoneos"
    tools = list(complete.TOOLS) + (["clangd"] if profile in ("clangd", "both") else [])
    entries = [(installed / "bin" / n, v.MH_EXECUTE) for n in tools]
    # SourceKit is embedded by Nyxian, not launched as a standalone process.
    result = audit(installed, entries, root / "SwiftToolchain.zip")
    if profile in ("sourcekit", "both"):
        service = complete.sourcekit_binary(installed)
        result["sourcekit"] = audit(installed, [(service, v.MH_DYLIB)], root / "SwiftToolchain.zip", consumer=True)
    support = root / "CoreCompilerSupportLibs"
    libs = sorted(support.glob("lib_Compiler*.dylib"))
    require(libs, "Missing CoreCompiler support dylibs")
    result["embedded_support"] = audit(support, [(p, v.MH_DYLIB) for p in libs], consumer=True)
    all_issues = result["issues"] + result.get("sourcekit", {}).get("issues", []) + result["embedded_support"]["issues"]
    result["status"] = "failed" if any(i["severity"] == "error" for i in all_issues) else "static package dependency audit passed"
    result["device_dependency_closure"] = "not certified"
    result["system_libraries"] = "external; availability and versions not tested"
    result["consumer_embedding"] = "not tested"
    result["target_sdk_runtimes"] = "not audited; separate platform SDK validation"
    return result

def selftest():
    def padded(cmd, string, fixed, current=0x10000, compat=0x10000):
        data = string.encode() + b"\0"
        size = (fixed + len(data) + 7) & ~7
        raw = struct.pack("<III", cmd, size, fixed)
        if fixed == 24:
            raw += struct.pack("<III", 0, current, compat)
        return (raw + data).ljust(size, b"\0")
    def mach(path, kind, loads=(), rpaths=(), floor=FLOOR, platform=2, dylib_current=0x10000):
        cmds = [struct.pack("<6I", 0x32, 24, platform, floor, floor, 0)]
        if kind == v.MH_DYLIB:
            cmds.append(padded(0xd, "@rpath/" + path.name, 24, current=dylib_current))
        cmds += [padded(cmd, name, 24) for cmd, name in loads]
        cmds += [padded(0x8000001c, rp, 12) for rp in rpaths]
        data = b"".join(cmds)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(struct.pack("<8I", 0xFEEDFACF, v.ARM64, 0, kind, len(cmds), len(data), 0, 0) + data)
    def reject(fn):
        try:
            fn()
        except (ValueError, KeyError, struct.error):
            return
        raise AssertionError("Expected failure")
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "root"
        exe, a, b = root / "bin/tool", root / "lib/a.dylib", root / "lib/b.dylib"
        mach(exe, v.MH_EXECUTE, [(0xc, "@rpath/a.dylib"), (0xc, "/usr/lib/libSystem.B.dylib")], ["@loader_path/../lib"])
        mach(a, v.MH_DYLIB, [(0xc, "@rpath/b.dylib")])
        mach(b, v.MH_DYLIB, [(0xc, "@rpath/a.dylib"), (0x80000018, "@rpath/optional.dylib")])
        entries = [(exe, v.MH_EXECUTE)]
        result = audit(root, entries)
        assert len(result["nodes"]) == 3 and result["issues"][0]["severity"] == "warning"
        archive = Path(td) / "tool.zip"
        with zipfile.ZipFile(archive, "w") as z:
            for p in (exe, a, b):
                z.write(p, PREFIX + p.relative_to(root).as_posix())
        audit(root, entries, archive)
        mach(b, v.MH_DYLIB, [(0xc, "@rpath/missing.dylib")])
        assert audit(root, entries)["issues"][0]["severity"] == "error"
        reject(lambda: audit(root, entries, archive))
        mach(b, v.MH_DYLIB, dylib_current=0)
        assert any("compatibility version" in i["reason"] for i in audit(root, entries)["issues"])
        mach(b, v.MH_DYLIB, floor=18 << 16)
        reject(lambda: audit(root, entries))
        mach(b, v.MH_DYLIB, platform=1)
        reject(lambda: audit(root, entries))
        mach(b, v.MH_DYLIB, [(0xc, "/tmp/host/libbad.dylib")])
        assert audit(root, entries)["issues"][0]["severity"] == "error"
        mach(b, v.MH_DYLIB, [(0xc, "@loader_path/../../outside.dylib")])
        assert audit(root, entries)["issues"][0]["severity"] == "error"
        mach(b, v.MH_DYLIB, [(0xc, "@executable_path/Frameworks/other.dylib")])
        assert audit(root, [(b, v.MH_DYLIB)], consumer=True)["issues"][0]["severity"] == "integration"
    print("Runtime dependency fixtures passed; no native binaries executed.")

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("test", "verify"))
    p.add_argument("--root", type=Path)
    p.add_argument("--report", type=Path)
    p.add_argument("--profile", choices=complete.services.PROFILES, default="off")
    a = p.parse_args()
    try:
        if a.mode == "test":
            selftest()
            return
        data = json.loads(a.report.read_text())
        try:
            result = verify(a.root.resolve(), a.profile)
        except (ValueError, OSError, KeyError, struct.error, zipfile.BadZipFile) as e:
            result = {"status": "failed", "error": str(e), "device_dependency_closure": "not certified"}
        data["runtime_dependencies"] = result
        a.report.write_text(json.dumps(data, indent=2) + "\n")
        require(result["status"] != "failed", "Native runtime audit failed; inspect verification-report.json")
        print("Static runtime audit passed; Nyxian embedding and device execution remain untested.")
    except (ValueError, OSError, KeyError, struct.error, zipfile.BadZipFile) as e:
        p.exit(1, f"Runtime verification failed: {e}\n")

if __name__ == "__main__":
    main()
