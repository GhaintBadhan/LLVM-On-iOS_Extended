#!/usr/bin/env python3
"""Assemble pinned compiler + additions without compiling or replacing the baseline.
The merged toolchain ZIP is checked locally. SwiftPM products remain separate
candidate libraries until their module/API/process/embedding requirements pass.
"""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import tarfile
import time
import zipfile

REPO = "GhaintBadhan/LLVM-On-iOS_Extended"
CHECKPOINT = "checkpoint-47614512165-1"
LLVM = "fb5f84d903a3b4e7aea15cd5666598a46f56c833"
SWIFT = "83eb12448e4323abbf81b0153dced2faff02d22f"
SWIFTPM = "8054c59f07a9c8cc8e67b3ec57870710c7154854"
BASE = {"id":15977225899,"run":47623702334,"size":971256667,
        "sha256":"6edf75f9360b2a43f3ddccf6806ec836ebaa0f95387f9e808f8da34302742196",
        "component_store":"components-47621051890-1",
        "component_transport_sha256":"47faf331d9873b12b13efd903bc9967fcb071431d41283945fdffb5b1bf0d54f"}
# Exact producer release asset IDs, byte lengths, and independently recorded pins.
INPUTS = [
    ("runtimes",471530029,843737044,"V4-Recovered-iOS-Runtimes.zip",6195891,"8eac68e9b001a403f2523f435640f4949a7fde9e4e6b8c124c5b590a1efdd620"),
    ("sourcekit",471530029,843736465,"V4-sourcekit-candidate.tar.gz",46351174,"5afd970c92207d37a2c404bf40403bcb0f1e6ff985efeaa33cbfbd26a9a4f3ed"),
    ("clangd",471530029,843737417,"V4-clangd-candidate.tar.gz",19158716,"b152d58460133002de2da35ee917b50da44e5b4cc32003db5640c28e65c90d06"),
    ("PackageDescription",471530029,843736177,"V4-SwiftPM-PackageDescription.tar.gz",675954,"dd1f04dbfaad9e28a73ddc2f8b1926516960b962297a6cb85a5cdedb0006cf33"),
    ("SwiftPMDataModel",471530029,843735601,"V4-SwiftPM-SwiftPMDataModel.tar.gz",15354871,"297e4340a5980e92501bcb7188242dd98b337ff7dccbd0c79eb5d709371514b1"),
    ("SwiftPM",471530029,843735336,"V4-SwiftPM-SwiftPM.tar.gz",19947702,"74807f7942683f619bfd18f1972b6ac1fcf299c63c24101c23d835e229b4cc0a"),
]
REMOTE_PREFIX = {
    843735336: "v4-swiftpm-47695663972-1--",
    843735601: "v4-swiftpm-47695663972-1--",
    843736177: "v4-swiftpm-47692741193-1--",
    843736465: "v4-sourcekit-47687064794-1--",
    843737044: "v4-runtime-recovery-47685490383-1--",
    843737417: "v4-clangd-47689205325-1--"
}
PREFIX = "SwiftToolchain/usr/"
root = Path(os.environ["RUNNER_TEMP"])/"v4-assembly"
audit = root/"audit"
report = {"status":"pending","baseline":BASE,"inputs":{},"native_execution":"not tested",
          "nyxian_integration":"not tested","production_approved":False,
          "private_r3_frameworks":"separate private integration stage; not fetched by this public workflow"}

def need(ok,msg):
    if not ok: raise ValueError(msg)

def digest(p):
    with p.open("rb") as f: return hashlib.file_digest(f,"sha256").hexdigest()

def gh_json(endpoint):
    return json.loads(subprocess.check_output(["gh","api",endpoint],text=True))

def download(endpoint,p,size,pin):
    for i in range(5):
        part=p.with_suffix(p.suffix+".partial")
        with part.open("wb") as f:
            # Release asset and Actions artifact download endpoints negotiate differently.
            # gh follows the artifact redirect; keep the exact original ZIP bytes.
            accept="application/vnd.github+json" if "/actions/artifacts/" in endpoint else "application/octet-stream"
            status=subprocess.run(["gh","api","-H","Accept: "+accept,endpoint],stdout=f).returncode
        if status==0 and part.stat().st_size==size and digest(part)==pin:
            part.rename(p)
            print("Verified download:",p.name,size,pin,flush=True)
            return
        print("Download attempt",i+1,"failed:",p.name,"exit",status,"bytes",part.stat().st_size,"expected",size,flush=True)
        part.unlink(missing_ok=True)
        time.sleep(3*(i+1))
    raise ValueError("Download did not match size and SHA-256: "+p.name)

