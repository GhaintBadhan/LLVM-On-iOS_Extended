#!/usr/bin/env python3
"""Read-only SwiftPM producer archive audit on Linux. No build or native execution."""
import hashlib,json,os,re,subprocess,tarfile
from pathlib import Path,PurePosixPath

repo="GhaintBadhan/LLVM-On-iOS_Extended"
root=Path(os.environ["RUNNER_TEMP"])/"v81-audit"
root.mkdir()
def need(ok,msg):
    if not ok: raise RuntimeError(msg)
def digest(p):
    with p.open("rb") as f: return hashlib.file_digest(f,"sha256").hexdigest()
release=json.loads(subprocess.check_output(["gh","api",f"repos/{repo}/releases/471530029"]))
need(release["draft"] and release["tag_name"]=="v4-assembly-47700255990-1","Unexpected release")
assets={a["id"]:a for a in release["assets"]}
pins={
"PackageDescription":(843736177,675954,"dd1f04dbfaad9e28a73ddc2f8b1926516960b962297a6cb85a5cdedb0006cf33"),
"SwiftPMDataModel":(843735601,15354871,"297e4340a5980e92501bcb7188242dd98b337ff7dccbd0c79eb5d709371514b1"),
"SwiftPM":(843735336,19947702,"74807f7942683f619bfd18f1972b6ac1fcf299c63c24101c23d835e229b4cc0a")}
results={}
for product,(aid,size,pin) in pins.items():
    a=assets[aid]
    need(a["state"]=="uploaded" and a["size"]==size and a["digest"]=="sha256:"+pin,"Remote archive mismatch")
    p=root/(product+".tar.gz")
    with p.open("wb") as f: subprocess.run(["gh","api","-H","Accept: application/octet-stream",f"repos/{repo}/releases/assets/{aid}"],stdout=f,check=True)
    need(p.stat().st_size==size and digest(p)==pin,"Archive checksum mismatch")
    with tarfile.open(p,"r:gz") as t:
        entries={}
        for m in t:
            path=PurePosixPath(m.name)
            need(not path.is_absolute() and ".." not in path.parts and path.parts[0]==product and m.name not in entries,"Unsafe or duplicate archive path")
            entries[m.name]=m
        def read(rel):
            m=entries[product+"/"+rel]
            need(m.isfile(),"Expected regular file")
            with t.extractfile(m) as f: return f.read()
        manifest=json.loads(read("manifest.json"))
        need(manifest["product"]==product and manifest["target"]=="arm64-apple-ios17.0","Wrong producer target")
        need(manifest["swift_revision"]=="83eb12448e4323abbf81b0153dced2faff02d22f" and manifest["swiftpm_revision"]=="8054c59f07a9c8cc8e67b3ec57870710c7154854","Producer revision mismatch")
        records=manifest["files"]
        regular={n.removeprefix(product+"/") for n,m in entries.items() if m.isfile() or m.issym()}
        need(regular==set(records)|{"manifest.json"},"Archive manifest membership mismatch")
        for name,rec in records.items():
            m=entries[product+"/"+name]
            if "symlink" in rec:
                need(m.issym() and m.linkname==rec["symlink"],"Symlink mismatch")
            else:
                need(m.isfile() and m.size==rec["bytes"] and hashlib.sha256(read(name)).hexdigest()==rec["sha256"],"File digest mismatch")
        module_files=sorted(n for n in records if n.startswith("Modules/"))
        swiftmodules=sorted({part.removesuffix(".swiftmodule") for n in module_files for part in PurePosixPath(n).parts[:-1] if part.endswith(".swiftmodule")})
        swiftmodules=sorted(set(swiftmodules)|{PurePosixPath(n).stem for n in module_files if n.endswith(".swiftmodule") and len(PurePosixPath(n).parts)==2})
        interfaces={}
        for n in module_files:
            if n.endswith(".swiftinterface"):
                s=read(n).decode("utf-8",errors="replace")
                imports=sorted(set(re.findall(r"(?m)^\s*(?:@[^\n]*?\s+)*(?:(?:public|internal|private|package)\s+)?import\s+(?:(?:class|struct|enum|protocol|func|var|let|typealias)\s+)?([A-Za-z_][A-Za-z0-9_]*)",s)))
                interfaces[n]={"imports":imports,"imports_not_in_this_product":sorted(set(imports)-set(swiftmodules)),"compiler_flags":[line for line in s.splitlines() if line.startswith("// swift-compiler-version:") or line.startswith("// swift-module-flags:")][:4]}
        results[product]={"archive_sha256":pin,"compiler":manifest["compiler"],"target":manifest["target"],"swift_revision":manifest["swift_revision"],"module_names":swiftmodules,"module_paths":module_files,"textual_interfaces":interfaces,"module_maps":sorted(n for n in records if n.endswith(".modulemap")),"external_swift_compatibility_inputs":manifest.get("external_swift_compatibility_inputs",{}),"library_sha256":records["lib"+product+".dylib"]["sha256"],"all_manifest_files_verified":True}
        print(product+": "+str(len(swiftmodules))+" named modules; "+str(len(interfaces))+" textual interfaces")
        print("Producer compiler:",manifest["compiler"].get("version","unknown") if isinstance(manifest["compiler"],dict) else manifest["compiler"])
        print("Modules:",", ".join(swiftmodules))
        for n,v in interfaces.items():
            if v["imports_not_in_this_product"]: print(n,"external imports:",", ".join(v["imports_not_in_this_product"]))
report={"status":"static audit only; no compilation attempted","products":results,"notes":["Imports outside a product may be supplied by the SDK, standard library or external C/Swift dependencies; not necessarily missing.","Binary Swift modules may require the exact producer compiler. Textual interface analysis cannot certify module import or linking.","No archive has been modified. No SDK material, private Nyxian source or replacement binaries produced."]}
(root/"V81-SwiftPM-Archive-Audit.json").write_text(json.dumps(report,indent=2)+"\n")
print("Verified all three producer archives. Compiler import/link remains pending.")
