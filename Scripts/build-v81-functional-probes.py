#!/usr/bin/env python3
"""Reuse signed-device-tested V80 payloads (unsigned originals); no Apple SDK exported."""
import hashlib,json,os,plistlib,shutil,subprocess,tarfile,zipfile
from pathlib import Path,PurePosixPath
repo="GhaintBadhan/LLVM-On-iOS_Extended"
root=Path(os.environ["RUNNER_TEMP"])/"v81-probes"; root.mkdir()
out=root/"output";out.mkdir()
def need(ok,msg):
    if not ok: raise RuntimeError(msg)
def sha(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def run(*a):return subprocess.check_output(a,text=True)
release=json.loads(run("gh","api",f"repos/{repo}/releases/471530029"))
need(release["draft"] and release["tag_name"]=="v4-assembly-47700255990-1","wrong draft")
assets={a["id"]:a for a in release["assets"]}
def get(aid,size,pin):
    a=assets[aid]
    need(a["state"]=="uploaded" and a["digest"]=="sha256:"+pin and a["size"]==size,"asset mismatch")
    p=root/Path(a["name"]).name
    with p.open("wb") as f:subprocess.run(["gh","api","-H","Accept: application/octet-stream",f"repos/{repo}/releases/assets/{aid}"],stdout=f,check=True)
    need(p.stat().st_size==size and sha(p)==pin,"download mismatch")
    return p
def extract(p,folder):
    folder.mkdir()
    with tarfile.open(p) as t:t.extractall(folder,filter="data")
def restore(aid,size,pin,key):
    p=get(aid,size,pin);folder=root/("app-"+key);folder.mkdir()
    # ditto preserves framework symlinks and mode bits from the tested V80 IPA.
    with zipfile.ZipFile(p) as z:
        need(z.testzip() is None and all(not PurePosixPath(n).is_absolute() and ".." not in PurePosixPath(n).parts for n in z.namelist()),"IPA path/integrity")
    subprocess.run(["ditto","-x","-k",str(p),str(folder)],check=True)
    apps=list((folder/"Payload").glob("*.app"));need(len(apps)==1,"unexpected IPA")
    app=apps[0]
    info=plistlib.loads((app/"Info.plist").read_bytes());info["CFBundleIdentifier"]="org.nyxian.probe.v81."+key.lower();info["CFBundleDisplayName"]="V81-"+key;info["CFBundleName"]="V81-"+key;info["CFBundleVersion"]="2"
    (app/"Info.plist").write_bytes(plistlib.dumps(info))
    return folder,app
def pack(folder,app,key):
    p=out/("V81-"+key+"-unsigned.ipa")
    need("arm64" in run("xcrun","lipo","-archs",str(app/"Probe")).split(),"probe arch")
    subprocess.run(["ditto","-c","-k","--keepParent",str(folder/"Payload"),str(p)],check=True)
    with zipfile.ZipFile(p) as z:need(z.testzip() is None and "Payload/"+app.name+"/Probe" in z.namelist(),"invalid IPA")
    return {"status":"compiled; device pending","ipa":p.name,"bytes":p.stat().st_size,"sha256":sha(p)}
sdk=run("xcrun","--sdk","iphoneos","--show-sdk-path").strip()
flags=["-target","arm64-apple-ios17.0","-isysroot",sdk,"-fobjc-arc","-fblocks","-Os","-Werror=implicit-function-declaration"]
link=["-framework","UIKit","-framework","Foundation","-Wl,-rpath,@executable_path/Frameworks"]
results={}
folder,app=restore(844238117,50530772,"625b3e91f94c943c15424dec49cf5ea67a6cf5410e04778ce09a059d6fda623d","sourcekit")
candidate=root/"sourcekit-candidate"
extract(get(843736465,46351174,"5afd970c92207d37a2c404bf40403bcb0f1e6ff985efeaa33cbfbd26a9a4f3ed"),candidate)
header=candidate/"include/sourcekitd/sourcekitd.h"
need(header.is_file(),"exact header missing")
m=json.loads((candidate/"candidate-manifest.json").read_text())
need(sha(candidate/m["binary"])==sha(app/"Frameworks/sourcekitdInProc.framework/sourcekitdInProc"),"SourceKit payload mismatch")
subprocess.run(["xcrun","--sdk","iphoneos","clang",*flags,*link,"-framework","UniformTypeIdentifiers","-I",str(candidate/"include"),"Scripts/v81-sourcekit-semantic.m","-o",str(app/"Probe")],check=True)
results["sourcekit"]=pack(folder,app,"sourcekit")
# Separate processes: never load SwiftPM and SwiftPMDataModel together.
products=[
("PackageDescription",844238118,335413,"396fd3f977d9ef0023e3c4bb81d2522474b4768cf94557b659bd0c29dab4d7ae",843736177,675954,"dd1f04dbfaad9e28a73ddc2f8b1926516960b962297a6cb85a5cdedb0006cf33","PackageDescription","Scripts/v81-manifest-api.swift"),
("SwiftPMDataModel",844238154,7841167,"b510c64a6fb3ead1c1f0fa9c306ec91d6dd4cbad2327c907e8ee460ae8f44eed",843735601,15354871,"297e4340a5980e92501bcb7188242dd98b337ff7dccbd0c79eb5d709371514b1","PackageModel","Scripts/v81-package-model.swift"),
("SwiftPM",844238114,10818482,"9b5989e877a05f277ce5a6aae59b14811258d32448fa4da9ff6f0ab618258bac",843735336,19947702,"74807f7942683f619bfd18f1972b6ac1fcf299c63c24101c23d835e229b4cc0a","PackageModel","Scripts/v81-package-model.swift")]
for key,ipa,isz,ih,archive,asz,ah,module,source in products:
    folder,app=restore(ipa,isz,ih,key)
    dest=root/("modules-"+key);extract(get(archive,asz,ah),dest)
    dylib=app/"Frameworks"/("lib"+key+".dylib")
    candidates=list(dest.rglob(dylib.name))
    need(len(candidates)==1 and sha(candidates[0])==sha(dylib),"candidate bytes differ")
    module_roots=sorted({p.parent for p in dest.rglob("*.swiftmodule") if p.is_dir()}|{p.parent for p in dest.rglob("*.swiftmodule") if p.is_file() and p.name==module+".swiftmodule"})
    need(module_roots,"missing module files")
    args=[a for p in module_roots for a in ("-I",str(p))]
    obj=root/(key+".o");ui=root/(key+"-ui.o")
    cmd=["xcrun","--sdk","iphoneos","swiftc","-target","arm64-apple-ios17.0","-sdk",sdk,"-parse-as-library","-emit-object","-module-name","V81Probe",*args]
    if key=="PackageDescription":cmd+=["-package-description-version","6.0.0"]
    # Host Swift version may not accept producer modules. Do not substitute a different binary.
    log=out/("V81-"+key+"-compile.log")
    with log.open("w") as f:
        f.write("V8.1 "+key+" compile and link against pinned producer module\n")
        f.flush()
        p=subprocess.run([*cmd,source,"-o",str(obj)],stdout=f,stderr=subprocess.STDOUT)
        if p.returncode==0:
            p=subprocess.run(["xcrun","--sdk","iphoneos","clang",*flags,f'-DPROBE_NAME="V81-{key}"',f'-DPROBE_BINARY="{dylib.name}"',"-c","Scripts/v81-swift-api-ui.m","-o",str(ui)],stdout=f,stderr=subprocess.STDOUT)
        if p.returncode==0:
            p=subprocess.run(["xcrun","--sdk","iphoneos","swiftc","-target","arm64-apple-ios17.0","-sdk",sdk,str(obj),str(ui),"-L",str(dylib.parent),"-l"+key,"-framework","UIKit","-framework","Foundation","-Xlinker","-rpath","-Xlinker","@executable_path/Frameworks","-o",str(app/"Probe")],stdout=f,stderr=subprocess.STDOUT)
    with log.open("a") as f: f.write("\nFinal compiler/linker exit code: "+str(p.returncode)+"\n")
    if p.returncode!=0:
        print("::warning::"+key+" functional probe blocked; exact compiler output follows.")
        print(log.read_text(errors="replace")[-12000:])
        results[key]={"status":"blocked: compile/link against exact producer modules failed","log":log.name}
        continue
    need("@rpath/"+dylib.name in run("xcrun","otool","-L",str(app/"Probe")),"probe did not link candidate")
    results[key]=pack(folder,app,key)
report={"scope":"functional device candidates; not IDE integration","results":results,"clangd":"unchanged EXECUTE binary; iOS launch/transport not certified","full_manifest_execution":"not implemented; API tests are compiled fixtures, not runtime Package.swift evaluator","production_approved":False}
(out/"V81-Functional-Probe-Report.json").write_text(json.dumps(report,indent=2)+"\n")
print(json.dumps({k:v["status"] for k,v in results.items()},indent=2))
