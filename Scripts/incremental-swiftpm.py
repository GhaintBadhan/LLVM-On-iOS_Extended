#!/usr/bin/env python3
"""Experimental iOS SwiftPM library cross-build, reusing a verified host Swift compiler.
The Xcode SwiftPM executable and manifest evaluator run on macOS only. They are
not shipped and do not establish native Package.swift execution on iOS.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile

PRODUCTS = ("PackageDescription", "SwiftPMDataModel", "SwiftPM")
TAG = "swift-6.4.2-RELEASE"
TRIPLE = "arm64-apple-ios17.0"
SWIFT = "83eb12448e4323abbf81b0153dced2faff02d22f"
LLVM = "fb5f84d903a3b4e7aea15cd5666598a46f56c833"
SWIFTPM = "8054c59f07a9c8cc8e67b3ec57870710c7154854"
tmp = Path(os.environ["RUNNER_TEMP"])
root = Path(".compiler-workspace").resolve()
audit = tmp / "swiftpm-audit"
report = {"status": "pending", "target": TRIPLE, "products": {},
          "device_execution": "not tested", "native_manifest_execution": "not implemented",
          "dependency_closure": "not certified", "checkpoint": os.environ["CHECKPOINT_TAG"]}

def require(ok, message):
    if not ok:
        raise ValueError(message)

def run(args, env=None, log=None):
    args = list(map(str, args))
    print("+", " ".join(args), flush=True)
    if log is not None:
        with (audit/log).open("w") as f:
            p = subprocess.run(args, env=env, stdout=f, stderr=subprocess.STDOUT)
        require(p.returncode == 0, f"Command failed ({p.returncode}); see {log}")
        return ""
    p = subprocess.run(args, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    require(p.returncode == 0, f"Command failed ({p.returncode}): {p.stderr[-4000:]}")
    return p.stdout.strip()

def save():
    (audit/"report.json").write_text(json.dumps(report,indent=2)+"\n")

def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()

def platform(path, kind):
    require(run(["xcrun","lipo","-archs",path]).split() == ["arm64"], "Not thin ARM64: "+str(path))
    info=run(["xcrun","vtool","-show-build",path])
    require(re.search(r"(?m)^\s*platform\s+"+kind+r"\s*$",info), "Wrong platform: "+str(path))
    if kind=="IOS":
        floors=re.findall(r"(?m)^\s*minos\s+(\d+(?:\.\d+)*)",info)
        require(len(floors)==1, "Missing or ambiguous deployment floor: "+str(path))
        version=tuple(map(int,floors[0].split(".")))
        require(0 < version[0] and (version+(0,0))[:3] <= (17,0,0), "iOS deployment floor exceeds 17.0")
    return info

def provenance():
    pins={}
    for p in sorted(root.iterdir()):
        if p.is_dir() and (p/".git").exists():
            pins[p.name]={"commit":run(["git","-C",p,"rev-parse","HEAD"]),
                          "tracked_diff_sha256": hashlib.sha256(subprocess.check_output(
                              ["git","-C",str(p),"diff","--binary","HEAD"])).hexdigest()}
    for name,pin in (("swift",SWIFT),("llvm-project",LLVM),("swiftpm",SWIFTPM)):
        require(pins.get(name,{}).get("commit")==pin,"Source revision mismatch: "+name)
    report["sources"]=pins
    require((root/"swiftpm/Package.swift").is_file(),"SwiftPM package manifest missing")

def graph_check(graph):
    require(isinstance(graph,dict) and isinstance(graph.get("path"),str),"Malformed dependency graph")
    p=Path(graph["path"]).resolve(strict=True)
    require(p.is_relative_to(root) and len(p.relative_to(root).parts)==1
            and (p/".git").exists(), "Dependency is not a tracked checkpoint sibling: "+str(p))
    require(p.name in report["sources"], "Dependency provenance missing: "+p.name)
    for child in graph.get("dependencies",[]):
        graph_check(child)

def copy_tree(source,dest):
    for p in source.rglob("*"):
        if p.is_symlink():
            require(p.resolve(strict=True).is_relative_to(source.resolve()),"External output symlink: "+str(p))
    shutil.copytree(source,dest,symlinks=True)

def package_product(product,bin_dir):
    lib=bin_dir/("lib"+product+".dylib")
    require(lib.is_file() and not lib.is_symlink(),"Expected dynamic product missing: "+str(lib))
    kind=run(["xcrun","otool","-hv",lib])
    require(re.search(r"\bDYLIB\b",kind),"Product is not a dylib")
    info=platform(lib,"IOS")
    deps=run(["xcrun","otool","-L",lib])
    for line in deps.splitlines()[1:]:
        name=line.strip().split(" (",1)[0]
        require(name.startswith(("/usr/lib/","/System/Library/","@rpath/","@loader_path/","@executable_path/")),
                "Build-host or unsupported load path: "+name)
        require(not any(x in name for x in ("/Users/runner/","/Applications/Xcode",".compiler-workspace")),name)
    dest=tmp/("swiftpm-product-"+product)
    dest.mkdir()
    shutil.copy2(lib,dest/lib.name)
    modules=bin_dir/"Modules"
    require(modules.is_dir() and any(modules.rglob("*.swiftmodule")),"No compiled module metadata")
    copy_tree(modules,dest/"Modules")
    for p in sorted(bin_dir.glob("*.bundle")):
        if p.is_dir(): copy_tree(p,dest/p.name)
    (dest/"platform.txt").write_text(info+"\n")
    (dest/"dependencies.txt").write_text(deps+"\n")
    records={}
    for p in sorted(dest.rglob("*")):
        rel=p.relative_to(dest).as_posix()
        if p.is_symlink(): records[rel]={"symlink":os.readlink(p)}
        elif p.is_file(): records[rel]={"sha256":digest(p),"bytes":p.stat().st_size}
    manifest={"product":product,"files":records,"compiler":report["target_compiler"],
              "swift_revision":SWIFT,"swiftpm_revision":SWIFTPM,"target":TRIPLE,
              "native_execution":"not tested","dependency_closure":"not certified",
              "module_import_compatibility":"not certified"}
    (dest/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")
    archive=tmp/("V4-SwiftPM-"+product+".tar.gz")
    partial=archive.with_suffix(".partial")
    with tarfile.open(partial,"w:gz",compresslevel=6) as t:
        t.add(dest,arcname=product)
    with tarfile.open(partial,"r:gz") as t:
        entries={m.name:m for m in t.getmembers()}
        for name,r in records.items():
            m=entries[product+"/"+name]
            if "symlink" in r:
                require(m.issym() and m.linkname==r["symlink"],"Archive symlink mismatch")
            else:
                require(m.isfile() and m.size==r["bytes"],"Archive size mismatch")
                with t.extractfile(m) as f:
                    require(hashlib.file_digest(f,"sha256").hexdigest()==r["sha256"],"Archive digest mismatch")
    partial.rename(archive)
    return {"status":"native library cross-built and static checks passed","archive":archive.name,
            "archive_sha256":digest(archive),"bytes":archive.stat().st_size,
            "binary_sha256":digest(lib),"module_inventory":"present; import verification pending"}

def main():
    save()
    provenance()
    host=root/"build/LLVMClangSwift_iphoneos/swift-macosx-arm64/bin/swiftc"
    require(host.is_file() and os.access(host,os.X_OK),"Matching host swiftc missing in checkpoint")
    platform(host,"MACOS")
    version=run([host,"--version"])
    require(re.search(r"Swift version 6\.4\.2(?:\s|\(|$)",version),"Checkpoint host Swift is not exactly 6.4.2: "+version)
    xswift=Path(run(["xcrun","--find","swift"]))
    xswiftc=Path(run(["xcrun","--find","swiftc"]))
    sdk=run(["xcrun","--sdk","iphoneos","--show-sdk-path"])
    report["target_compiler"]={"path":str(host),"version":version,"sha256":digest(host.resolve())}
    report["host_scheduler"]={"path":str(xswift),"version":run([xswift,"--version"]),
                              "manifest_compiler":str(xswiftc),"role":"macOS-only build scheduling and manifest evaluation"}
    report["sdk"]=run(["xcrun","--sdk","iphoneos","--show-sdk-version"])
    save()
    # The completed compiler checkpoint is a tools-only build. The SDK and
    # Xcode's external runtime resource directory may be needed for target imports.
    # Test both choices using the exact restored compiler; never replace that compiler.
    info=json.loads(run([xswiftc,"-print-target-info","-target",TRIPLE,"-sdk",sdk]))
    external=Path(info["paths"]["runtimeResourcePath"]).resolve()
    require(external.is_dir(),"External Swift runtime resource path unavailable")
    source=audit/"target-probe.swift"
    source.write_text("import Foundation\nlet answer = URL(string: \"https://example.invalid\") != nil ? 42 : 0\nprint(answer)\n")
    probe=tmp/"swiftpm-target-probe"
    chosen=None
    for label,flags in (("checkpoint-default",[]),("external-Xcode-runtime-resources",["-resource-dir",str(external)])):
        try:
            run([host,"-target",TRIPLE,"-sdk",sdk,*flags,source,"-o",probe],log=label+"-probe.log")
            platform(probe,"IOS")
            chosen=flags
            report["target_resource_probe"]={"status":"compile and link passed","resource_mode":label,
                                             "flags":flags,"device_execution":"not tested"}
            break
        except (ValueError,OSError) as e:
            print(label,":",e,flush=True)
    require(chosen is not None,"Exact compiler failed iOS Foundation compile/link probe; inspect both logs")
    save()
    env=dict(os.environ,SWIFTCI_USE_LOCAL_DEPS="1",SWIFT_EXEC=str(host),SWIFT_EXEC_MANIFEST=str(xswiftc))
    # Keep the Xcode manifest resources on macOS. These are never copied into the candidate.
    pm=xswiftc.parent.parent/"lib/swift/pm"
    if pm.is_dir(): env["SWIFTPM_CUSTOM_LIBS_DIR"]=str(pm)
    scratch=tmp/"swiftpm-scratch"
    common=["--package-path",str(root/"swiftpm"),"--scratch-path",str(scratch)]
    graph=json.loads(run([xswift,"package",*common,"show-dependencies","--format","json"],env))
    (audit/"dependency-graph.json").write_text(json.dumps(graph,indent=2)+"\n")
    graph_check(graph)
    report["graph_status"]="all resolved packages in tracked checkpoint siblings"
    save()
    args=[xswift,"build",*common,"--triple",TRIPLE,"--sdk",sdk,
          "--build-system","native","--jobs","3","-c","release"]
    for flag in chosen: args+=["-Xswiftc",flag]
    for product in PRODUCTS:
        try:
            log=product+"-build.log"
            run([*args,"--product",product,"--verbose"],env,log=log)
            commands=(audit/log).read_text(errors="replace")
            require(str(host) in commands or str(host.parent/"swift-frontend") in commands,
                    "Build log does not establish the restored compiler was invoked")
            require(TRIPLE in commands,"Expected target triple absent from build log")
            bin_dir=Path(run([*args,"--show-bin-path"],env)).resolve()
            require(bin_dir.is_relative_to(scratch.resolve()),"Build output escapes isolated scratch")
            report["products"][product]=package_product(product,bin_dir)
        except (ValueError,OSError,subprocess.CalledProcessError,tarfile.TarError,KeyError) as e:
            report["products"][product]={"status":"failed","reason":str(e)}
            print(product,":",e,flush=True)
        save()
    passed=sum(v["status"].startswith("native library cross-built") for v in report["products"].values())
    report["status"]="all requested library candidates built" if passed==len(PRODUCTS) else "partial or incomplete native library build"
    report["passed_products"]=passed
    save()
    require(passed==len(PRODUCTS),"One or more SwiftPM library builds failed; successful candidates preserved separately.")

if __name__=="__main__":
    try:
        main()
    except (ValueError,OSError,subprocess.CalledProcessError,KeyError,tarfile.TarError) as e:
        if report["status"]=="pending": report["status"]="blocked or incomplete"
        report["error"]=str(e)
        save()
        print("SwiftPM candidate build:",e,flush=True)
        raise SystemExit(1)
