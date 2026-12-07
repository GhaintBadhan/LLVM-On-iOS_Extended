#!/usr/bin/env python3
"""Prepare a picker-free R3 fixture using the existing R2 packaging recipe.
The user's SDK ZIP is copied into Resources locally before native export.
No Apple SDK is downloaded or distributed by this workflow.
"""
import hashlib, json, os, plistlib, subprocess, sys, zipfile
from pathlib import Path, PurePosixPath
temp=Path(os.environ["RUNNER_TEMP"])
out=temp/"v81-sourcekit-r3"/"output";out.mkdir(parents=True)
def need(ok,msg):
    if not ok:raise RuntimeError(msg)
def sha(b):return hashlib.sha256(b).hexdigest()
subprocess.run([sys.executable,"Scripts/prepare-v81-sourcekit-r2.py"],check=True)
r2=temp/"v81-sourcekit-r2"/"output"/"V81NativeSourceKitR2.zip"
old="V81NativeSourceKitR2";name="V81NativeSourceKitR3"
files={}
with zipfile.ZipFile(r2) as z:
    need(z.testzip() is None,"R2 ZIP CRC mismatch")
    for item in z.infolist():
        p=PurePosixPath(item.filename)
        need(p.parts and p.parts[0]==old and not p.is_absolute() and ".." not in p.parts,"invalid R2 ZIP path")
        if item.is_dir():continue
        rel=PurePosixPath(*p.parts[1:]).as_posix()
        need(rel not in files,"duplicate R2 file")
        files[rel]=z.read(item)
original=dict(files)
inc=files["Source/ZipImport.inc"].decode()
marker="@interface ProbeController : UIViewController <UIDocumentPickerDelegate>"
need(inc.count(marker)==1,"unexpected R2 controller")
prefix=inc[:inc.index(marker)]
controller=Path("Scripts/v81-sourcekit-bundled-controller.inc").read_text()
need("UIDocumentPicker" not in controller and "SourceKitInputs.zip" in controller,"invalid bundled controller")
files["Source/ZipImport.inc"]=(prefix+controller).encode()
# R3 device crash: XPC indexed writes cannot add entries to an empty array.
# The pinned sourcekitd header defines SOURCEKITD_ARRAY_APPEND as size_t(-1).
# Fix only request construction; keep all semantic assertions unchanged.
probe=files["Source/Probe.m"]
bad=b"p_sourcekitd_request_array_set_string(a,i,args[i].UTF8String);"
good=b"p_sourcekitd_request_array_set_string(a,SOURCEKITD_ARRAY_APPEND,args[i].UTF8String);"
need(probe.count(bad)==1 and good not in probe,"unexpected original request array construction")
files["Source/Probe.m"]=probe.replace(bad,good)
need(files["Source/Probe.m"].replace(good,bad)==probe,"unexpected semantic source modifications")
# No change to the ZIP-reader implementation.
plan=json.loads(files["Config/SelfHosting.json"])
need(plan["version"]==1 and len(plan["steps"])==25 and len(plan["exports"])==21,"unexpected R2 graph")
# V7.9 R1 NXBuilder.prepare copies Resources recursively into the app root.
# Reject a missing local ZIP at build time, rather than silently shipping an unusable test.
plan["requiredPaths"].append("$(PROJECT)/Resources/SourceKitInputs.zip")
need(sum(e["destination"]==old for e in plan["exports"])==1,"unexpected executable export")
for e in plan["exports"]:
    if e["destination"]==old:e["destination"]=name
files["Config/SelfHosting.json"]=(json.dumps(plan,indent=2)+"\n").encode()
config=plistlib.loads(files["Config/Project.plist"])
for k in ("NXExecutable","NXDisplayName"):
    need(config[k]==old,"unexpected project identity");config[k]=name
