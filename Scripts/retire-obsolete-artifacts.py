import json, os, subprocess
from pathlib import Path
plan = json.loads(Path("Docs/artifact-retirement.json").read_text())
repo = plan["repo"]
assert os.environ["GITHUB_REPOSITORY"] == repo
def api(endpoint):
    return json.loads(subprocess.check_output(["gh", "api", endpoint], text=True))
def assets(rid):
    r = api(f"repos/{repo}/releases/{rid}")
    assert r["draft"], rid
    return {a["name"]: a for a in r["assets"]}
# Check all exact consolidated copies and original retained assets before deleting.
release_plan = json.loads(Path("Docs/release-consolidation.json").read_text())
for t in release_plan["targets"]:
    remote = assets(t["id"])
    expected = [(x["name"], x["size"], x["digest"]) for x in t["original_assets"]]
    expected += [(x["destination"], x["size"], x["digest"]) for x in t["copies"]]
    if t["id"] == 470985503:
        expected += [(x["name"], x["size"], x["digest"]) for x in release_plan["artifacts"]]
    for name, size, digest in expected:
        a = remote[name]
        assert a["state"] == "uploaded" and a["size"] == size and a["digest"] == digest, name
assert api(f"repos/{repo}/releases/470957712")["draft"]
# Enumerate current inventory; only delete explicitly recorded IDs, never new artifacts.
pages = subprocess.check_output(["gh", "api", "--paginate", "--slurp", f"repos/{repo}/actions/artifacts?per_page=100"], text=True)
live = {a["id"]: a for page in json.loads(pages) for a in page["artifacts"]}
for a in plan["retire"]:
    if a["id"] in live:
        actual = live[a["id"]]
        assert actual["name"] == a["name"] and actual["size_in_bytes"] == a["size"], a
count = 0
size = 0
for a in plan["retire"]:
    if a["id"] not in live:
        continue
    if os.environ["DELETE_APPROVED"] == "true":
        subprocess.run(["gh", "api", "--method", "DELETE", f"repos/{repo}/actions/artifacts/{a['id']}"], check=True)
    count += 1
    size += a["size"]
with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
    f.write(f"Mode: {os.environ['DELETE_APPROVED']}; obsolete artifacts: {count}; bytes: {size}. Retained diagnostics untouched.\n")
