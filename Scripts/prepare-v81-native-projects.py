#!/usr/bin/env python3
"""Generate independent native Nyxian project fixtures on Linux; no iOS compilation here."""
import hashlib,json,os,plistlib,shutil,subprocess,tarfile,zipfile
from pathlib import Path,PurePosixPath
repo="GhaintBadhan/LLVM-On-iOS_Extended"
root=Path(os.environ["RUNNER_TEMP"])/"v81-native";root.mkdir()
out=root/"output";out.mkdir()
def need(ok,msg):
    if not ok: raise RuntimeError(msg)
def digest(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
r=json.loads(subprocess.check_output(["gh","api",f"repos/{repo}/releases/471530029"]))
need(r["draft"] and r["tag_name"]=="v4-assembly-47700255990-1","wrong release")
assets={a["id"]:a for a in r["assets"]}
def get(aid,size,pin):
    a=assets[aid];need(a["state"]=="uploaded" and a["size"]==size and a["digest"]=="sha256:"+pin,"asset metadata mismatch")
    p=root/Path(a["name"]).name
    with p.open("wb") as f:subprocess.run(["gh","api","-H","Accept: application/octet-stream",f"repos/{repo}/releases/assets/{aid}"],stdout=f,check=True)
    need(p.stat().st_size==size and digest(p)==pin,"asset byte mismatch")
    return p
def extract(p,d):
    d.mkdir()
    with tarfile.open(p) as t:t.extractall(d,filter="data")
def copyfile(src,dst,base):
    p=src.resolve(strict=True);need(p.is_file() and p.is_relative_to(base.resolve()),"invalid input file")
    dst.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,dst)
def step(id,kind,args,inputs,path,product,deps=()):
    return dict(id=id,kind=kind,arguments=args,inputs=inputs,outputs=[dict(path=path,product=product)],dependsOn=list(deps))
