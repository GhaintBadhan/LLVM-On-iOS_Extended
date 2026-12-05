#!/usr/bin/env python3
"""Conservative offline SwiftPM plan from trusted, already evaluated manifests."""
import argparse
import hashlib
import json
from pathlib import Path
import plistlib
import re
import subprocess
import tempfile

def require(ok, message):
    if not ok:
        raise ValueError(message)

def inside(root, path):
    p = path.resolve(strict=True)
    require(p.is_relative_to(root), f"Path outside workspace: {path}")
    return p

def run(args):
    p = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=180)
    require(p.returncode == 0, f"{args[0]} failed: {p.stderr[-6000:]}")
    return p.stdout.strip()

def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

def order(graph):
    visiting, done, result = set(), set(), []
    def walk(node):
        require(node in graph, f"Unknown dependency: {node}")
        require(node not in visiting, f"Dependency cycle at {node}")
        if node in done:
            return
        visiting.add(node)
        for dep in sorted(graph[node]):
            walk(dep)
        visiting.remove(node)
        done.add(node)
        result.append(node)
    for node in sorted(graph):
        walk(node)
    return result

def xcframework(path):
    require(path.suffix == ".xcframework" and path.is_dir(), "Only local unpacked XCFramework binary targets are inventoried")
    with (path / "Info.plist").open("rb") as f:
        data = plistlib.load(f)
    result = []
    seen = set()
    for lib in data["AvailableLibraries"]:
        identifier = lib["LibraryIdentifier"]
        require(identifier not in seen, "Duplicate XCFramework slice")
        seen.add(identifier)
        slice_dir = inside(path, path / identifier)
        binary = inside(slice_dir, slice_dir / lib["LibraryPath"])
        require(binary.is_file() or binary.suffix == ".framework" and binary.is_dir(), "Invalid XCFramework library")
        if "HeadersPath" in lib:
            require(inside(slice_dir, slice_dir / lib["HeadersPath"]).is_dir(), "Missing XCFramework headers")
        arches = lib["SupportedArchitectures"]
        require(isinstance(arches, list) and arches, "Missing XCFramework architectures")
        result.append({"identifier": identifier, "platform": lib["SupportedPlatform"],
                       "variant": lib.get("SupportedPlatformVariant"), "architectures": arches,
                       "library": binary.relative_to(path).as_posix()})
    require(result, "Empty XCFramework")
    return result

