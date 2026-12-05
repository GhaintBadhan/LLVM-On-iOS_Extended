#!/usr/bin/env python3
"""Cross-build selected SwiftPM libraries with the macOS host compiler.

This is an experimental producer, not a native manifest executor or package
manager. It deliberately does not invoke the unsupported Darwin SwiftPM
cross-configuration hook in Swift's build-script.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("runtime", HERE / "runtime-dependencies.py")
runtime = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runtime)
PRODUCTS = ("PackageDescription", "SwiftPMDataModel", "SwiftPM")
FLOOR = "17.0"

def require(ok, message):
    if not ok:
        raise ValueError(message)

def run(args, env=None, capture=True):
    print("+", " ".join(map(str, args)), flush=True)
    p = subprocess.run(args, env=env, text=True, stdout=subprocess.PIPE if capture else None,
                       stderr=subprocess.STDOUT if capture else None, check=True)
    return p.stdout.strip() if capture else ""

def provenance(root, tag):
    sources = {}
    for p in sorted(root.iterdir()):
        if p.is_dir() and (p / ".git").exists():
            sources[p.name] = {"commit": run(["git","-C",str(p),"rev-parse","HEAD"]),
                               "tracked_diff_sha256": hashlib.sha256(subprocess.check_output(
                                   ["git","-C",str(p),"diff","--binary","HEAD"])).hexdigest()}
    require({"swift","llvm-project","swiftpm","llbuild","swift-syntax","swift-system","swift-collections",
             "swift-driver","swift-tools-support-core","swift-build"} <= set(sources), "Required source siblings missing")
    actual = sources["swiftpm"]["commit"]
    expected = run(["git","-C",str(root/"swiftpm"),"rev-parse",tag+"^{commit}"])
    require(actual == expected, "SwiftPM source checkout is not the requested release tag")
    versions = json.loads((HERE/"compiler-versions.json").read_text())
    require(tag in versions and all(sources[n]["commit"]==versions[tag][n] for n in ("swift","llvm-project")),
            "Swift/LLVM source revisions differ from the lock")
    return sources

def check_graph(graph, source_root):
    require(isinstance(graph,dict) and isinstance(graph.get("path"),str), "Invalid dependency graph")
    p=Path(graph["path"]).resolve(strict=True)
    require(p.is_relative_to(source_root), f"Dependency outside source workspace: {p}")
    # A checkout in .build/checkouts is not a pre-fetched sibling checkout.
    require(".build" not in p.relative_to(source_root).parts, f"Unexpected resolved checkout: {p}")
    require((p/".git").exists(), f"Dependency is not a tracked sibling checkout: {p}")
    require(len(p.relative_to(source_root).parts)==1, f"Dependency is not a direct sibling: {p}")
    for dep in graph.get("dependencies",[]):
        check_graph(dep,source_root)

def copy_outputs(bin_dir, product, dest):
    lib=bin_dir/("lib"+product+".dylib")
    info=runtime.inspect(lib,runtime.v.MH_DYLIB)
    dest.mkdir(parents=True,exist_ok=False)
    shutil.copy2(lib,dest/lib.name)
    modules=bin_dir/"Modules"
    if modules.is_dir():
        # Keep complete module metadata for inspection; it is compiler-version sensitive.
        shutil.copytree(modules,dest/"Modules",symlinks=True)
    for p in bin_dir.glob("*.bundle"):
        if p.is_dir():
            shutil.copytree(p,dest/p.name,symlinks=True)
    return {"library":lib.name,"sha256":runtime.v.hash_file(lib),
            "load_commands":info,"module_metadata":"present" if modules.is_dir() else "missing",
            "runtime_device_test":"not tested","dependency_closure":"not certified"}

def build(root,out,tag,products):
    root=root.resolve()
    require(not out.exists(),"Use a new output directory")
    out.mkdir(parents=True)
    report={"schema":1,"status":"pending","native_execution":"not tested","product_results":{}}
    rp=out/"report.json"
    def save():
        rp.write_text(json.dumps(report,indent=2)+"\n")
    try:
        report["sources"]=provenance(root,tag)
        swift=run(["xcrun","--find","swift"])
        version=run([swift,"--version"])
        report["host_swift_version"]=version
        expected=re.search(r"swift-(\d+\.\d+\.\d+)-RELEASE",tag).group(1)
        match=re.search(r"Swift version (\d+\.\d+(?:\.\d+)?)",version)
        require(match is not None,"Cannot establish host Swift version")
        norm=lambda s: tuple((list(map(int,s.split(".")))+[0,0])[:3])
        require(norm(match.group(1))==norm(expected),
                f"Host Swift version must match requested release {expected}; found {match.group(1)}")
        sdk=run(["xcrun","--sdk","iphoneos","--show-sdk-path"])
        report["sdk_version"]=run(["xcrun","--sdk","iphoneos","--show-sdk-version"])
        env=dict(os.environ,SWIFTCI_USE_LOCAL_DEPS="1")
        # Use fetched sibling repositories and report graph; no guarantee of a
        # network-isolated host. Refuse dependencies resolved into other paths.
        base=[swift,"package","--package-path",str(root/"swiftpm"),"--scratch-path",str(out/"scratch")]
        graph=json.loads(run(base+["show-dependencies","--format","json"],env))
        check_graph(graph,root)
        report["graph_status"]="resolved dependency paths verified against fetched siblings"
        save()
        args=[swift,"build","--package-path",str(root/"swiftpm"),"--scratch-path",str(out/"scratch"),
              "--triple","arm64-apple-ios"+FLOOR,"--sdk",sdk,"-c","release"]
        for product in products:
            try:
                run(args+["--product",product],env,capture=False)
                bin_dir=Path(run(args+["--show-bin-path"],env))
                report["product_results"][product]=dict(status="cross-built native library",
                    **copy_outputs(bin_dir,product,out/"products"/product))
            except (ValueError,OSError,subprocess.CalledProcessError) as e:
                report["product_results"][product]={"status":"failed","error":str(e)}
            save()
        report["status"]="native library candidates built" if all(x["status"]=="cross-built native library" for x in report["product_results"].values()) else "native library build incomplete"
        save()
        require(report["status"]=="native library candidates built","One or more SwiftPM library builds failed")
    except (ValueError,OSError,subprocess.CalledProcessError,KeyError) as e:
        if report["status"]=="pending":
            report["status"]="failed before product completion"
        report["error"]=str(e)
        save()
        raise

def test():
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        root=Path(td).resolve()
        for name in ("swiftpm","swift-system"):
            (root/name/".git").mkdir(parents=True)
        child={"path":str(root/"swift-system"),"dependencies":[]}
        check_graph({"path":str(root/"swiftpm"),"dependencies":[child]},root)
        for p in (root.parent,root/"swiftpm"/".git"):
            try:
                check_graph({"path":str(p),"dependencies":[]},root)
            except ValueError:
                pass
            else:
                raise AssertionError("Unexpected dependency accepted")
    assert runtime.FLOOR==17<<16
    print("Native SwiftPM dependency provenance fixtures passed; no native build executed.")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode",choices=("build","test"))
    p.add_argument("--workspace",type=Path)
    p.add_argument("--output",type=Path)
    p.add_argument("--tag",default="swift-6.4.0-RELEASE")
    p.add_argument("--product",action="append",choices=PRODUCTS)
    a=p.parse_args()
    try:
        if a.mode=="test":
            test()
        else:
            require(a.workspace is not None and a.output is not None,"Workspace/output required")
            build(a.workspace,a.output.resolve(),a.tag,a.product or list(PRODUCTS))
    except (ValueError,OSError,subprocess.CalledProcessError,KeyError) as e:
        p.exit(1,f"Native SwiftPM experiment failed: {e}\n")

if __name__=="__main__":
    main()
