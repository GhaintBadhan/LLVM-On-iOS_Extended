#!/usr/bin/env python3
"""Build the standalone SourceKit R2 source fixture from the original R1 ZIP.
No compiler binaries are rebuilt or changed. No SDK is distributed.
"""
import hashlib, io, json, os, plistlib, stat, subprocess, zipfile
from pathlib import Path, PurePosixPath
repo="GhaintBadhan/LLVM-On-iOS_Extended"
root=Path(os.environ["RUNNER_TEMP"])/"v81-sourcekit-r2"
out=root/"output";out.mkdir(parents=True)
def need(ok,msg):
    if not ok: raise RuntimeError(msg)
def sha(b):return hashlib.sha256(b).hexdigest()
def api(path):return json.loads(subprocess.check_output(["gh","api",path]))
def blob(b):return hashlib.sha1(("blob "+str(len(b))+"\0").encode()+b).hexdigest()
release=api(f"repos/{repo}/releases/471530029")
need(release["draft"] and release["tag_name"]=="v4-assembly-47700255990-1","wrong draft release")
pages=json.loads(subprocess.check_output(["gh","api","--paginate","--slurp",f"repos/{repo}/releases/471530029/assets?per_page=100"]))
assets=[a for page in pages for a in page]
pin="de82c106d6e277d18d0e742a154c2d94f6606c3c923082e2cc71f093e138e5bb"
matches=[a for a in assets if a["name"].endswith("--V81NativeSourceKit.zip") and a["digest"]=="sha256:"+pin and a["size"]==50548797 and a["state"]=="uploaded"]
need(len(matches)==1,"original R1 SourceKit archive missing or ambiguous")
raw=subprocess.check_output(["gh","api","-H","Accept: application/octet-stream",f"repos/{repo}/releases/assets/{matches[0]['id']}"])
need(len(raw)==50548797 and sha(raw)==pin,"original archive bytes mismatch")
old="V81NativeSourceKit";name=old+"R2"
files={}
with zipfile.ZipFile(io.BytesIO(raw)) as z:
    need(z.testzip() is None,"original archive CRC failed")
    for item in z.infolist():
        p=PurePosixPath(item.filename)
        need(p.parts and p.parts[0]==old and not p.is_absolute() and ".." not in p.parts and "\\" not in item.filename,"unsafe original path")
        if item.is_dir(): continue
        need(stat.S_IFMT(item.external_attr>>16) in (0,stat.S_IFREG),"unexpected original special file")
        rel=PurePosixPath(*p.parts[1:]).as_posix()
        need(rel not in files,"duplicate original file")
        files[rel]=z.read(item)
original=dict(files)
probe=files["Source/Probe.m"]
need(blob(probe)=="3b5a142e65d6197a44ad3f53b724cf661c2a1c38","original probe source mismatch")
source=probe.decode()
start=source.index("@interface ProbeController")
end=source.index("@interface ProbeScene",start)
need(source.count("static NSString *RunSemantic(")==1,"unexpected original probe")
files["Source/Probe.m"]=(source[:start]+'#include "ZipImport.inc"\n\n'+source[end:]).encode()
importer=Path("Scripts/v81-sourcekit-zip-import.inc").read_bytes()
files["Source/ZipImport.inc"]=importer
# Pin an audited upstream ZIP64 reader, without importing any compiler dependency.
revision="da607da739fa6047df13e66a2af6b8bec7c2a498"
vendor=root/"zlib"
subprocess.run(["git","clone","--quiet","--depth","1","--branch","v1.3.2","https://github.com/madler/zlib.git",str(vendor)],check=True)
need(subprocess.check_output(["git","-C",str(vendor),"rev-parse","HEAD"]).decode().strip()==revision,"unexpected ZIP reader revision")
pins={"unzip.c":"d7ff21cb54f05d0e6ba7e5b3488b40d591b14960","unzip.h":"9c98b608c734278bc1addaf45d3b2b36c6b2827f","ioapi.c":"3ee975162e0dee969b0edd300f8a6f0a55790063","ioapi.h":"a5211239ea2ac5aff89cbd313ca94c3074616daf","crypt.h":"dd548938a4fdf7b68629e0a7bc879a8c5f34c1d3","ints.h":"4c84375b2138de2f75521b2d857be146ca359284"}
for f,expected in pins.items():
    data=(vendor/"contrib/minizip"/f).read_bytes()
    need(blob(data)==expected,"upstream blob mismatch "+f)
    files["Source/ZipReader/"+f]=data