def project(key,src,files,swift=None,module=None):
    name="V81Native"+key
    folder=root/name;folder.mkdir()
    for d in ("Config","Source","Resources","Config/Inputs"):
        (folder/d).mkdir(exist_ok=True)
    bid="org.nyxian.probe.v81native."+key.lower()
    info=dict(CFBundleExecutable=name,CFBundleIdentifier=bid,CFBundleName=name,CFBundleDisplayName=name,CFBundleVersion="1",CFBundleShortVersionString="1.0",CFBundlePackageType="APPL",MinimumOSVersion="18.0",UIDeviceFamily=[1,2],CFBundleSupportedPlatforms=["iPhoneOS"],UILaunchScreen={},UIApplicationSceneManifest={"UIApplicationSupportsMultipleScenes":False,"UISceneConfigurations":{"UIWindowSceneSessionRoleApplication":[{"UISceneConfigurationName":"Default","UISceneDelegateClassName":"ProbeScene"}]}})
    config=dict(NXProjectFormat="NXAvixR2",NXProjectScheme="Application",NXExecutable=name,NXDisplayName=name,NXBundleIdentifier=bid,NXOrganizationPrefix="org.nyxian.probe",NXBundleVersion="1",NXBundleShortVersion="1.0",NXDeploymentTarget="18.0",NXOutputPath="$(CACHEROOT)/Payload/$(NXDisplayName).app/$(NXExecutable)",NXBundleInfo=info,NXSignMachOWithNyxianEntitlements=False,NXLinkFrameworksAutomatically=False,NXClangFlags=[],NXLinkerFlags=[],NXSwiftFlags=[])
    (folder/"Config/Project.plist").write_bytes(plistlib.dumps(config))
    (folder/"Config/Entitlements.plist").write_bytes(plistlib.dumps({}))
    shutil.copy2(src,folder/"Source/Probe.m")
    for source,rel,base in files:copyfile(source,folder/"Config/Inputs"/rel,base)
    P="$(PROJECT)";W="$(WORK)";B="$(BOOTSTRAP)";S="$(SDK)"
    I=P+"/Config/Inputs"
    clang=["-target","arm64-apple-ios18.0","-isysroot",S,"-resource-dir",B+"/Include"]
    req=[S+"/System/Library/Frameworks/UIKit.framework",B+"/Include",B+"/swift/iphoneos"]
    steps=[step("prepare-cache","text",["Native V8.1 probe cache"],[],"ModuleCache/.ready","file")]
    deps=["prepare-cache"]
    cflags=["-fobjc-arc","-fblocks","-fmodules","-fmodules-cache-path="+W+"/ModuleCache","-Os"]
    extra=[]
    if key=="SourceKit":
        cflags+=["-I",I+"/Headers"]
        extra=["-framework","UniformTypeIdentifiers"]
    else:
        need(swift is not None and module is not None,"missing Swift fixture")
        shutil.copy2(swift,folder/"Source/API.swift")
        # Package archives use a flat Modules directory (not only module-name subdirectories).
        cflags+=[f'-DPROBE_NAME="{name}"',f'-DPROBE_BINARY="lib{key}.dylib"']
        sw=["-frontend","-target","arm64-apple-ios18.0","-sdk",S,"-resource-dir",B+"/swift","-enable-objc-interop","-parse-as-library","-module-cache-path",W+"/ModuleCache","-module-name","V81Probe","-I",I+"/Modules"]
        if key=="PackageDescription":sw+=["-package-description-version","6.0.0"]
        sw+=["-emit-object","-o",W+"/API.o",P+"/Source/API.swift"]
        steps.append(step("swift-api","swiftFrontend",sw,[P+"/Source/API.swift",I+"/Modules"],"API.o","object",deps))
        extra=[W+"/API.o","-L",I+"/Libraries","-l"+key,"-lswiftCore"]
    steps.append(step("compile-ui","clang",clang+cflags+["-c",P+"/Source/Probe.m","-o",W+"/Probe.o"],[P+"/Source/Probe.m"],"Probe.o","object",deps))
    ld=clang+[W+"/Probe.o"]+extra+["-L",B+"/lib","-lclang_rt.ios","-L",B+"/swift/iphoneos","-L",B+"/swift/iphoneos/arm64","-L",S+"/usr/lib/swift","-lobjc","-framework","UIKit","-framework","Foundation","-Wl,-rpath,/usr/lib/swift","-Wl,-rpath,@executable_path/Frameworks","-o",W+"/Probe"]
    lddeps=["compile-ui"]+(["swift-api"] if swift else [])
    ldinputs=[W+"/Probe.o"]+([W+"/API.o",I+"/Libraries/lib"+key+".dylib"] if swift else [])
    steps.append(step("link-app","clang",ld,ldinputs,"Probe","executable",lddeps))
    exports=[dict(source="Probe",destination=name)]
    # Each selected library is exported byte-for-byte, with distinct application IDs.
    count=0
    for p in sorted((folder/"Config/Inputs").rglob("*")):
        if not p.is_file():continue
        rel=p.relative_to(folder/"Config/Inputs").as_posix()
        if key=="SourceKit" and rel.startswith("Frameworks/"):dest=rel
        elif key!="SourceKit" and rel=="Libraries/lib"+key+".dylib":dest="Frameworks/"+p.name
        else:continue
        count+=1;work="BundleFiles/"+dest
        steps.append(step("embed-"+str(count),"copy",[],[I+"/"+rel],work,"file"))
        exports.append(dict(source=work,destination=dest))
    need(count>0,"no embedded library")
    plan=dict(version=1,requiredPaths=req,steps=steps,exports=exports)
    (folder/"Config/SelfHosting.json").write_text(json.dumps(plan,indent=2)+"\n")
    (folder/"README.txt").write_text("Import this independent project into Nyxian Extended V7.9 R1. Export IPA natively, sign and install only if compilation succeeds. Report the exact Issue Navigator diagnostic on failure. SourceKit: select the extracted R1 Config/Inputs directory in the installed test. SwiftPM fixtures only test compiled APIs, not arbitrary manifest execution. No SDK is bundled. Existing Nyxian projects are not changed.\n")
    # Static graph validation: paths, outputs, dependencies and archive CRC.
    ids=set();outputs=set()
    for st in steps:
        need(st["id"] not in ids and set(st["dependsOn"])<=ids,"graph dependency error");ids.add(st["id"])
        for o in st["outputs"]:
            need(o["path"] not in outputs and not PurePosixPath(o["path"]).is_absolute() and ".." not in PurePosixPath(o["path"]).parts,"invalid output");outputs.add(o["path"])
    need(all(e["source"] in outputs for e in exports) and len({e["destination"] for e in exports})==len(exports),"invalid export")
    archive=out/(name+".zip")
    with zipfile.ZipFile(archive,"w",zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for p in sorted(folder.rglob("*")):
            if p.is_file():z.write(p,folder.name+"/"+p.relative_to(folder).as_posix())
    with zipfile.ZipFile(archive) as z:need(z.testzip() is None and name+"/Config/SelfHosting.json" in z.namelist(),"archive integrity")
    return dict(project=name,archive=archive.name,sha256=digest(archive),bytes=archive.stat().st_size,steps=len(steps),exports=len(exports),status="static packaging passed; native compilation pending")
results={}
for key,aid,size,pin in [
("PackageDescription",843736177,675954,"dd1f04dbfaad9e28a73ddc2f8b1926516960b962297a6cb85a5cdedb0006cf33"),
("SwiftPMDataModel",843735601,15354871,"297e4340a5980e92501bcb7188242dd98b337ff7dccbd0c79eb5d709371514b1"),
("SwiftPM",843735336,19947702,"74807f7942683f619bfd18f1972b6ac1fcf299c63c24101c23d835e229b4cc0a")]:
    dest=root/("candidate-"+key);extract(get(aid,size,pin),dest);d=dest/key
    m=json.loads((d/"manifest.json").read_text())
    need(m["product"]==key and m["target"]=="arm64-apple-ios17.0" and m["swift_revision"]=="83eb12448e4323abbf81b0153dced2faff02d22f","producer mismatch")
    lib=d/("lib"+key+".dylib")
    need(digest(lib)==m["files"][lib.name]["sha256"],"library mismatch")
    files=[(lib,"Libraries/"+lib.name,d)]
    for p in sorted((d/"Modules").rglob("*")):
        if p.is_file():files.append((p,"Modules/"+p.relative_to(d/"Modules").as_posix(),d))
    need(len(files)>1,"missing modules")
    results[key]=project(key,Path("Scripts/v81-swift-api-ui.m"),files,Path("Scripts/v81-manifest-api.swift" if key=="PackageDescription" else "Scripts/v81-package-model.swift"),"PackageDescription" if key=="PackageDescription" else "PackageModel")
# Restore the exact independently device-tested SourceKit framework and support files.
p=get(844238117,50530772,"625b3e91f94c943c15424dec49cf5ea67a6cf5410e04778ce09a059d6fda623d")
dest=root/"v80-sourcekit";dest.mkdir()
with zipfile.ZipFile(p) as z:
    need(z.testzip() is None and all(not PurePosixPath(n).is_absolute() and ".." not in PurePosixPath(n).parts for n in z.namelist()),"invalid IPA paths")
    z.extractall(dest)
apps=list((dest/"Payload").glob("*.app"));need(len(apps)==1,"unexpected IPA layout")
fw=apps[0]/"Frameworks"
need((fw/"sourcekitdInProc.framework/sourcekitdInProc").is_file(),"SourceKit framework missing")
need(len(list(fw.glob("lib_CompilerSwift*.dylib")))==14,"support library cohort mismatch")
files=[(p,"Frameworks/"+p.relative_to(fw).as_posix(),fw) for p in fw.rglob("*") if p.is_file()]
d=root/"sourcekit-header";extract(get(843736465,46351174,"5afd970c92207d37a2c404bf40403bcb0f1e6ff985efeaa33cbfbd26a9a4f3ed"),d)
m=json.loads((d/"candidate-manifest.json").read_text())
need(digest(d/m["binary"])==digest(fw/"sourcekitdInProc.framework/sourcekitdInProc"),"SourceKit binary mismatch")
for p in (d/"include").rglob("*"):
    if p.is_file():files.append((p,"Headers/"+p.relative_to(d/"include").as_posix(),d))
results["SourceKit"]=project("SourceKit",Path("Scripts/v81-sourcekit-semantic.m"),files)
(out/"V81-Native-Project-Report.json").write_text(json.dumps({"results":results,"scope":"Linux packaging only; no native compile or device certification","stable_nyxian":"unchanged"},indent=2)+"\n")
print(json.dumps(results,indent=2))
