#!/usr/bin/env python3
"""Patch two existing native fixtures with missing upstream C module metadata.
No compiler build, no binary modification, no SDK distribution."""
import base64,hashlib,json,os,plistlib,re,subprocess,zipfile
from pathlib import Path,PurePosixPath
repo="GhaintBadhan/LLVM-On-iOS_Extended"
root=Path(os.environ["RUNNER_TEMP"])/"v81-native-r2";root.mkdir()
out=root/"output";out.mkdir()
def need(ok,msg):
    if not ok: raise RuntimeError(msg)
def sha(data):return hashlib.sha256(data).hexdigest()
def api(path):return json.loads(subprocess.check_output(["gh","api",path]))
r=api(f"repos/{repo}/releases/471530029")
need(r["draft"] and r["tag_name"]=="v4-assembly-47700255990-1","wrong release")
assets={a["id"]:a for a in r["assets"]}
def get(aid,size,pin):
    a=assets[aid];need(a["state"]=="uploaded" and a["size"]==size and a["digest"]=="sha256:"+pin,"asset metadata mismatch")
    data=subprocess.check_output(["gh","api","-H","Accept: application/octet-stream",f"repos/{repo}/releases/assets/{aid}"])
    need(len(data)==size and sha(data)==pin,"asset bytes mismatch")
    return data
producer=json.loads(get(843734895,13401,"8ee3deba2fcc22b59309550d4b1c054766bf313ec0e9642707a6c73be8ab1e32"))
pins=producer["sources"]
swiftpm=pins["swiftpm"]["commit"];tsc=pins["swift-tools-support-core"]["commit"]
need(swiftpm=="8054c59f07a9c8cc8e67b3ec57870710c7154854","unexpected SwiftPM revision")
need(re.fullmatch(r"[0-9a-f]{40}",tsc),"invalid TSC revision")
print("Exact producer source revisions:",swiftpm,tsc,flush=True)
# Read exact upstream committed files. Producer tracked-diff digest is recorded
# but it does not prove that a dirty producer header was identical to upstream.
# Fail closed if those tracked checkouts were dirty; do not guess replacements.
empty_diff=sha(b"")
for name in ("swiftpm","swift-tools-support-core"):
    need(pins[name]["tracked_diff_sha256"]==empty_diff,
         "Producer "+name+" tracked source was modified; inspect the pinned patch before substituting headers")
def source(repository,commit,path):
    a=api("repos/"+repository+"/contents/"+path+"?ref="+commit)
    need(a["type"]=="file" and a["encoding"]=="base64","unexpected source response")
    b=base64.b64decode(a["content"])
    need(len(b)==a["size"],"source size mismatch")
    blob=hashlib.sha1(("blob "+str(len(b))+"\0").encode()+b).hexdigest()
    need(blob==a["sha"],"source blob mismatch")
    return b
headers={}
provenance={}
for mod,repository,commit,folder,names in [
    ("SPMSQLite3","swiftlang/swift-package-manager",swiftpm,"Sources/SPMSQLite3",["module.modulemap","sqlite.h"]),
    ("TSCclibc","swiftlang/swift-tools-support-core",tsc,"Sources/TSCclibc/include",["module.modulemap","TSCclibc.h","indexstore_functions.h","process.h","strerror.h"])]:
    for name in names:
        rel=mod+"/"+name
        path=folder+"/"+name
        b=source(repository,commit,path)
        headers[rel]=b
        provenance[rel]={"repository":repository,"revision":commit,"path":path,"sha256":sha(b)}
    mm=headers[mod+"/module.modulemap"].decode()
    need(re.search(r"\bmodule\s+"+re.escape(mod)+r"\b",mm),"wrong C module name")
    for h in re.findall(r'\bheader\s+"([^"]+)"',mm):
        need(mod+"/"+h in headers,"missing declared header")