config["NXBundleIdentifier"]=config["NXBundleIdentifier"].removesuffix(".r2")+".r3"
config["NXBundleVersion"]="4";config["NXBundleShortVersionString"]="1.2.1"
info=config["NXBundleInfo"]
for k in ("CFBundleExecutable","CFBundleName","CFBundleDisplayName"):info[k]=name
info["CFBundleIdentifier"]=config["NXBundleIdentifier"]
info["CFBundleVersion"]="4";info["CFBundleShortVersionString"]="1.2.1"
info.pop("UIFileSharingEnabled",None);info.pop("LSSupportsOpeningDocumentsInPlace",None)
files["Config/Project.plist"]=plistlib.dumps(config)
files["README.txt"]=(
    "SH-V8.1 SourceKit R3: automatic bundled ZIP import, no runtime picker.\n"
    "1. Extract this source project in Files (Downloads or another accessible location).\n"
    "2. Copy your EXISTING V7.9 R1 Nyxian project ZIP, or a ZIP of its Config/Inputs, into this project's Resources folder.\n"
    "3. Rename that copy SourceKitInputs.zip. Do not ZIP an existing ZIP. "
    "Use the SDK 27.2 / Swift 6.4.2 resource cohort from V7.9 R1.\n"
    "4. Import the prepared project into Nyxian V7.9 R1; export, sign and install the IPA.\n"
    "5. Launch R3 and capture the automatic BUNDLE, IMPORT and semantic results. No folder or file selection.\n"
    "The IPA includes your local ZIP and the app extracts only the matching SDK and Swift resource trees. "
    "Allow space for the project copy, IPA, installed archive and extracted resources. "
    "Do not redistribute the resulting resource-containing IPA. The GitHub fixture contains no Apple SDK.\n"
    "R3 build 4 fixes empty request-array construction using SOURCEKITD_ARRAY_APPEND. Semantic assertions, frameworks, headers, ZIP reader and compile/link graph are unchanged. "
    "Host packaging checks are not native device verification.\n"
).encode()
files["Resources/PLACE_SOURCEKITINPUTS_ZIP_HERE.txt"]=b"Copy the existing V7.9 R1 Nyxian.zip (or Inputs.zip) here and rename it SourceKitInputs.zip before importing this project.\n"
changed={p for p,b in original.items() if files[p]!=b}
need(changed=={"Source/ZipImport.inc","Source/Probe.m","Config/Project.plist","Config/SelfHosting.json","README.txt"},"unexpected changes")
need(all(files[p]==b for p,b in original.items() if p.startswith("Config/Inputs/") or p.startswith("Source/ZipReader/")),"original compiler inputs or semantic source changed")
before=json.loads(original["Config/SelfHosting.json"])
need(before["steps"]==plan["steps"],"compile graph changed")
need([e for e in before["exports"] if e["destination"]!=old]==[e for e in plan["exports"] if e["destination"]!=name],"framework exports changed")
archive=out/(name+".zip")
with zipfile.ZipFile(archive,"w",zipfile.ZIP_DEFLATED,compresslevel=6) as z:
    for rel,b in sorted(files.items()):z.writestr(name+"/"+rel,b)
with zipfile.ZipFile(archive) as z:
    need(z.testzip() is None,"R3 archive CRC failed")
    need(all(z.read(name+"/"+p)==b for p,b in original.items() if p.startswith("Config/Inputs/")),"R3 compiler input mismatch")
report={"archive":archive.name,"sha256":sha(archive.read_bytes()),"size":archive.stat().st_size,
    "r2_sha256":sha(r2.read_bytes()),"changed_original_files":sorted(changed),
    "request_array_append_fix":True,"unchanged_semantic_assertions":True,"unchanged_compiler_inputs":True,"unchanged_compile_graph":True,
    "required_local_resource":"Resources/SourceKitInputs.zip","scope":"host packaging only; native compile, bundled resource import and semantic execution pending"}
(out/"V81-SourceKit-R3-Report.json").write_text(json.dumps(report,indent=2)+"\n")
print(json.dumps(report,indent=2))
