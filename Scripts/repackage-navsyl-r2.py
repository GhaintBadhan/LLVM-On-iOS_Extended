#!/usr/bin/env python3
"""Upgrade the exact device-verified R1 project archive, without a compiler rebuild."""
import argparse
import hashlib
import json
import pathlib
import plistlib
import zipfile

R1_SHA = "5d9e48596fd19f735dc3ac73792be8cf98c06f9afbd7ee4aa8bbc0d360045cea"
ROOT = "NavsylNativeProbe/"
MANIFEST = ROOT + "Config/package-manifest.json"
SOURCE = ROOT + "Source/main.mm"
CONFIG = ROOT + "Config/Project.plist"
README = ROOT + "README.txt"

def digest(data):
    return hashlib.sha256(data).hexdigest()

def file_digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

def require(ok, message):
    if not ok:
        raise ValueError(message)

def main():
    p = argparse.ArgumentParser()
    p.add_argument("r1", type=pathlib.Path)
    p.add_argument("source", type=pathlib.Path)
    p.add_argument("output", type=pathlib.Path)
    a = p.parse_args()
    require(file_digest(a.r1) == R1_SHA, "R1 archive digest mismatch")
    require(not a.output.exists(), "output exists")
    source = a.source.read_bytes()
    require(b"Navsyl Native Probe R2" in source and b"navsyl_execute(&job" in source,
            "wrong R2 source")
    with zipfile.ZipFile(a.r1) as old:
        names = old.namelist()
        require(len(names) == len(set(names)), "duplicate ZIP members")
        require(all(n.startswith(ROOT) and all(x not in ("", ".", "..")
                for x in n.split("/")) for n in names), "unsafe or unexpected ZIP layout")
        manifest = json.loads(old.read(MANIFEST))
        require(set(names) == {ROOT + k for k in manifest} | {MANIFEST}, "R1 manifest mismatch")
        require(sum(k.startswith("Config/Inputs/Archives/") for k in manifest) == 207,
                "wrong archive count")
        require(sum(k.startswith("Resources/Frameworks/") for k in manifest) == 14,
                "wrong dylib count")
        config = plistlib.loads(old.read(CONFIG))
        require(config["NXProjectFormat"] == "NXAvixR2" and
                config["NXProjectScheme"] == "Application" and
                not config["NXSignMachOWithNyxianEntitlements"], "wrong project format")
        config["NXBundleVersion"] = "2"
        config["NXBundleShortVersion"] = "1.1"
        config["NXBundleInfo"]["CFBundleVersion"] = "2"
        config["NXBundleInfo"]["CFBundleShortVersionString"] = "1.1"
        replacement = {SOURCE: source, CONFIG: plistlib.dumps(config),
                       README: ("Navsyl Native Probe R2 - complete importable project.\n"
                                "Import ZIP directly into Nyxian; export a full build and sign/install.\n"
                                "Run one test per fresh process. Fully close and reopen after each test.\n"
                                "Run C and C++ before link tests. Share results after testing.\n"
                                "SDK-free fixtures only. Compiler inputs are unchanged from verified R1.\n"
                                "Private development test; not a production distribution.\n").encode()}
        with zipfile.ZipFile(a.output, "w", compression=zipfile.ZIP_DEFLATED,
                             compresslevel=3, allowZip64=True) as new:
            for n in names:
                if n == MANIFEST:
                    continue
                data = old.read(n)
                key = n[len(ROOT):]
                require(manifest[key] == {"sha256": digest(data), "size": len(data)},
                        "R1 member digest mismatch: " + key)
                data = replacement.get(n, data)
                new.writestr(n, data)
                manifest[key] = {"sha256": digest(data), "size": len(data)}
            new.writestr(MANIFEST, json.dumps(manifest, indent=2) + "\n")
    with zipfile.ZipFile(a.output) as new:
        require(new.testzip() is None, "output ZIP integrity failed")
        require(set(new.namelist()) == {ROOT + k for k in manifest} | {MANIFEST},
                "output layout mismatch")
        require(new.read(SOURCE) == source, "R2 source mismatch")
        require({n.split("/")[0] for n in new.namelist()} == {ROOT[:-1]}, "not a single project")
        for key, record in manifest.items():
            data = new.read(ROOT + key)
            require(record == {"sha256": digest(data), "size": len(data)}, "output digest mismatch")
    print("Verified single-project ZIP; all 207 archives and 14 dylibs unchanged.")
    print("R2 source SHA-256:", digest(source))
    print("ZIP SHA-256:", file_digest(a.output))

if __name__ == "__main__":
    main()