need(b"#include <sqlite3.h>" in headers["SPMSQLite3/sqlite.h"],"SQLite must use installed SDK header")
results={}
for key,aid,size,pin in [
    ("SwiftPMDataModel",846335421,15362853,"971e62cf15b844e40d956fa20bc0eea593fc08379285cdcb6113e8e9b9206f8d"),
    ("SwiftPM",846335223,19950637,"38d90c31b20404a2850fbc83f20c170dc285c71a0a2c04aac58f6e2d30908e23")]:
    old="V81Native"+key
    name=old+"R2"
    import io
    raw=get(aid,size,pin)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        need(z.testzip() is None,"original ZIP corrupt")
        files={}
        for item in z.infolist():
            p=PurePosixPath(item.filename)
            need(not p.is_absolute() and ".." not in p.parts and p.parts[0]==old,"bad archive path")
            if item.is_dir():continue
            rel=PurePosixPath(*p.parts[1:]).as_posix()
            need(rel not in files,"duplicate file")
            files[rel]=z.read(item)
    original=dict(files)
    plan=json.loads(files["Config/SelfHosting.json"])
    need(plan["version"]==1 and len(plan["steps"])==5,"unexpected original graph")
    steps={s["id"]:s for s in plan["steps"]}
    sw=steps["swift-api"]
    need(sw["kind"]=="swiftFrontend" and sw["arguments"].count("-I")==1,"unexpected Swift arguments")
    args=sw["arguments"]
    cm="$(PROJECT)/Config/Inputs/CModules/"
    # Make both Clang modules discoverable by their original names and explicit
    # module maps. Keep the consumer and binary module search paths unchanged.
    i=args.index("-emit-object")
    flags=[]
    for mod in ("SPMSQLite3","TSCclibc"):
        flags+=["-I",cm+mod,"-Xcc","-fmodule-map-file="+cm+mod+"/module.modulemap"]
    args[i:i]=flags
    for rel,b in headers.items():
        path="Config/Inputs/CModules/"+rel
        need(path not in files,"unexpected existing C header")
        files[path]=b
        sw["inputs"].append("$(PROJECT)/"+path)
    plan["requiredPaths"] += ["$(SDK)/usr/include/sqlite3.h",cm+"SPMSQLite3/module.modulemap",cm+"TSCclibc/module.modulemap"]
    # SQLite is a system library, not a new bundled binary.
    link=steps["link-app"]["arguments"]
    need("-lsqlite3" not in link,"unexpected existing SQLite flag")
    link[link.index("-o"):link.index("-o")]=["-lsqlite3"]
    steps["compile-ui"]["arguments"]=[v.replace(old,name) if v.startswith("-DPROBE_NAME=") else v for v in steps["compile-ui"]["arguments"]]
    need(sum(e["destination"]==old for e in plan["exports"])==1,"unexpected app export")
    for e in plan["exports"]:
        if e["destination"]==old:e["destination"]=name
    files["Config/SelfHosting.json"]=(json.dumps(plan,indent=2)+"\n").encode()
    config=plistlib.loads(files["Config/Project.plist"])
    for k in ("NXExecutable","NXDisplayName"):
        need(config[k]==old,"unexpected project identity");config[k]=name
    config["NXBundleIdentifier"]+=".r2"
    info=config["NXBundleInfo"]
    for k in ("CFBundleExecutable","CFBundleName","CFBundleDisplayName"):info[k]=name
    info["CFBundleIdentifier"]=config["NXBundleIdentifier"]
    files["Config/Project.plist"]=plistlib.dumps(config)
    files["README.txt"]=("V8.1 R2: restored original SPMSQLite3 and TSCclibc module maps and headers. Build this independent project with V7.9 R1 using the installed SDK. Sign/install only after successful IPA export. Native API execution remains pending. No original binary or Swift module bytes changed.\n").encode()
    files["Config/CModule-Provenance.json"]=(json.dumps(provenance,indent=2)+"\n").encode()
    changed={p for p,b in original.items() if files[p]!=b}
    need(changed=={"Config/SelfHosting.json","Config/Project.plist","README.txt"},"unexpected original file changes")
    need(all(files[p]==b for p,b in original.items() if p.startswith("Config/Inputs/") or p.startswith("Source/")),"original input changed")
    # The graph still has identical job dependencies and outputs.
    before=json.loads(original["Config/SelfHosting.json"])
    need([(s["id"],s["dependsOn"],s["outputs"]) for s in before["steps"]]==[(s["id"],s["dependsOn"],s["outputs"]) for s in plan["steps"]],"graph topology changed")
    p=out/(name+".zip")
    with zipfile.ZipFile(p,"w",zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        # Preserve required empty Resources directory for the Nyxian app builder.
        z.writestr(name+"/Resources/","")
        for rel,b in sorted(files.items()):z.writestr(name+"/"+rel,b)
    with zipfile.ZipFile(p) as z:need(z.testzip() is None and z.read(name+"/Config/Inputs/CModules/TSCclibc/module.modulemap")==headers["TSCclibc/module.modulemap"],"R2 ZIP validation failed")
    results[key]={"archive":p.name,"size":p.stat().st_size,"sha256":sha(p.read_bytes()),"original_sha256":pin,"changed_original_files":sorted(changed),"original_binary_and_modules_unchanged":True,"device":"pending"}
(out/"V81-Native-R2-Report.json").write_text(json.dumps({"results":results,"headers":provenance,"scope":"packaging only; compile and device verification pending"},indent=2)+"\n")
print(json.dumps(results,indent=2))
