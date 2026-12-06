#!/usr/bin/env python3
"""Reassemble one pinned cohort, then rerun applicable producer checks."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

def require(ok,msg):
    if not ok: raise ValueError(msg)

def output(*args):
    return subprocess.check_output(args,text=True).strip()

def run(root,*args):
    subprocess.run(args,cwd=root,check=True)

def reassemble(root,transport,report):
    cohort=json.loads(transport.read_text())["cohort"]
    env=cohort["build_environment"]
    require(output("uname","-m")=="arm64","Apple Silicon runner required")
    for field,cmd in (("xcode",("xcodebuild","-version")),
                      ("iphoneos_sdk",("xcrun","--sdk","iphoneos","--show-sdk-version")),
                      ("iphoneos_sdk_build",("xcrun","--sdk","iphoneos","--show-sdk-build-version"))):
        require(output(*cmd)==env[field],f"Reassembly environment mismatch: {field}")
    require(cohort["compiler_deployment_floor"]=="17.0","Wrong deployment floor")
    profile=cohort["language_service_profile"]
    require(profile in ("off","sourcekit","clangd","both"),"Invalid language service profile")
    # Original producer checks are rerun where inputs exist; never assert that
    # the absent source trees, CMake caches or device have been inspected.
    run(root,"make","package-existing","assemble-existing")
    run(root,"python3","Scripts/verify-toolchain.py","--root",".","--report",str(report))
    run(root,"python3","Scripts/complete-toolchain.py","verify","--root","SwiftToolchain-iphoneos",
        "--archive","SwiftToolchain.zip","--profile",profile,"--report",str(report))
    run(root,"python3","Scripts/target-runtime-audit.py","verify","--root","SwiftToolchain-iphoneos",
        "--archive","SwiftToolchain.zip","--report",str(report))
    run(root,"python3","Scripts/runtime-dependencies.py","verify","--root",".","--profile",profile,"--report",str(report))
    run(root,"python3","Scripts/sdk-platforms.py","verify","--root",".","--report",str(report))
    run(root,"python3","Scripts/swiftpm-compatibility.py","verify","--root",".","--swift",output("xcrun","--find","swift"),"--report",str(report))
    run(root,"bash","Scripts/host-link-probe.sh",".",str(report))
    data=json.loads(report.read_text())
    data["reassembly"]={"status":"applicable producer checks passed","cohort":cohort,
        "source_build_inventory":"inherited provenance; not independently rechecked",
        "native_execution":"not tested","production_approved":False}
    archive=report.parent/"reassembled-toolchain.tar.gz"
    require(not archive.exists(),"Refusing to replace reassembled archive")
    run(root,"tar","-czf",str(archive),"LLVM.xcframework","CoreCompilerSupportLibs","SwiftToolchain.zip")
    h=hashlib.sha256()
    with archive.open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""): h.update(chunk)
    data["reassembly"]["archive_sha256"]=h.hexdigest()
    report.write_text(json.dumps(data,indent=2)+"\n")
    print("Reassembled candidate verified on host; consumer and device tests remain pending.")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--transport",type=Path,required=True)
    p.add_argument("--report",type=Path,required=True)
    a=p.parse_args()
    try: reassemble(a.root.resolve(),a.transport.resolve(),a.report.resolve())
    except (ValueError,OSError,KeyError,subprocess.CalledProcessError) as e:
        p.exit(1,f"Reassembly failed: {e}\n")
if __name__=="__main__": main()