def save():
    (audit/"assembly-report.json").write_text(json.dumps(report,indent=2)+"\n")

def safe_rel(name):
    p=PurePosixPath(name)
    need(not p.is_absolute() and ".." not in p.parts and "\\" not in name and "\0" not in name,"Unsafe archive path: "+name)
    return p.as_posix()

def safe_tar(p,dest):
    dest.mkdir()
    with tarfile.open(p,"r:gz") as t:
        seen=set()
        for m in t.getmembers():
            name=safe_rel(m.name)
            need(name not in seen,"Duplicate tar member: "+name)
            seen.add(name)
            need(m.isfile() or m.isdir() or m.issym() or m.islnk(),"Unsupported archive member: "+name)
        t.extractall(dest,filter="data")
    for path in dest.rglob("*"):
        if path.is_symlink():
            need(path.resolve(strict=True).is_relative_to(dest.resolve()),"Escaping symlink: "+str(path))

def safe_zip(p,dest):
    dest.mkdir()
    with zipfile.ZipFile(p) as z:
        seen=set()
        for i in z.infolist():
            name=safe_rel(i.filename)
            need(name not in seen,"Duplicate zip member: "+name)
            seen.add(name)
            need(not stat.S_ISLNK(i.external_attr>>16),"Unexpected runtime ZIP symlink")
        need(z.testzip() is None,"ZIP CRC failure: "+p.name)
        z.extractall(dest)

def verify_files(dest,records):
    need(isinstance(records,dict) and records,"Empty file inventory")
    for rel,r in records.items():
        p=dest/safe_rel(rel)
        need(p.resolve(strict=True).is_relative_to(dest.resolve()),"Manifest path escapes root: "+rel)
        if "symlink" in r:
            need(p.is_symlink() and os.readlink(p)==r["symlink"],"Symlink differs: "+rel)
        else:
            need(p.is_file() and not p.is_symlink() and digest(p)==r["sha256"],"File digest differs: "+rel)
            if "size" in r: need(p.stat().st_size==r["size"],"File size differs: "+rel)
            if "bytes" in r: need(p.stat().st_size==r["bytes"],"File size differs: "+rel)
    return len(records)

def ios_platform_metadata(cmds):
    # Use the same load-command source as the original runtime recovery audit.
    # Legacy iOS dylibs may use LC_VERSION_MIN_IPHONEOS instead of LC_BUILD_VERSION.
    records=[]
    for block in re.split(r"(?m)^Load command \d+\s*$",cmds):
        cmd=re.search(r"(?m)^\s*cmd\s+(\S+)\s*$",block)
        if not cmd: continue
        name=cmd[1]
        if name=="LC_BUILD_VERSION":
            platform=re.search(r"(?m)^\s*platform\s+(\S+)\s*$",block)
            need(platform and platform[1].upper() in {"2","IOS","IPHONEOS"},"Non-iOS LC_BUILD_VERSION: "+block.strip())
            floor=re.search(r"(?m)^\s*minos\s+(\d+(?:\.\d+){0,2})\s*$",block)
        elif name.startswith("LC_VERSION_MIN_"):
            need(name=="LC_VERSION_MIN_IPHONEOS","Non-iOS legacy platform command: "+name)
            floor=re.search(r"(?m)^\s*version\s+(\d+(?:\.\d+){0,2})\s*$",block)
        else:
            continue
        need(floor,"Missing minimum OS in "+name)
        version=(tuple(map(int,floor[1].split(".")))+(0,0))[:3]
        need(version>(0,0,0),"Invalid minimum iOS version")
        records.append((name,version))
    need(records,"No supported iOS platform load command")
    need(len({v for _,v in records})==1,"Conflicting iOS deployment versions")
    return {"commands":[n for n,_ in records],"minimum_ios":".".join(map(str,records[0][1]))}