# Keep upstream notices and attribution.
files["Config/ZipReader-LICENSE.txt"]=(vendor/"LICENSE").read_bytes()
files["Config/ZipReader-Copyright.txt"]=(vendor/"zlib.h").read_bytes().split(b"#ifndef ZLIB_H",1)[0]
files["Config/ZipReader-Provenance.json"]=(json.dumps({"repository":"https://github.com/madler/zlib","revision":revision,"blobs":pins},indent=2)+"\n").encode()
# Host check of the same upstream C sources against the runner's system zlib.
# This is NOT a substitute for compiling the Objective-C importer on iOS.
host=root/"reader"
host.mkdir()
for f in pins:(host/f).write_bytes(files["Source/ZipReader/"+f])
(host/"smoke.c").write_text(r'''
#include "unzip.h"
#include <string.h>
int main(int argc,char **argv) {
    if(argc!=2)return 1;
    unzFile z=unzOpen64(argv[1]);
    if(!z)return 2;
    if(unzGoToFirstFile(z)!=UNZ_OK)return 3;
    if(unzOpenCurrentFile(z)!=UNZ_OK)return 4;
    char b[16]={0}; int n=unzReadCurrentFile(z,b,sizeof(b));
    if(n!=5 || memcmp(b,"hello",5) || unzReadCurrentFile(z,b,sizeof(b))!=0)return 5;
    if(unzCloseCurrentFile(z)!=UNZ_OK)return 6;
    if(unzGoToNextFile(z)!=UNZ_END_OF_LIST_OF_FILE)return 7;
    return unzClose(z)!=UNZ_OK;
}
''')
subprocess.run(["cc","-D_FILE_OFFSET_BITS=64","-DMINIZIP_FOPEN_NO_64","-DNOUNCRYPT","-I",str(host),str(host/"smoke.c"),str(host/"unzip.c"),str(host/"ioapi.c"),"-lz","-o",str(host/"smoke")],check=True)
for compression in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED):
    test=host/"test.zip"
    with zipfile.ZipFile(test,"w",compression=compression,allowZip64=True) as z:
        with z.open("hello.txt","w",force_zip64=True) as f:f.write(b"hello")
    subprocess.run([str(host/"smoke"),str(test)],check=True)
# Add just two C compile steps, keeping every original framework export.
plan=json.loads(files["Config/SelfHosting.json"])
need(plan["version"]==1 and len(plan["steps"])==23 and len(plan["exports"])==21,"unexpected original build graph")
steps={s["id"]:s for s in plan["steps"]}
ui=steps["compile-ui"];link=steps["link-app"]
P="$(PROJECT)/Source/";W="$(WORK)/"
inc=P+"ZipReader"
ui["arguments"][ui["arguments"].index("-c"):ui["arguments"].index("-c")]=["-I",inc,"-DMINIZIP_FOPEN_NO_64"]
ui["inputs"] += [P+"ZipImport.inc"]+[inc+"/"+f for f in pins if f.endswith(".h")]
new=[]
for f in ("unzip","ioapi"):
    args=list(ui["arguments"])
    args.remove("-fobjc-arc")
    args[args.index("-c")+1]=inc+"/"+f+".c"
    args[args.index("-o")+1]=W+f+".o"
    args[args.index("-c"):args.index("-c")]=["-DNOUNCRYPT","-D_FILE_OFFSET_BITS=64"]
    new.append({"id":"zip-"+f,"kind":"clang","arguments":args,"inputs":[inc+"/"+f+".c"]+[inc+"/"+h for h in pins if h.endswith(".h")],"outputs":[{"path":f+".o","product":"object"}],"dependsOn":list(ui["dependsOn"])})
    link["arguments"][link["arguments"].index("-o"):link["arguments"].index("-o")]=[W+f+".o"]
    link["inputs"].append(W+f+".o")
    link["dependsOn"].append("zip-"+f)
