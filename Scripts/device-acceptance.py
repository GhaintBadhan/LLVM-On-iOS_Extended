#!/usr/bin/env python3
"""Record human-observed device acceptance without pretending to run iOS tests."""
import argparse
import json
import re
from pathlib import Path

TESTS={
 "core":["install_launch","offline_launch","c_compile","objc_compile","cpp_compile","objcxx_compile",
         "swift_compile","mixed_language_bridge","mach_o_link","ipa_export_install","signed_app_launch",
         "nyxian_self_build","velora_compile","velora_launch_playback"],
 "swiftpm":["local_package","mixed_c_swift_package","resource_bundle","binary_target","pinned_remote_dependency","offline_rebuild"],
 "language_services":["sourcekit_diagnostics","sourcekit_completion","clangd_diagnostics","clangd_completion"],
 "debugger":["lldb_attach_supported_target","breakpoint","continue"],
}
def require(ok,msg):
    if not ok: raise ValueError(msg)

def template(pin,profile):
    require(re.fullmatch(r"[0-9a-f]{64}",pin),"Invalid candidate SHA-256")
    groups=["core"] if profile=="core" else list(TESTS)
    return {"schema":1,"candidate_sha256":pin,"profile":profile,"device_model":"","ios_version":"",
            "nyxian_commit":"","observed_by":"human tester","tests":{
                name:{"status":"pending","notes":""} for g in groups for name in TESTS[g]},
            "production_approved":False}

def validate(data,pin):
    expected=template(pin,data["profile"])
    require(data["schema"]==1 and data["candidate_sha256"]==pin,"Candidate mismatch")
    require(data["profile"] in ("core","full"),"Unknown profile")
    require(data["production_approved"] is False and data["observed_by"]=="human tester","Invalid approval claim")
    require(set(data["tests"])==set(expected["tests"]),"Missing/unexpected tests")
    for result in data["tests"].values():
        require(result["status"] in ("pending","passed","failed","blocked"),"Unknown status")
        require(isinstance(result["notes"],str),"Invalid notes")
        if result["status"]!="pending": require(result["notes"].strip(),"Recorded result requires notes")
    complete=all(t["status"]=="passed" for t in data["tests"].values())
    if complete:
        require(data["device_model"].strip() and re.fullmatch(r"\d+(\.\d+){1,2}",data["ios_version"])
                and re.fullmatch(r"[0-9a-f]{40}",data["nyxian_commit"]),"Missing device/build provenance")
    return {"status":"all requested tests reported passed" if complete else "acceptance incomplete",
            "passed":sum(t["status"]=="passed" for t in data["tests"].values()),
            "total":len(data["tests"]),"independently_verified":False,"production_approved":False}

def test():
    pin="a"*64; d=template(pin,"full")
    assert validate(d,pin)["status"]=="acceptance incomplete"
    for t in d["tests"].values(): t.update(status="passed",notes="synthetic fixture")
    d.update(device_model="fixture",ios_version="17.0",nyxian_commit="b"*40)
    assert validate(d,pin)["passed"]==len(d["tests"])
    for bad in ("c"*64,):
        try: validate(d,bad)
        except ValueError: pass
        else: raise AssertionError("Mismatched candidate accepted")
    print("Device acceptance schema fixtures passed (no device tests executed).")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode",choices=("template","verify","test"))
    p.add_argument("--pin")
    p.add_argument("--profile",choices=("core","full"),default="core")
    p.add_argument("--file",type=Path)
    a=p.parse_args()
    try:
        if a.mode=="test": test()
        elif a.mode=="template":
            require(not a.file.exists(),"Refusing to overwrite results")
            a.file.write_text(json.dumps(template(a.pin,a.profile),indent=2)+"\n")
        else:
            result=validate(json.loads(a.file.read_text()),a.pin)
            print(json.dumps(result,indent=2))
            if result["status"]=="acceptance incomplete": raise SystemExit(2)
    except (ValueError,OSError,KeyError,TypeError) as e: p.exit(1,f"Acceptance record rejected: {e}\n")
if __name__=="__main__": main()