def test_platform_metadata():
    cases=[
        ("Load command 3\n cmd LC_BUILD_VERSION\n platform IOS\n minos 17.0\n sdk 27.1\n","17.0.0"),
        ("Load command 3\n cmd LC_BUILD_VERSION\n platform 2\n minos 17.0\n","17.0.0"),
        ("Load command 3\n cmd LC_BUILD_VERSION\n platform IPHONEOS\n minos 17.0\n","17.0.0"),
        ("Load command 5\n cmd LC_VERSION_MIN_IPHONEOS\n version 8.0\n sdk 27.1\n","8.0.0"),
    ]
    for data,expected in cases:
        need(ios_platform_metadata(data)["minimum_ios"]==expected,"Platform parser fixture failed")
    bad=[
        "Load command 0\n cmd LC_BUILD_VERSION\n platform IOSSIMULATOR\n minos 17.0\n",
        "Load command 0\n cmd LC_BUILD_VERSION\n platform 7\n minos 17.0\n",
        "Load command 0\n cmd LC_BUILD_VERSION\n platform MACOS\n minos 17.0\n",
        "Load command 0\n cmd LC_VERSION_MIN_MACOSX\n version 14.0\n",
        "Load command 0\n cmd LC_BUILD_VERSION\n platform IOS\n",
        "Load command 0\n cmd LC_BUILD_VERSION\n platform IOS\n minos 0.0\n",
        cases[0][0]+cases[3][0],
        "",
    ]
    for data in bad:
        try: ios_platform_metadata(data)
        except ValueError: continue
        raise ValueError("Platform parser accepted invalid fixture")
    print("Platform metadata fixtures passed: modern, numeric, legacy and negative cases.",flush=True)

def inspect_binary(p,kind,host_tool=False):
    def run(*a): return subprocess.check_output(a,text=True)
    arch=run("xcrun","lipo","-archs",str(p)).split()
    need("arm64" in arch and set(arch)<={"arm64","arm64e"},"Unexpected architecture: "+str(p))
    if host_tool: need(arch==["arm64"],"Expected thin ARM64")
    slices={}
    for a in arch:
        header=run("xcrun","otool","-arch",a,"-hv",str(p))
        need(re.search(r"\b"+kind+r"\b",header),"Unexpected Mach-O file type: "+str(p))
        cmds=run("xcrun","otool","-arch",a,"-l",str(p))
        # Preserve the actual load commands in diagnostics even on failure.
        log=audit/"load-commands"
        log.mkdir(exist_ok=True)
        (log/(p.name+"-"+a+".txt")).write_text(cmds)
        platform=ios_platform_metadata(cmds)
        floor=tuple(map(int,platform["minimum_ios"].split(".")))
        if host_tool:
            need(floor<=(17,0,0),"Tool deployment floor exceeds 17: "+str(p))
        loads=run("xcrun","otool","-arch",a,"-L",str(p)).splitlines()[1:]
        names=[line.strip().split(" (",1)[0] for line in loads if line.strip()]
        id_name=None
        if kind=="DYLIB":
            ids=run("xcrun","otool","-arch",a,"-D",str(p)).splitlines()[1:]
            id_name=next((x.strip() for x in ids if x.strip()),None)
            need(id_name,"Missing dylib install name: "+str(p))
            names=[n for n in names if n!=id_name]
        for n in names+([id_name] if id_name else []):
            need(n.startswith(("/usr/lib/","/System/Library/","@rpath/","@loader_path/","@executable_path/")),"Unexpected dependency: "+n)
            need(not any(x in n for x in ("/Users/runner/","/Applications/Xcode",".compiler-workspace")),"Host build path: "+n)
        rpaths=re.findall(r"(?m)^\s*path (.+?) \(offset \d+\)\s*$",cmds)
        for n in rpaths:
            need(not any(x in n for x in ("/Users/runner/","/Applications/Xcode",".compiler-workspace")),"Host rpath: "+n)
        slices[a]={**platform,"install_name":id_name,"loads":names,"rpaths":rpaths}
    print("Validated native binary:",p.name,{a:x["commands"] for a,x in slices.items()},flush=True)
    return {"sha256":digest(p),"architectures":arch,**slices["arm64"],"slices":slices}

def audit_binary(key,p,kind,host_tool=False):
    try:
        return inspect_binary(p,kind,host_tool)
    except (ValueError,OSError,subprocess.CalledProcessError) as e:
        report.setdefault("binary_validation_errors",{})[key]=str(e)
        print("Binary validation failed:",key,str(e),flush=True)
        save()
        return None