def plan(workspace, root_package, manifests):
    workspace = workspace.resolve()
    root_package = inside(workspace, root_package)
    graph, packages, targets = {}, {}, {}
    blockers = []
    active = set()
    def key(p):
        return p.relative_to(workspace).as_posix()
    def block(p, target, reason):
        blockers.append({"package": key(p), "target": target, "reason": reason})
    def load_package(p):
        k = key(p)
        require(k not in active, f"Package dependency cycle: {k}")
        if k in packages:
            return
        active.add(k)
        require(k in manifests, f"Missing evaluated manifest for {k}")
        data = manifests[k]
        manifest = inside(workspace, p / "Package.swift")
        require(manifest.is_file(), "Missing Package.swift")
        if list(p.glob("Package@swift-*.swift")):
            block(p, None, "Version-specific manifests require selected-manifest provenance")
        package = {"name": data["name"], "manifest_sha256": sha(manifest), "tools_version": data["toolsVersion"],
                   "platforms": data.get("platforms", []), "products": {}, "local_dependencies": {}}
        packages[k] = package
        for item in data.get("dependencies", []):
            if set(item) != {"fileSystem"}:
                block(p, None, "Remote/registry dependency requires separate resolution and trusted vendoring")
                continue
            require(isinstance(item["fileSystem"], list) and len(item["fileSystem"]) == 1, "Invalid filesystem dependency")
            dep = item["fileSystem"][0]
            ident = dep["identity"].lower()
            require(ident not in package["local_dependencies"], "Duplicate dependency identity")
            dest = inside(workspace, p / dep["path"])
            require(dest.is_dir(), "Local package is not a directory")
            package["local_dependencies"][ident] = key(dest)
            load_package(dest)
        for prod in data.get("products", []):
            require(prod["name"] not in package["products"], "Duplicate product")
            package["products"][prod["name"]] = prod["targets"]
        for t in data.get("targets", []):
            name, kind = t["name"], t["type"]
            require(isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9_.-]+", name) and name not in (".",".."),
                    "Unsupported target name")
            node = k + "::" + name
            require(node not in targets, "Duplicate target")
            graph[node] = set()
            info = {"type": kind, "resources": [], "manifest_settings": t.get("settings", []),
                    "dependencies": t.get("dependencies", [])}
            targets[node] = info
            if kind in ("plugin", "macro", "system"):
                block(p, name, f"{kind} target requires additional execution or system integration")
            elif kind == "binary":
                if t.get("url") or not t.get("path"):
                    block(p, name, "Remote binary requires trusted download and checksum validation")
                else:
                    binary = inside(workspace, p / t["path"])
                    info["binary_slices"] = xcframework(binary)
                    block(p, name, "Binary target needs actual slice ABI, link and signing verification")
            elif kind in ("regular", "executable", "test"):
                default = ("Tests/" if kind == "test" else "Sources/") + name
                source = inside(workspace, p / (t.get("path") or default))
                require(source.is_dir(), "Target source path is not a directory")
                info["source_path"] = key(source)
                for resource in t.get("resources", []):
                    rp = inside(workspace, source / resource["path"])
                    require(rp.is_relative_to(source), "Resource outside target source directory")
                    info["resources"].append({"path": key(rp), "rule": resource["rule"]})
            else:
                block(p, name, f"Unsupported target type {kind}")
            if t.get("pluginUsages"):
                block(p, name, "Build tool/command plugin execution not implemented")
            if t.get("settings"):
                block(p, name, "Target settings inventoried; translating compiler flags needs consumer validation")
        active.remove(k)
    load_package(root_package)
    for k, package in packages.items():
        for name, members in package["products"].items():
            require(all(k+"::"+m in graph for m in members), f"Unknown target in product {name}")
        for node in [n for n in targets if n.startswith(k+"::")]:
            for dep in targets[node]["dependencies"]:
                require(isinstance(dep, dict) and len(dep) == 1, "Invalid target dependency")
                kind, values = next(iter(dep.items()))
                require(isinstance(values, list) and values, "Invalid dependency fields")
                name = values[0]
                if kind in ("target","byName") and k+"::"+name in graph:
                    graph[node].add(k+"::"+name)
                    if any(v is not None for v in values[1:]):
                        block(workspace/k, node, "Conditional target dependency requires platform evaluation")
                elif kind == "product" and len(values) >= 2 and isinstance(values[1], str):
                    dep_key = package["local_dependencies"].get(values[1].lower())
                    if dep_key is None or name not in packages[dep_key]["products"]:
                        block(workspace/k, node, f"Unresolved product {name}")
                    else:
                        graph[node].update(dep_key+"::"+m for m in packages[dep_key]["products"][name])
                    if any(v is not None for v in values[2:]):
                        block(workspace/k, node, "Product aliases/conditions require consumer evaluation")
                else:
                    block(workspace/k, node, f"Unresolved or unsupported dependency {name}")
    return {"schema":1, "status":"blocked" if blockers else "local graph inventoried",
            "root":key(root_package), "packages":packages, "targets":targets,
            "graph":{n:sorted(d) for n,d in graph.items()}, "dependency_order":order(graph),
            "blockers":blockers, "native_build":"not tested", "source_hashes":"manifest only; not a source lock"}

