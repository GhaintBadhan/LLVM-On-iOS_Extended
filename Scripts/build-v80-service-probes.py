#!/usr/bin/env python3
"""Verify original V4 candidate bytes and build isolated, unsigned iOS probes.
No private Nyxian source, SDK redistribution, or production integration."""
import hashlib, json, os, plistlib, re, shutil, subprocess, tarfile, zipfile
from pathlib import Path, PurePosixPath

repo="GhaintBadhan/LLVM-On-iOS_Extended"
root=Path(os.environ["RUNNER_TEMP"])/"v80-probes"
root.mkdir()
out=root/"output"; out.mkdir()
release_id=471530029
def need(ok,msg):
    if not ok: raise RuntimeError(msg)
def run(*args): return subprocess.check_output(args,text=True)
def digest(p):
    with p.open("rb") as f: return hashlib.file_digest(f,"sha256").hexdigest()
def api(path): return json.loads(run("gh","api",path))
def fetch(rid,tag,aid,name,size,pin):
    r=api(f"repos/{repo}/releases/{rid}")
    need(r["draft"] and r["tag_name"]==tag,"Expected pinned draft")
    a=[a for a in r["assets"] if a["id"]==aid]
    need(len(a)==1 and a[0]["name"]==name and a[0]["state"]=="uploaded" and a[0]["size"]==size and a[0]["digest"]=="sha256:"+pin,"Remote asset mismatch: "+name)
    p=root/name
    with p.open("wb") as f:
        subprocess.run(["gh","api","-H","Accept: application/octet-stream",f"repos/{repo}/releases/assets/{aid}"],stdout=f,check=True)
    need(p.stat().st_size==size and digest(p)==pin,"Downloaded asset mismatch: "+name)
    return p
tag="v4-assembly-47700255990-1"
report=json.loads(fetch(release_id,tag,842526680,"assembly-report.json",39367,"1ac0c6394eef1aa77622feef1e54e75d1b0ab0574e421e7fdca50690382b52a9").read_text())
need("pinned inputs verified" in report["status"] and not report.get("binary_validation_errors"),"Original assembly gate")
need(report["native_execution"]=="not tested" and not report["production_approved"],"Unexpected original certification")
inputs={
"sourcekit":(843736465,"v4-sourcekit-47687064794-1--V4-sourcekit-candidate.tar.gz",46351174,"5afd970c92207d37a2c404bf40403bcb0f1e6ff985efeaa33cbfbd26a9a4f3ed"),
"clangd":(843737417,"v4-clangd-47689205325-1--V4-clangd-candidate.tar.gz",19158716,"b152d58460133002de2da35ee917b50da44e5b4cc32003db5640c28e65c90d06"),
"PackageDescription":(843736177,"v4-swiftpm-47692741193-1--V4-SwiftPM-PackageDescription.tar.gz",675954,"dd1f04dbfaad9e28a73ddc2f8b1926516960b962297a6cb85a5cdedb0006cf33"),
"SwiftPMDataModel":(843735601,"v4-swiftpm-47695663972-1--V4-SwiftPM-SwiftPMDataModel.tar.gz",15354871,"297e4340a5980e92501bcb7188242dd98b337ff7dccbd0c79eb5d709371514b1"),
"SwiftPM":(843735336,"v4-swiftpm-47695663972-1--V4-SwiftPM-SwiftPM.tar.gz",19947702,"74807f7942683f619bfd18f1972b6ac1fcf299c63c24101c23d835e229b4cc0a")}
def extract(p,dst):
    dst.mkdir()
    with tarfile.open(p) as t:
        for m in t.getmembers():
            n=PurePosixPath(m.name)
            need(not n.is_absolute() and ".." not in n.parts,"Unsafe tar path")
        t.extractall(dst,filter="data")
def validate(p,key,kind):
    info=report["binary_inventory"][key]
    need(digest(p)==info["sha256"],"Producer binary differs: "+key)
    need(run("xcrun","lipo","-archs",str(p)).split()==["arm64"],"Expected thin arm64")
    need(re.search(r"\b"+kind+r"\b",run("xcrun","otool","-hv",str(p))),"Wrong Mach-O filetype")
    need(re.search(r"(?m)^\s*platform\s+IOS\s*$",run("xcrun","vtool","-show-build",str(p))),"Wrong device platform")
    return info
binaries={}
for key,record in inputs.items():
    p=fetch(release_id,tag,*record)
    dest=root/key
    extract(p,dest)
    if key in ("sourcekit","clangd"):
        m=json.loads((dest/"candidate-manifest.json").read_text())
        rel=PurePosixPath(m["binary"])
        need(not rel.is_absolute() and ".." not in rel.parts,"Invalid manifest binary")
        binary=dest/rel
    else:
        binary=dest/key/("lib"+key+".dylib")
    validate(binary,key,"EXECUTE" if key=="clangd" else "DYLIB")
    binaries[key]=binary
# Restore only exact producer support dylibs. The ~1GB archive is never embedded.
base=fetch(470985503,"components-47621051890-1",843743436,"15977225899.zip",971256667,"6edf75f9360b2a43f3ddccf6806ec836ebaa0f95387f9e808f8da34302742196")
support=root/"support"; support.mkdir()
with zipfile.ZipFile(base) as z:
    files=[n for n in z.namelist() if not n.endswith("/")]
    need(len(files)==1 and PurePosixPath(files[0]).name=="reassembled-toolchain.tar.gz","Baseline ZIP layout")
    with z.open(files[0]) as f,tarfile.open(fileobj=f,mode="r|gz") as t:
        for m in t:
            n=PurePosixPath(m.name)
            if len(n.parts)==2 and n.parts[0]=="CoreCompilerSupportLibs" and n.suffix==".dylib":
                need(m.isfile() and not (support/n.name).exists(),"Unexpected support entry")
                with t.extractfile(m) as f2,(support/n.name).open("wb") as dest: shutil.copyfileobj(f2,dest)