def module_map(directory):
    result={}
    for p in directory.rglob("*"):
        if p.is_file() and not p.is_symlink():
            result[p.relative_to(directory).as_posix()]=digest(p)
    return result

def overlay_copy(src,dst):
    need(not dst.exists() and not dst.is_symlink(),"Overlay collision: "+str(dst))
    dst.parent.mkdir(parents=True,exist_ok=True)
    if src.is_dir(): shutil.copytree(src,dst,symlinks=True)
    else: shutil.copy2(src,dst)

def merge_zip(base,overlay,dest):
    # Append only absent paths; never replace original resources or emit duplicate entries.
    shutil.copyfile(base,dest)
    added,identical={},[]
    with zipfile.ZipFile(dest,"a",compression=zipfile.ZIP_DEFLATED,compresslevel=6,allowZip64=True) as z:
        original={i.filename:(i.CRC,i.file_size,i.compress_size,i.external_attr) for i in z.infolist()}
        need(len(original)==len(z.infolist()),"Baseline ZIP has duplicate entries")
        for p in sorted(overlay.rglob("*")):
            if p.is_dir() and not p.is_symlink(): continue
            rel=PREFIX+p.relative_to(overlay).as_posix()
            data=os.readlink(p).encode() if p.is_symlink() else p.read_bytes()
            pin=hashlib.sha256(data).hexdigest()
            if rel in original:
                with z.open(rel) as f: old=hashlib.file_digest(f,"sha256").hexdigest()
                need(old==pin,"Refusing to overwrite a different baseline resource: "+rel)
                mode=z.getinfo(rel).external_attr>>16
                need(stat.S_ISLNK(mode)==p.is_symlink(),"Resource type collision: "+rel)
                identical.append(rel)
                continue
            zi=zipfile.ZipInfo(rel,(1980,1,1,0,0,0))
            zi.create_system=3
            zi.external_attr=(p.lstat().st_mode & 0xffff)<<16
            zi.compress_type=zipfile.ZIP_DEFLATED
            z.writestr(zi,data,compress_type=zipfile.ZIP_DEFLATED,compresslevel=6)
            added[rel]=pin
    with zipfile.ZipFile(dest) as z:
        need(len(z.infolist())==len(original)+len(added),"Merged ZIP entry count mismatch")
        for name,meta in original.items():
            i=z.getinfo(name)
            need((i.CRC,i.file_size,i.compress_size,i.external_attr)==meta,"Baseline entry changed: "+name)
        for name,pin in added.items():
            with z.open(name) as f: need(hashlib.file_digest(f,"sha256").hexdigest()==pin,"Merged addition changed: "+name)
        need(z.testzip() is None,"Merged ZIP CRC failed")
    need(digest(base)==report["base_swift_toolchain_sha256"],"Original SwiftToolchain.zip modified")
    return {"original_entries":len(original),"added_entries":added,"identical_existing_entries":identical,
            "merged_sha256":digest(dest),"merged_bytes":dest.stat().st_size}