def collect(workspace, p, swift, manifests):
    p = inside(workspace, p)
    k = p.relative_to(workspace).as_posix()
    if k in manifests:
        return
    # Package.swift is executable code. Only call this on explicit trusted inputs.
    data = json.loads(run([swift, "package", "--package-path", str(p), "dump-package"]))
    manifests[k] = data
    for item in data.get("dependencies", []):
        if set(item) == {"fileSystem"}:
            dep = item["fileSystem"][0]
            collect(workspace, p / dep["path"], swift, manifests)

def put(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data)

def fixture(root):
    app, dep = root/"App", root/"Dep"
    put(dep/"Package.swift", '// swift-tools-version: 5.9\nimport PackageDescription\nlet package = Package(name:"Dep", products:[.library(name:"Dep",targets:["Dep"])], targets:[.target(name:"CDep"),.target(name:"Dep",dependencies:["CDep"],resources:[.copy("sample.txt")])])\n')
    put(dep/"Sources/CDep/include/CDep.h", "int fixture_value(void);\n")
    put(dep/"Sources/CDep/CDep.c", '#include "CDep.h"\nint fixture_value(void){return 42;}\n')
    put(dep/"Sources/Dep/Dep.swift", 'import CDep\nimport Foundation\npublic func probe() -> String { let text = try! String(contentsOf: Bundle.module.url(forResource:"sample",withExtension:"txt")!, encoding:.utf8); return "\\(fixture_value()):\\(text)" }\n')
    put(dep/"Sources/Dep/sample.txt", "resource")
    put(app/"Package.swift", '// swift-tools-version: 5.9\nimport PackageDescription\nlet package = Package(name:"App", dependencies:[.package(path:"../Dep")], targets:[.executableTarget(name:"App",dependencies:[.product(name:"Dep",package:"Dep")])])\n')
    put(app/"Sources/App/main.swift", 'import Dep\nprint(probe())\n')
    return app, dep

def host_probe(swift):
    with tempfile.TemporaryDirectory() as td:
        root = Path(td).resolve()
        app, dep = fixture(root)
        manifests = {}
        collect(root, app, swift, manifests)
        result = plan(root, app, manifests)
        require(result["status"] == "local graph inventoried", f"Fixture graph blocked: {result['blockers']}")
        require(result["dependency_order"] == ["Dep::CDep","Dep::Dep","App::App"], "Unexpected dependency order")
        args = [swift,"build","--package-path",str(app),"--scratch-path",str(root/"build")]
        run(args)
        binary_dir = Path(run(args+["--show-bin-path"]))
        require(run([str(binary_dir/"App")]) == "42:resource", "Host fixture output mismatch")
        return {"status":"host local package fixture passed","host_swift_version":run([swift,"--version"]),
                "dependency_order":result["dependency_order"],"features":["local source dependency","C and Swift targets","resource bundle","executable build/run"],
                "network_isolation":"not enforced; fixture has no remote dependencies","native_swiftpm":"not tested"}

