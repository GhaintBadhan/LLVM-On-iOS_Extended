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

PRODUCTS = ("SwiftPMDataModel", "SwiftPM")
PREVIOUS_PACKAGE_DESCRIPTION = {"run": 47692741193, "archive_sha256": "dd1f04dbfaad9e28a73ddc2f8b1926516960b962297a6cb85a5cdedb0006cf33"}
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
            if p.returncode != 0:
            lines=(audit/log).read_text(errors="replace").splitlines()
            for line in lines[-45:]:
                if len(line)<=1600: print(line,flush=True)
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
              "module_import_compatibility":"not certified",
              "external_swift_compatibility_inputs":report["external_swift_compatibility_inputs"]}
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

def compatibility_libraries(external, sdk, xswiftc, host, chosen, source):
    # The checkpoint deliberately omits the target Swift standard library.
    # Reuse Xcode's iOS compatibility archives as external link inputs,
    # never replace the checkpoint compiler or distribute the archives separately.
    names=("libswiftCompatibility56.a","libswiftCompatibilityPacks.a")
    roots=[external/"iphoneos", xswiftc.parent.parent/"lib/swift/iphoneos",
           Path(sdk)/"usr/lib/swift", external]
    dest=tmp/"swiftpm-compatibility-inputs"
    dest.mkdir()
    records={}
    for name in names:
        candidates=[]
        for directory in roots:
            for p in (directory/name,directory/"arm64"/name):
                if p.is_file() and p.resolve() not in candidates: candidates.append(p.resolve())
        require(candidates,"External iOS compatibility archive not found: "+name)
        selected=None
        for p in candidates:
            try:
                run(["xcrun","lipo","-verify_arch","arm64",p])
                meta=run(["xcrun","otool","-arch","arm64","-l",p])
                platforms=re.findall(r"(?m)^\s*platform\s+(\S+)\s*$",meta)
                legacy=re.findall(r"(?m)^\s*cmd\s+(LC_VERSION_MIN_\S+)\s*$",meta)
                require(platforms or legacy,"No archive platform metadata")
                require(all(x.upper() in {"IOS","2","IPHONEOS"} for x in platforms),"Non-iOS archive platform")
                require(all(x=="LC_VERSION_MIN_IPHONEOS" for x in legacy),"Non-iOS archive legacy platform")
                if name=="libswiftCompatibility56.a":
                    symbols=run(["xcrun","nm","-arch","arm64","-gUj",p]).splitlines()
                    require("__swift_FORCE_LOAD_$_swiftCompatibility56" in symbols,"Missing required compatibility symbol")
                selected=p
                break
            except (ValueError,OSError) as e:
                print("Rejected compatibility archive:",p,e,flush=True)
        require(selected is not None,"No suitable iOS ARM64 compatibility archive: "+name)
        shutil.copy2(selected,dest/name)
        require(digest(selected)==digest(dest/name),"Compatibility archive staging mismatch")
        records[name]={"source":str(selected),"sha256":digest(selected),"bytes":selected.stat().st_size,
                       "platform":"iOS ARM64 slice checked"}
    report["external_swift_compatibility_inputs"]=records
    save()
    # Force the very symbol that failed in run 78. Check the same compiler,
    # target, and search directory used in the subsequent package build.
    probe=tmp/"swiftpm-compatibility-probe"
    linkmap=audit/"compatibility-probe.map"
    symbol="__swift_FORCE_LOAD_$_swiftCompatibility56"
    run([host,"-target",TRIPLE,"-sdk",sdk,*chosen,"-L",dest,
         "-lswiftCompatibility56","-lswiftCompatibilityPacks",
         "-Xlinker","-u","-Xlinker",symbol,
         "-Xlinker","-map","-Xlinker",linkmap,source,"-o",probe],
        log="compatibility-link-probe.log")
    platform(probe,"IOS")
    require(symbol in run(["xcrun","nm","-gUj",probe]).splitlines(),"Compatibility probe symbol was not defined")
    require(str(dest/"libswiftCompatibility56.a") in linkmap.read_text(),"Probe did not link staged compatibility archive")
    report["compatibility_probe"]="required symbol resolved from validated external archive; device execution pending"
    save()
    return dest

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
    compatibility=compatibility_libraries(external,sdk,xswiftc,host,chosen,source)
    report["previous_package_description"]=PREVIOUS_PACKAGE_DESCRIPTION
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
    args+=["-Xlinker","-L"+str(compatibility)]
    for product in PRODUCTS:
        try:
            log=product+"-build.log"
            linkmap=audit/(product+"-link.map")
            run([*args,"--product",product,"--verbose","-Xlinker","-map","-Xlinker",str(linkmap)],env,log=log)
            commands=(audit/log).read_text(errors="replace")
            require(str(host) in commands or str(host.parent/"swift-frontend") in commands,
                    "Build log does not establish the restored compiler was invoked")
            require(TRIPLE in commands,"Expected target triple absent from build log")
            require(not re.search(r"Could not find or use auto-linked library [^\n]*swiftCompatibility",commands),"Compatibility autolink warning remains")
            require(linkmap.is_file() and str(compatibility/"libswiftCompatibility56.a") in linkmap.read_text(),"Product link map does not establish compatibility archive use")
            bin_dir=Path(run([*args,"--show-bin-path"],env)).resolve()
            require(bin_dir.is_relative_to(scratch.resolve()),"Build output escapes isolated scratch")
            undefined=run(["xcrun","nm","-u",bin_dir/("lib"+product+".dylib")])
            require("__swift_FORCE_LOAD_$_swiftCompatibility56" not in undefined,"Compatibility symbol remains unresolved")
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
