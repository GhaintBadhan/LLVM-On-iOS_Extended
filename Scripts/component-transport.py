#!/usr/bin/env python3
"""Split, pin, and restore a single-cohort component store without tar extraction."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import shutil
import tarfile
import tempfile

spec=importlib.util.spec_from_file_location("snapshot",Path(__file__).with_name("component-snapshot.py"))
s=importlib.util.module_from_spec(spec)
spec.loader.exec_module(s)
LIMIT=1000*1024*1024
def require(ok,msg):
    if not ok:
        raise ValueError(msg)

def asset(p):
    require(p.is_file() and not p.is_symlink(),"Missing regular asset: "+str(p))
    return {"name":p.name,"size":p.stat().st_size,"sha256":s.digest(p)}

def pack(store,out,pin,limit=LIMIT):
    m=s.verify(store,pin)
    require(not out.exists(),"New asset directory required")
    out.mkdir(parents=True)
    shutil.copyfile(store/"manifest.json",out/"snapshot.json")
    records={}
    for g in s.GROUPS:
        # Store only regular file bytes. Symlinks are reconstructed from the
        # pinned snapshot metadata, never extracted from a tar archive.
        archive=out/(g+".tar.gz")
        with tarfile.open(archive,"w:gz",compresslevel=3) as t:
            for name,rec in sorted(m["components"][g].items()):
                if rec["type"]=="file":
                    p=store/g/s.relative(name)
                    info=tarfile.TarInfo(name)
                    info.size=rec["size"]
                    info.mode=rec["mode"]
                    with p.open("rb") as f:
                        t.addfile(info,f)
        parts=[]
        with archive.open("rb") as f:
            i=0
            while True:
                chunk=f.read(min(limit,8*1024*1024))
                if not chunk: break
                require(i<10000,"Too many archive parts")
                p=out/f"{g}.part-{i:04d}"
                n=0
                with p.open("wb") as q:
                    while chunk:
                        q.write(chunk); n+=len(chunk)
                        if n==limit: break
                        chunk=f.read(min(limit-n,8*1024*1024))
                parts.append(asset(p)); i+=1
        archive.unlink()
        records[g]=parts
    meta={"schema":1,"kind":"modular-v2-component-store","snapshot":asset(out/"snapshot.json"),
          "cohort":m["cohort"],"groups":records}
    (out/"transport.json").write_text(json.dumps(meta,sort_keys=True,indent=2)+"\n")
    return s.digest(out/"transport.json")

def inspect(directory,pin,commit=None):
    p=directory/"transport.json"
    require(re.fullmatch(r"[0-9a-f]{64}",pin) and s.digest(p)==pin,"Transport manifest pin mismatch")
    m=json.loads(p.read_text())
    require(m["schema"]==1 and m["kind"]=="modular-v2-component-store","Wrong transport schema")
    require(set(m["groups"])==set(s.GROUPS),"Incomplete component groups")
    if commit is not None:
        require(m["cohort"]["commit"]==commit,"Producer commit mismatch")
    require(m["snapshot"]["name"]=="snapshot.json","Invalid snapshot name")
    records=[m["snapshot"]]
    for g in s.GROUPS:
        parts=m["groups"][g]
        require(0<len(parts)<=10000,"Missing or excessive parts")
        for i,a in enumerate(parts):
            require(a["name"]==f"{g}.part-{i:04d}","Non-contiguous component parts")
            require(0<a["size"]<=LIMIT,"Invalid component part size")
        records.extend(parts)
    for a in records:
        require(isinstance(a["size"],int) and a["size"]>0 and re.fullmatch(r"[0-9a-f]{64}",a["sha256"]),"Invalid asset record")
    return m,records

class Parts:
    """Sequential reader for tar streaming, no concatenated scratch archive."""
    def __init__(self, paths):
        self.paths=iter(paths); self.f=None
    def read(self,n):
        require(n>=0,"Unbounded read")
        out=bytearray()
        while len(out)<n:
            if self.f is None:
                p=next(self.paths,None)
                if p is None: break
                self.f=p.open("rb")
            b=self.f.read(n-len(out))
            if not b:
                self.f.close(); self.f=None
            else: out.extend(b)
        return bytes(out)
    def close(self):
        if self.f: self.f.close()

def unpack(directory,out,pin,commit=None):
    m,records=inspect(directory,pin,commit)
    for a in records:
        require(asset(directory/a["name"])==a,"Asset integrity mismatch: "+a["name"])
    sm=json.loads((directory/"snapshot.json").read_text())
    require(sm["cohort"]==m["cohort"] and set(sm["components"])==set(s.GROUPS),"Snapshot cohort/groups mismatch")
    require(not out.exists(),"New snapshot destination required")
    out.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as td:
        tmp=Path(td)/"store"; tmp.mkdir()
        shutil.copyfile(directory/"snapshot.json",tmp/"manifest.json")
        for g in s.GROUPS:
            items=sm["components"][g]
            require(all(s.group(n)==g for n in items),"Component path mismatch")
            names=set(items)
            for name in names:
                require(not any(str(p) in names for p in s.relative(name).parents),"File/symlink ancestor conflict")
            regular={n for n,r in items.items() if r["type"]=="file"}
            seen=set()
            reader=Parts([directory/a["name"] for a in m["groups"][g]])
            try:
                with tarfile.open(fileobj=reader,mode="r|gz") as t:
                    for info in t:
                        name=info.name
                        require(name in regular and name not in seen and info.isfile(),"Unexpected tar member: "+name)
                        rec=items[name]
                        require(info.size==rec["size"],"Wrong member size")
                        dest=tmp/g/s.relative(name)
                        dest.parent.mkdir(parents=True,exist_ok=True)
                        with dest.open("xb") as f: shutil.copyfileobj(t.extractfile(info),f)
                        dest.chmod(rec["mode"])
                        require(s.record(dest)==rec,"Member integrity mismatch")
                        seen.add(name)
                require(seen==regular,"Missing members")
            finally: reader.close()
            for name,rec in items.items():
                if rec["type"]=="symlink":
                    dest=tmp/g/s.relative(name)
                    # Refuse ancestor symlinks before creating any children.
                    require(not any(p.is_symlink() for p in dest.parents if p.is_relative_to(tmp)),"Symlink ancestor")
                    dest.parent.mkdir(parents=True,exist_ok=True)
                    require(not dest.exists() and not dest.is_symlink(),"Symlink collision")
                    require(not Path(rec["target"]).is_absolute(),"Absolute symlink")
                    dest.symlink_to(rec["target"])
        s.verify(tmp,m["snapshot"]["sha256"])
        tmp.rename(out)
    return m["snapshot"]["sha256"]

def test():
    with tempfile.TemporaryDirectory() as td:
        root=Path(td); src=root/"src"; store=root/"store"; files=root/"assets"
        for n in (s.INSTALL+"/lib/libLLVMCore.a",s.INSTALL+"/lib/libswiftFrontend.a",
                  s.INSTALL+"/bin/swiftc","Headers/llvm-c/Core.h",*s.CMARK_FILES):
            p=src/n;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(n.encode())
        (src/s.INSTALL/"bin/swift").symlink_to("swiftc")
        pin=s.capture(src,store,{"commit":"a"*40})
        tp=pack(store,files,pin,limit=64)
        sp=unpack(files,root/"unpacked",tp,"a"*40)
        assert sp==pin
        s.restore(root/"unpacked",root/"restored",sp)
        assert (root/"restored"/s.INSTALL/"bin/swift").is_symlink()
        for bad in ("b"*40,):
            try: unpack(files,root/"bad",tp,bad)
            except ValueError: pass
            else: raise AssertionError("Cross-cohort restore accepted")
        p=next(files.glob("cmark.part-*"));p.write_bytes(b"changed")
        try: unpack(files,root/"bad",tp)
        except ValueError: pass
        else: raise AssertionError("Corrupt part accepted")
        assert not (root/"bad").exists()
    print("Split component archive round-trip, pinned identity, symlinks and corruption tests passed.")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode",choices=("pack","inspect","unpack","test"))
    p.add_argument("--store",type=Path)
    p.add_argument("--directory",type=Path)
    p.add_argument("--pin")
    p.add_argument("--commit")
    a=p.parse_args()
    if a.mode=="test": test()
    elif a.mode=="pack": print(pack(a.store,a.directory,a.pin))
    elif a.mode=="inspect":
        for x in inspect(a.directory,a.pin,a.commit)[1]: print(x["name"])
    else: print(unpack(a.directory,a.store,a.pin,a.commit))

if __name__=="__main__": main()