def selftest():
    def reject(fn):
        try:
            fn()
        except (ValueError,OSError,KeyError):
            return
        raise AssertionError("Expected failure")
    with tempfile.TemporaryDirectory() as td:
        root = Path(td).resolve()
        app, dep = fixture(root)
        def target(n, kind="regular", dependencies=(), resources=()):
            return {"name":n,"type":kind,"dependencies":list(dependencies),"resources":list(resources)}
        def manifest(n, deps, products, ts):
            return {"name":n,"toolsVersion":{"_version":"5.9.0"},"dependencies":deps,"products":products,"targets":ts}
        m = {"App":manifest("App",[{"fileSystem":[{"identity":"dep","path":str(dep)}]}],[],
                            [target("App","executable",[{"product":["Dep","Dep",None,None]}])]),
             "Dep":manifest("Dep",[],[{"name":"Dep","targets":["Dep"]}],
                            [target("CDep"),target("Dep",dependencies=[{"byName":["CDep",None]}],
                                    resources=[{"path":"sample.txt","rule":{"copy":{}}}])])}
        result = plan(root,app,m)
        assert result["status"] == "local graph inventoried"
        assert result["dependency_order"] == ["Dep::CDep","Dep::Dep","App::App"]
        m["Dep"]["targets"][0]["dependencies"] = [{"target":["Dep",None]}]
        reject(lambda:plan(root,app,m))
        m["Dep"]["targets"][0]["dependencies"] = []
        m["App"]["dependencies"].append({"sourceControl":[{"identity":"remote"}]})
        assert plan(root,app,m)["status"] == "blocked"
        m["App"]["dependencies"].pop()
        m["App"]["dependencies"][0]["fileSystem"][0]["path"] = "/"
        reject(lambda:plan(root,app,m))
        binary = root/"Test.xcframework"
        put(binary/"ios-arm64/libTest.a","fixture")
        (binary/"Info.plist").write_bytes(plistlib.dumps({"AvailableLibraries":[{"LibraryIdentifier":"ios-arm64",
              "LibraryPath":"libTest.a","SupportedArchitectures":["arm64"],"SupportedPlatform":"ios"}]}))
        assert xcframework(binary)[0]["platform"] == "ios"
        (binary/"ios-arm64/libTest.a").unlink()
        reject(lambda:xcframework(binary))
    print("SwiftPM local graph, resource, binary metadata and rejection fixtures passed.")

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("test","plan","export","host-probe","verify"))
    p.add_argument("--workspace", type=Path)
    p.add_argument("--package", type=Path)
    p.add_argument("--manifests", type=Path, help="JSON map of workspace-relative package paths to dump-package objects")
    p.add_argument("--swift", default="swift")
    p.add_argument("--trusted-manifests", action="store_true", help="Explicit permission to execute Package.swift on host")
    p.add_argument("--root", type=Path, help="Completed compiler workspace for verify")
    p.add_argument("--report", type=Path)
    a = p.parse_args()
    try:
        if a.mode == "test":
            selftest()
            return
        if a.mode == "host-probe":
            result = host_probe(a.swift)
        elif a.mode == "verify":
            require(a.root and a.report, "verify requires --root and --report")
            report = json.loads(a.report.read_text())
            try:
                result = host_probe(a.swift)
            except (ValueError,OSError,KeyError,TypeError,subprocess.TimeoutExpired) as e:
                result = {"status":"host local package fixture failed","error":str(e),"native_swiftpm":"not tested"}
            installed = a.root / "SwiftToolchain-iphoneos"
            result["candidate_swiftpm_files"] = sorted(str(p.relative_to(installed)) for p in installed.rglob("*") if p.is_file() and (p.name in ("swift-package","swift-build","swift-run","swift-test") or p.name.startswith(("libPackageDescription","libPackagePlugin"))))
            result["candidate_swiftpm_files_status"] = "inventory only; native ABI, execution and completeness not certified"
            report["swiftpm_compatibility"] = result
            a.report.write_text(json.dumps(report,indent=2)+"\n")
            require(result["status"] == "host local package fixture passed", "Host SwiftPM fixture failed; inspect report")
            print("Host SwiftPM fixture passed; native SwiftPM remains untested.")
            return
        elif a.mode == "export":
            require(a.workspace and a.package and a.trusted_manifests, "export requires workspace, package and explicit --trusted-manifests")
            workspace = a.workspace.resolve()
            result = {}
            collect(workspace, workspace / a.package, a.swift, result)
        else:
            require(a.workspace and a.package and a.manifests, "plan requires workspace, package and evaluated manifests")
            result = plan(a.workspace, a.workspace / a.package, json.loads(a.manifests.read_text()))
        output = json.dumps(result, indent=2) + "\n"
        if a.report:
            a.report.write_text(output)
        else:
            print(output,end="")
        if result.get("status") == "blocked":
            p.exit(2,"Package plan has unresolved integration blockers; inspect report.\n")
    except (ValueError,OSError,KeyError,TypeError,subprocess.TimeoutExpired) as e:
        p.exit(1,f"SwiftPM compatibility failed: {e}\n")

if __name__ == "__main__":
    main()