base.unlink()
expected={"lib_CompilerSwift"+s+".dylib" for s in ("BasicFormat","CompilerPluginMessageHandling","Diagnostics","IDEUtils","IfConfig","LexicalLookup","Operators","Parser","ParserDiagnostics","Syntax","SyntaxBuilder","SyntaxMacroExpansion","SyntaxMacros","WarningControl")}
need({p.name for p in support.iterdir()}==expected,"Support cohort mismatch")
for p in support.iterdir():
    need("arm64" in run("xcrun","lipo","-archs",str(p)).split(),"Support library arch")
sdk=run("xcrun","--sdk","iphoneos","--show-sdk-path").strip()
source=Path("Scripts/v80-service-probe.m").resolve()
results={}
for key in ("sourcekit","PackageDescription","SwiftPMDataModel","SwiftPM"):
    name="V80-"+key
    folder=root/("package-"+key)
    app=folder/"Payload"/(name+".app")
    frameworks=app/"Frameworks"; frameworks.mkdir(parents=True)
    if key=="sourcekit":
        fw=next((p for p in binaries[key].parents if p.name=="sourcekitdInProc.framework"),None)
        need(fw is not None,"Expected SourceKit framework")
        shutil.copytree(fw,frameworks/fw.name,symlinks=True)
        rel=(Path(fw.name)/binaries[key].relative_to(fw)).as_posix()
        for p in support.iterdir(): shutil.copy2(p,frameworks/p.name)
        loads=report["binary_inventory"][key]["loads"]
        need({x.removeprefix("@rpath/") for x in loads if x.startswith("@rpath/")}<=expected,"SourceKit missing bundled dependency")
        headers=root/"sourcekit"/"include"
        need((headers/"sourcekitd/sourcekitd.h").is_file(),"SourceKit header missing")
        include=["-I",str(headers)]
    else:
        rel=binaries[key].name
        shutil.copy2(binaries[key],frameworks/rel)
        need(all(x.startswith(("/usr/lib/","/System/Library/")) for x in report["binary_inventory"][key]["loads"]),"Unresolved non-system SwiftPM load")
        include=[]
    info={"CFBundleIdentifier":"org.nyxian.probe.v80."+key.lower(),"CFBundleExecutable":"Probe","CFBundleName":name,"CFBundleDisplayName":name,"CFBundlePackageType":"APPL","CFBundleShortVersionString":"1.0","CFBundleVersion":"1","MinimumOSVersion":"17.0","CFBundleSupportedPlatforms":["iPhoneOS"],"UIDeviceFamily":[1,2],"UILaunchScreen":{},"UIApplicationSceneManifest":{"UIApplicationSupportsMultipleScenes":False,"UISceneConfigurations":{"UIWindowSceneSessionRoleApplication":[{"UISceneConfigurationName":"Default","UISceneDelegateClassName":"ProbeScene"}]}}}
    (app/"Info.plist").write_bytes(plistlib.dumps(info))
    subprocess.run(["xcrun","--sdk","iphoneos","clang","-target","arm64-apple-ios17.0","-isysroot",sdk,"-fobjc-arc","-fblocks","-Os","-Werror=implicit-function-declaration","-framework","UIKit","-framework","Foundation","-Wl,-rpath,@executable_path/Frameworks",f'-DPROBE_NAME="{name}"',f'-DPROBE_BINARY="{rel}"',f"-DPROBE_SOURCEKIT={int(key=='sourcekit')}",*include,str(source),"-o",str(app/"Probe")],check=True)
    need("arm64" in run("xcrun","lipo","-archs",str(app/"Probe")).split(),"Invalid probe executable")
    need("@executable_path/Frameworks" in run("xcrun","otool","-l",str(app/"Probe")),"Missing bundle runpath")
    # Probe must start independently of any optional library.
    need(not any("sourcekitdInProc" in line or "libSwiftPM" in line or "libPackageDescription" in line for line in run("xcrun","otool","-L",str(app/"Probe")).splitlines()[1:]),"Probe accidentally links optional service at startup")
    ipa=out/(name+"-unsigned.ipa")
    subprocess.run(["ditto","-c","-k","--keepParent",str(folder/"Payload"),str(ipa)],check=True)
    with zipfile.ZipFile(ipa) as z:
        need(z.testzip() is None and f"Payload/{name}.app/Probe" in z.namelist(),"IPA integrity")
    results[key]={"ipa":ipa.name,"sha256":digest(ipa),"bytes":ipa.stat().st_size,"device":"not tested","scope":"SourceKit requests" if key=="sourcekit" else "dyld load only"}
result={"status":"host probe packaging passed; device tests pending","probes":results,"clangd":{"status":"producer bytes, arm64 and iOS EXECUTE verified","device_launch":"not tested; supported transport required"},"swiftpm_module_comparisons":report["swiftpm_module_comparisons"],"integration":"none; standalone apps, no SDK or private project source included","sourcekit_support":{p.name:digest(p) for p in support.iterdir()}}
(out/"V80-Service-Probe-Report.json").write_text(json.dumps(result,indent=2)+"\n")
print("Four standalone unsigned probes built. Device loading and service requests remain unverified.")