link["arguments"][link["arguments"].index("-o"):link["arguments"].index("-o")]=["-lz"]
idx=plan["steps"].index(link)
plan["steps"][idx:idx]=new
need(sum(e["destination"]==old for e in plan["exports"])==1,"unexpected executable export")
for e in plan["exports"]:
    if e["destination"]==old:e["destination"]=name
files["Config/SelfHosting.json"]=(json.dumps(plan,indent=2)+"\n").encode()
config=plistlib.loads(files["Config/Project.plist"])
for k in ("NXExecutable","NXDisplayName"):
    need(config[k]==old,"unexpected original name");config[k]=name
config["NXBundleIdentifier"]+=".r2"
info=config["NXBundleInfo"]
for k in ("CFBundleExecutable","CFBundleName","CFBundleDisplayName"):info[k]=name
info["CFBundleIdentifier"]=config["NXBundleIdentifier"]
info["UIFileSharingEnabled"]=True
info["LSSupportsOpeningDocumentsInPlace"]=True
files["Config/Project.plist"]=plistlib.dumps(config)
files["README.txt"]=(
    "SH-V8.1 SourceKit R2: native compile using Nyxian V7.9 R1, sign/install, launch.\n"
    "Select a complete extracted V7.9 R1 Nyxian project ZIP or a ZIP of its Config/Inputs folder; do not ZIP a ZIP.\n"
    "If selection stalls, place exactly one ZIP in On My iPhone/V81NativeSourceKitR2, then tap Import ZIP from Documents.\n"
    "Only the iPhoneOS27.2 SDK and Toolchain/swift trees under a single matching root are extracted. "
    "Ordinary UTF-8 ZIP/ZIP64 stored/deflated entries are supported. Encrypted, special (including symlink), duplicate, "
    "unsafe or ambiguous archives are rejected. Import requires 512 MiB spare beyond selected expanded bytes, up to 32 GiB.\n"
    "Imported resources persist in app support. Run again after relaunch or remove imported resources without modifying the source ZIP.\n"
    "CRC, sizes, path structure and required resource locations are checked. Actual compiler compatibility is tested by the original semantic probe, not certified by the importer.\n"
    "Linux ZIP reader smoke test is not iOS compilation. Report actual import and semantic results separately. "
    "SourceKit framework and support dylibs are unchanged from R1; no SDK bundled.\n"
).encode()
changed={p for p,b in original.items() if files[p]!=b}
need(changed=={"Source/Probe.m","Config/Project.plist","Config/SelfHosting.json","README.txt"},"unexpected original changes")
need(all(files[p]==b for p,b in original.items() if p.startswith("Config/Inputs/")),"original input bytes changed")
before=json.loads(original["Config/SelfHosting.json"])
need([e for e in before["exports"] if e["destination"]!=old]==[e for e in plan["exports"] if e["destination"]!=name],"framework export changed")
ids=set();outputs=set()
for s in plan["steps"]:
    need(s["id"] not in ids and set(s["dependsOn"])<=ids,"graph dependency invalid")
    ids.add(s["id"])
    for o in s["outputs"]:
        need(o["path"] not in outputs,"duplicate output");outputs.add(o["path"])
need(all(e["source"] in outputs for e in plan["exports"]),"missing export source")
archive=out/(name+".zip")
with zipfile.ZipFile(archive,"w",zipfile.ZIP_DEFLATED,compresslevel=6) as z:
    z.writestr(name+"/Resources/","")
    for rel,b in sorted(files.items()):z.writestr(name+"/"+rel,b)
with zipfile.ZipFile(archive) as z:
    need(z.testzip() is None,"R2 archive CRC failed")
    need(all(z.read(name+"/"+p)==b for p,b in original.items() if p.startswith("Config/Inputs/")),"archive binary mismatch")
report={"archive":archive.name,"size":archive.stat().st_size,"sha256":sha(archive.read_bytes()),"original_sha256":pin,
        "changed_original_files":sorted(changed),"frameworks_and_headers_unchanged":True,"zip_reader_revision":revision,
        "linux_reader_smoke_tests":"stored and deflated with ZIP64 local headers passed","graph_steps":len(plan["steps"]),
        "scope":"source packaging and host C reader only; native Objective-C compilation, import, runtime and semantics pending"}
(out/"V81-SourceKit-R2-Report.json").write_text(json.dumps(report,indent=2)+"\n")
print(json.dumps(report,indent=2))
