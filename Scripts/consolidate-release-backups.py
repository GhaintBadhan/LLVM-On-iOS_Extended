#!/usr/bin/env python3
"""Copy exact pinned assets into retained draft releases; never delete or publish."""
import hashlib, json, os, subprocess, tempfile, time
from pathlib import Path

plan = json.loads(Path("Docs/release-consolidation.json").read_text())
repo = plan["repo"]
assert os.environ["GITHUB_REPOSITORY"] == repo
def gh_json(endpoint):
    return json.loads(subprocess.check_output(["gh", "api", endpoint], text=True))
def assets(rid):
    return gh_json(f"repos/{repo}/releases/{rid}/assets?per_page=100")
def draft(rid, tag):
    r = gh_json(f"repos/{repo}/releases/{rid}")
    assert r["draft"] and r["tag_name"] == tag, (rid, tag)
def matches(a, name, size, digest):
    return a["name"] == name and a["state"] == "uploaded" and a["size"] == size and a.get("digest") == digest
def verify_file(p, size, digest):
    with p.open("rb") as f:
        actual = "sha256:" + hashlib.file_digest(f, "sha256").hexdigest()
    assert p.stat().st_size == size and actual == digest, p.name
def fetch(endpoint, p, size, digest, accept):
    with p.open("wb") as f:
        subprocess.run(["gh", "api", "-H", "Accept: " + accept, endpoint], stdout=f, check=True)
    verify_file(p, size, digest)
def upload(t, p, size, digest):
    current = [a for a in assets(t["id"]) if a["name"] == p.name]
    if current:
        assert len(current) == 1 and matches(current[0], p.name, size, digest), p.name
    else:
        subprocess.run(["gh", "release", "upload", t["tag"], "--repo", repo, str(p)], check=True)
    for _ in range(6):
        current = [a for a in assets(t["id"]) if a["name"] == p.name]
        if len(current) == 1 and matches(current[0], p.name, size, digest):
            return current[0]["id"]
        time.sleep(5)
    raise RuntimeError("Remote asset verification failed: " + p.name)
report = []
with tempfile.TemporaryDirectory() as d:
    root = Path(d)
    for t in plan["targets"]:
        draft(t["id"], t["tag"])
        for a in t["original_assets"]:
            actual = [x for x in assets(t["id"]) if x["id"] == a["id"]]
            assert len(actual) == 1 and matches(actual[0], a["name"], a["size"], a["digest"])
        for a in t["copies"]:
            draft(a["release"], a["tag"])
            original = gh_json(f"repos/{repo}/releases/assets/{a['asset']}")
            assert matches(original, a["name"], a["size"], a["digest"])
            p = root / a["destination"]
            fetch(f"repos/{repo}/releases/assets/{a['asset']}", p, a["size"], a["digest"], "application/octet-stream")
            new = upload(t, p, a["size"], a["digest"])
            report.append(dict(a, target_release=t["id"], target_asset=new))
            p.unlink()
    t = plan["targets"][0]
    for a in plan["artifacts"]:
        m = gh_json(f"repos/{repo}/actions/artifacts/{a['id']}")
        assert not m["expired"] and m["size_in_bytes"] == a["size"] and m["digest"] == a["digest"]
        p = root / a["name"]
        fetch(f"repos/{repo}/actions/artifacts/{a['id']}/zip", p, a["size"], a["digest"], "application/vnd.github+json")
        new = upload(t, p, a["size"], a["digest"])
        report.append(dict(a, target_release=t["id"], target_asset=new))
        p.unlink()
    for t in plan["targets"]:
        p = root / "consolidation-manifest.json"
        p.write_text(json.dumps([x for x in report if x["target_release"] == t["id"]], indent=2, sort_keys=True) + "\n")
        with p.open("rb") as f:
            digest = "sha256:" + hashlib.file_digest(f, "sha256").hexdigest()
        upload(t, p, p.stat().st_size, digest)
        p.unlink()
    print("Verified", len(report), "copied assets. Original releases and artifacts unchanged.")
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
        f.write("Verified **" + str(len(report)) + "** copied assets in the two existing retained draft releases. No originals deleted.\n")
