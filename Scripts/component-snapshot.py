#!/usr/bin/env python3
"""Capture and restore assembly inputs from one verified compiler build.

This is not a build-cache importer: object files and Ninja state remain in
the checkpoint mechanism. Every component is tied to one pinned snapshot.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import tempfile

GROUPS = ("llvm-clang-lld", "swift-compiler", "cmark", "headers", "toolchain-resources")
INSTALL = "SwiftToolchain-iphoneos"
CMARK = "build/LLVMClangSwift_iphoneos/cmark-iphoneos-arm64"
CMARK_FILES = (CMARK + "/src/libcmark-gfm.a", CMARK + "/extensions/libcmark-gfm-extensions.a")
PASSED = "static checks and host CMark compile/link passed"

def require(ok, msg):
    if not ok:
        raise ValueError(msg)

def digest(p):
    h = hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()

def relative(name):
    require(isinstance(name, str) and name and "\\" not in name, "Invalid relative path")
    p = PurePosixPath(name)
    require(not p.is_absolute() and str(p) == name and not any(x in (".", "..") for x in p.parts)
            and name != ".", f"Unsafe path: {name}")
    return Path(*p.parts)

def group(name):
    p = relative(name)
    if name in CMARK_FILES:
        return "cmark"
    if p.parts[0] == "Headers":
        return "headers"
    require(p.parts[0] == INSTALL, f"Unexpected assembly input: {name}")
    if len(p.parts) == 3 and p.parts[1] == "lib" and p.suffix == ".a":
        if p.name.startswith(("libLLVM", "libclang", "liblld")):
            return "llvm-clang-lld"
        if p.name.startswith("libswift") or p.name == "lib_CompilerRegexParser.a":
            return "swift-compiler"
    return "toolchain-resources"

def record(p):
    if p.is_symlink():
        target = os.readlink(p)
        require(target and not os.path.isabs(target), f"Absolute symlink: {p}")
        return {"type": "symlink", "target": target}
    st = p.stat()
    require(stat.S_ISREG(st.st_mode), f"Unsupported input: {p}")
    return {"type": "file", "sha256": digest(p), "size": st.st_size,
            "mode": stat.S_IMODE(st.st_mode) & 0o777}

def selected(root):
    for dirname in (INSTALL, "Headers"):
        d = root / dirname
        require(d.is_dir() and not d.is_symlink(), f"Missing assembly tree: {dirname}")
        for p in sorted(d.rglob("*")):
            if p.is_symlink() or not p.is_dir():
                yield p
    for name in CMARK_FILES:
        p = root / name
        require(p.is_file() and not p.is_symlink(), f"Missing CMark archive: {name}")
        yield p

def ensure_links(root, paths):
    # Every symlink must ultimately reach another selected file or directory.
    files = set(paths)
    dirs = {str(parent) for name in files for parent in relative(name).parents}
    for name in files:
        p = root / relative(name)
        if p.is_symlink():
            target = p.resolve(strict=True)
            require(target.is_relative_to(root), f"Symlink escapes assembly root: {name}")
            rel = target.relative_to(root).as_posix()
            require(rel in files or rel in dirs, f"Symlink targets excluded input: {name}")

def copy(p, q, rec):
    q.parent.mkdir(parents=True, exist_ok=True)
    require(not q.exists() and not q.is_symlink(), f"Duplicate assembly path: {q}")
    if rec["type"] == "symlink":
        q.symlink_to(rec["target"])
    else:
        shutil.copyfile(p, q)
        q.chmod(rec["mode"])
        require(record(q) == rec, f"Copied bytes/mode differ: {q}")

def provenance(root, release, report, pin):
    require(digest(release) == pin, "Release manifest pin mismatch")
    m = json.loads(release.read_text())
    v = json.loads(report.read_text())
    require(m["kind"] == "completed-toolchain-candidate" and m["production_approved"] is False,
            "Expected a non-production candidate")
    require(m["host_platform"] == "iphoneos" and m["architecture"] == "arm64"
            and m["compiler_deployment_floor"] == "17.0", "Wrong compiler host")
    assets = [x for x in m["assets"] if x["name"] == "verification-report.json"]
    require(len(assets) == 1 and assets[0]["sha256"] == digest(report), "Verification report not pinned by release")
    require(v["status"] == PASSED and m["verification"] == PASSED, "Compiler verification incomplete")
    require(v["device_execution"] == "not tested" and v["full_nyxian_abi"] == "not tested",
            "Unexpected verification claims")
    require(digest(root / "SwiftToolchain.zip") == v["toolchain_zip_sha256"], "Toolchain ZIP differs")
    archive = root / relative(v["archive"])
    require(archive.resolve().is_relative_to(root / "LLVM.xcframework"), "Wrong verified archive path")
    require(digest(archive) == v["archive_sha256"], "Verified XCFramework differs")
    return {"release_manifest_sha256": pin, "release_tag": m["tag"], "commit": m["commit"],
            "compiler_deployment_floor": m["compiler_deployment_floor"],
            "sources": m["sources"], "build_environment": m["build_environment"],
            "config_sha256": m["config_sha256"], "backend_profile": m["backend_profile"],
            "language_service_profile": m["language_service_profile"],
            "effective_preset_sha256": m["effective_preset_sha256"],
            "verification_report_sha256": digest(report)}

def capture(root, out, cohort):
    root = root.resolve()
    out = out.resolve()
    require(not out.exists() and not out.is_relative_to(root), "Snapshot must be a new directory outside build workspace")
    files = list(selected(root))
    paths = [p.relative_to(root).as_posix() for p in files]
    ensure_links(root, paths)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".component-") as td:
        tmp = Path(td) / "snapshot"
        tmp.mkdir()
        components = {g: {} for g in GROUPS}
        for p, name in zip(files, paths):
            g = group(name)
            rec = record(p)
            copy(p, tmp / g / relative(name), rec)
            components[g][name] = rec
        require(all(components.values()), "One or more required component groups are empty")
        manifest = {"schema": 1, "kind": "single-cohort-assembly-inputs", "cohort": cohort,
                    "components": components, "device_execution": "not tested"}
        (tmp / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
        verify(tmp, digest(tmp / "manifest.json"))
        tmp.rename(out)
    return digest(out / "manifest.json")

def verify(store, pin):
    store = store.resolve()
    require(digest(store / "manifest.json") == pin, "Snapshot manifest pin mismatch")
    m = json.loads((store / "manifest.json").read_text())
    require(m["schema"] == 1 and m["kind"] == "single-cohort-assembly-inputs"
            and m["device_execution"] == "not tested", "Invalid snapshot manifest")
    require(set(m["components"]) == set(GROUPS), "Unexpected component groups")
    allnames = set()
    for g in GROUPS:
        directory = store / g
        require(directory.is_dir() and not directory.is_symlink(), f"Missing component: {g}")
        items = m["components"][g]
        require(items, f"Empty component: {g}")
        actual = {p.relative_to(directory).as_posix() for p in directory.rglob("*") if p.is_symlink() or not p.is_dir()}
        require(actual == set(items), f"Component inventory differs: {g}")
        for name, rec in items.items():
            require(group(name) == g and name not in allnames, f"Wrong/duplicate component path: {name}")
            p = directory / relative(name)
            require(record(p) == rec, f"Component bytes, mode or symlink differ: {name}")
            allnames.add(name)
    for name in allnames:
        require(not any(str(p) in allnames for p in relative(name).parents), f"File/symlink ancestor conflict: {name}")
    require(set(CMARK_FILES) <= allnames, "Missing CMark inputs")
    return m

def restore(store, out, pin):
    store, out = store.resolve(), out.resolve()
    require(not out.exists() and not out.is_relative_to(store), "Restore requires a new directory outside snapshot")
    m = verify(store, pin)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".restore-") as td:
        tmp = Path(td) / "restored"
        tmp.mkdir()
        paths = []
        for g, files in m["components"].items():
            for name, rec in files.items():
                copy(store / g / relative(name), tmp / relative(name), rec)
                paths.append(name)
        ensure_links(tmp, paths)
        tmp.rename(out)
    return m["cohort"]

def test():
    def put(p, data):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    def reject(fn):
        try:
            fn()
        except (ValueError, OSError, RuntimeError):
            return
        raise AssertionError("Expected component validation failure")
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        root, store, out = base/"build", base/"store", base/"out"
        for name in (INSTALL+"/lib/libLLVMCore.a", INSTALL+"/lib/libswiftFrontend.a",
                     INSTALL+"/bin/swiftc", "Headers/llvm-c/Core.h", *CMARK_FILES):
            put(root/name, name.encode())
        (root/INSTALL/"bin/swiftc").chmod(0o755)
        (root/INSTALL/"bin/swift").symlink_to("swiftc")
        (root/INSTALL/"lib/alias.a").symlink_to("libLLVMCore.a")
        pin = capture(root, store, {"fixture": True})
        restore(store, out, pin)
        for p in selected(root):
            assert record(out/p.relative_to(root)) == record(p)
        reject(lambda:restore(store, base/"wrong", "0"*64))
        reject(lambda:restore(store, out, pin))
        target = store/"llvm-clang-lld"/INSTALL/"lib/libLLVMCore.a"
        target.write_bytes(b"tampered")
        reject(lambda:restore(store, base/"tamper", pin))
        assert not (base/"tamper").exists()
        (root/INSTALL/"bin/escape").symlink_to("../../../../outside")
        reject(lambda:capture(root, base/"escape-store", {}))
        reject(lambda:relative("../outside"))
    print("Component snapshot, pinned restore, collision and tamper fixtures passed.")

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("capture","verify","restore","test"))
    p.add_argument("--root", type=Path)
    p.add_argument("--store", type=Path)
    p.add_argument("--output", type=Path)
    p.add_argument("--release", type=Path)
    p.add_argument("--report", type=Path)
    p.add_argument("--pin")
    a = p.parse_args()
    try:
        if a.mode == "test":
            test()
        elif a.mode == "capture":
            require(all((a.root,a.store,a.release,a.report,a.pin)), "capture requires root, store, release, report and release pin")
            print("Snapshot manifest SHA-256: "+capture(a.root, a.store, provenance(a.root.resolve(),a.release,a.report,a.pin)))
        elif a.mode == "verify":
            require(a.store and a.pin, "verify requires store and snapshot pin")
            verify(a.store,a.pin)
            print("Snapshot contents verified.")
        else:
            require(a.store and a.output and a.pin, "restore requires store, output and snapshot pin")
            restore(a.store,a.output,a.pin)
            print("Assembly inputs restored; no compiler build executed.")
    except (ValueError,OSError,KeyError,TypeError,RuntimeError) as e:
        p.exit(1, f"Component operation failed: {e}\n")

if __name__ == "__main__":
    main()