def main():
    root.mkdir()
    audit.mkdir()
    save()
    test_platform_metadata()
    downloads=root/"downloads"
    downloads.mkdir()
    for key,rid,aid,name,size,pin in INPUTS:
        release=gh_json(f"repos/{REPO}/releases/{rid}")
        need(release["draft"] is True,"Expected preserved draft release")
        matching=[x for x in release["assets"] if x["id"]==aid]
        need(len(matching)==1,"Release asset missing")
        a=matching[0]
        need(a["name"]==REMOTE_PREFIX[aid]+name and a["state"]=="uploaded" and a["size"]==size and a["digest"]=="sha256:"+pin,"Remote asset metadata mismatch: "+name)
        p=downloads/name
        download(f"repos/{REPO}/releases/assets/{aid}",p,size,pin)
        report["inputs"][key]={"release":rid,"asset":aid,"file":name,"bytes":size,"sha256":pin}
        save()
    # Use the exact same archived bytes, now in a durable producer draft.
    release=gh_json(f"repos/{REPO}/releases/470985503")
    need(release["draft"] and release["tag_name"]=="components-47621051890-1","Unexpected baseline release")
    matches=[a for a in release["assets"] if a["id"]==843743436]
    need(len(matches)==1,"Baseline release asset missing")
    a=matches[0]
    need(a["name"]=="15977225899.zip" and a["state"]=="uploaded" and a["size"]==BASE["size"] and a["digest"]=="sha256:"+BASE["sha256"],"Baseline release asset metadata mismatch")
    p=downloads/"baseline.zip"
    download(f"repos/{REPO}/releases/assets/843743436",p,BASE["size"],BASE["sha256"])
    report["baseline_restore"]={"release":470985503,"asset":843743436}
    with zipfile.ZipFile(p) as z:
        entries=[i for i in z.infolist() if not i.is_dir()]
        need(len(entries)==1 and PurePosixPath(entries[0].filename).name=="reassembled-toolchain.tar.gz","Unexpected baseline artifact layout")
        safe_rel(entries[0].filename)
        baseline_tar=root/"reassembled-toolchain.tar.gz"
        with z.open(entries[0]) as f,baseline_tar.open("wb") as out: shutil.copyfileobj(f,out)
    report["baseline_tar_sha256"]=digest(baseline_tar)
    p.unlink()
    baseline=root/"baseline"
    safe_tar(baseline_tar,baseline)
    need({p.name for p in baseline.iterdir()}=={"LLVM.xcframework","CoreCompilerSupportLibs","SwiftToolchain.zip"},"Unexpected baseline tar roots")
    basezip=baseline/"SwiftToolchain.zip"
    report["base_swift_toolchain_sha256"]=digest(basezip)
    save()
    overlay=root/"overlay"
    overlay.mkdir()
    packages=root/"swiftpm-candidates"
    packages.mkdir()
    extracted=root/"extracted"
    extracted.mkdir()
    binaries={}
    modules={}
    for key,rid,aid,name,size,pin in INPUTS:
        dest=extracted/key
        p=downloads/name
        if key=="runtimes":
            safe_zip(p,dest)
            m=json.loads((dest/"runtime-manifest.json").read_text())
            need(m["checkpoint"]==CHECKPOINT and m["llvm_revision"]==LLVM and not m["missing_required"],"Runtime cohort mismatch")
            files={n:r for n,r in m["files"].items() if r["status"]=="recovered-platform-checked"}
            need(len(files)==14,"Expected all 14 recovered runtimes")
            verify_files(dest,files)
            for n in sorted(files):
                overlay_copy(dest/n,overlay/"lib/clang/21/lib/darwin"/n)
                if n.endswith(".dylib"): binaries["runtimes/"+n]=audit_binary("runtimes/"+n,dest/n,"DYLIB")
            report["inputs"][key]["verified_files"]=len(files)
        elif key in {"sourcekit","clangd"}:
            safe_tar(p,dest)
            m=json.loads((dest/"candidate-manifest.json").read_text())
            need(m["checkpoint"]==CHECKPOINT and m["swift_revision"]==SWIFT and m["llvm_revision"]==LLVM and m["service"]==key,"Language-service cohort mismatch")
            report["inputs"][key]["verified_files"]=verify_files(dest,m["files"])
            binary=dest/safe_rel(m["binary"])
            binaries[key]=audit_binary(key,binary,"EXECUTE" if key=="clangd" else "DYLIB",True)
            if key=="clangd": overlay_copy(binary,overlay/"bin/clangd")
            else:
                framework=next((p for p in binary.parents if p.name=="sourcekitdInProc.framework"),None)
                component=framework or binary
                service=overlay/"lib/nyxian-language-services"
                overlay_copy(component,service/component.name)
                if (dest/"include/sourcekitd").is_dir():
                    overlay_copy(dest/"include/sourcekitd",service/"include/sourcekitd")
        else:
            safe_tar(p,dest)
            product=dest/key
            m=json.loads((product/"manifest.json").read_text())
            need(m["product"]==key and m["swift_revision"]==SWIFT and m["swiftpm_revision"]==SWIFTPM and m["target"]=="arm64-apple-ios17.0","SwiftPM cohort mismatch")
            report["inputs"][key]["verified_files"]=verify_files(product,m["files"])
            binaries[key]=audit_binary(key,product/("lib"+key+".dylib"),"DYLIB",True)
            modules[key]=module_map(product/"Modules")
            # Keep original bytes and distinct product boundaries. No linking together.
            shutil.copy2(p,packages/name)
        save()
    report["binary_inventory"]=binaries
    save()
    need(not report.get("binary_validation_errors"),"One or more native binary validations failed; see all recorded errors and load commands")
    # Inventory potential load-path matches, not a claim of device dyld resolution.
    baseline_names=set(p.name for p in (baseline/"CoreCompilerSupportLibs").rglob("*.dylib"))
    with zipfile.ZipFile(basezip) as z:
        baseline_names.update(PurePosixPath(n).name for n in z.namelist() if n.endswith(".dylib"))
    for key,info in binaries.items():
        edges=[]
        for n in info["loads"]:
            if n.startswith(("/usr/lib/","/System/Library/")):
                status="external iOS system; availability untested"
            else:
                basename=PurePosixPath(n).name
                possible=[k for k,x in binaries.items() if x["install_name"] and PurePosixPath(x["install_name"]).name==basename]
                status="candidate names: "+", ".join(possible) if possible else ("baseline name present; embedding/rpath unverified" if basename in baseline_names else "unresolved in current candidate inventory")
            edges.append({"load":n,"status":status})
        info["dependency_inventory"]=edges
    report["binary_inventory"]=binaries
    comparisons=[]
    keys=list(modules)
    for i,a in enumerate(keys):
        for b in keys[i+1:]:
            shared=modules[a].keys()&modules[b].keys()
            same=sorted(n for n in shared if modules[a][n]==modules[b][n])
            different=sorted(shared-set(same))
            comparisons.append({"products":[a,b],"same_module_files":len(same),
                                "different_shared_module_paths":different})
    report["swiftpm_module_comparisons"]=comparisons
    report["swiftpm_layout"]="isolated products; SwiftPMDataModel and SwiftPM must not be blindly merged or loaded together"
    save()
    merged=root/"SwiftToolchain-V4.zip"
    report["merge"]=merge_zip(basezip,overlay,merged)
    report["status"]="pinned inputs verified; additive compiler ZIP assembled; static dependency and module inventory recorded"
    report["dependency_closure"]="not certified; review unresolved/consumer-specific loads before embedding"
    save()
    output=root/"release"
    output.mkdir()
    payload=root/"V4-Toolchain-Additions.tar.gz"
    # No second copy of the ~1GB base in durable additions. Full merged ZIP is optional artifact.
    with tarfile.open(payload,"w:gz",compresslevel=6) as t:
        t.add(overlay,arcname="overlay/SwiftToolchain/usr")
        t.add(packages,arcname="swiftpm-candidates")
        t.add(audit/"assembly-report.json",arcname="assembly-report.json")
    parts=[]
    with payload.open("rb") as f:
        i=0
        while chunk:=f.read(12*1024*1024):
            path=output/f"V4-Toolchain-Additions.part-{i:03d}"
            path.write_bytes(chunk)
            parts.append({"name":path.name,"bytes":len(chunk),"sha256":digest(path)})
            i+=1
    manifest={"schema":1,"base":BASE,"base_tar_sha256":report["baseline_tar_sha256"],
              "base_swift_toolchain_sha256":report["base_swift_toolchain_sha256"],
              "merged_swift_toolchain":report["merge"],"inputs":report["inputs"],"payload_sha256":digest(payload),
              "payload_bytes":payload.stat().st_size,"parts":parts,
              "assembly_report_sha256":digest(audit/"assembly-report.json"),
              "private_r3_frameworks":"pending separate private Nyxian integration",
              "device_approved":False}
    (output/"assembly-manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")
    shutil.copy2(audit/"assembly-report.json",output/"assembly-report.json")
    h=hashlib.sha256()
    for r in parts:
        p=output/r["name"]
        need(digest(p)==r["sha256"],"Split part mismatch")
        h.update(p.read_bytes())
    need(h.hexdigest()==manifest["payload_sha256"],"Split reconstruction differs")
    with (output/"SHA256SUMS").open("w") as f:
        for p in sorted(output.iterdir()):
            if p.name!="SHA256SUMS": f.write(digest(p)+"  "+p.name+"\n")
    print("Assembled compiler resources without rebuilding. Additions split into",len(parts),"verified pieces.")
    print("Device execution, consumer dyld closure and native SwiftPM execution remain pending.")

if __name__=="__main__":
    try: main()
    except Exception as e:
        report["status"]="assembly failed"
        report["error"]=str(e)
        if audit.is_dir(): save()
        raise
