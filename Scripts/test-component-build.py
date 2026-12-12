"""Exercise the supervisor with Make, a miniature Swift driver and a shared Ninja graph."""
import json
import os
from pathlib import Path
import runpy
import shutil
import tempfile

driver = runpy.run_path(str(Path(__file__).with_name("checkpoint-driver.py")))
run = driver["run"]

with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    status = root / "status.json"
    modules = root / "swift/utils/swift_build_support/swift_build_support"
    products = modules / "products"
    products.mkdir(parents=True)
    (modules / "build_script_invocation.py").write_text("""class BuildScriptInvocation(object):
    def execute(self):
        pass
    def _execute_action(self, action_name):
        pass
    def execute_product_build_steps(self, product_class, host_target):
        pass
""")
    (products / "cmake_product.py").write_text("""def build(self):
        is_llvm = True
        cmake_build = ["sh", "build.sh"]
        build_type = "Release"
        build_args = []
        _cmake = self
        if is_llvm:
            cmake_opts = [self.build_dir, "--config", build_type]
""")
    (root / "probe.py").write_text("""from types import SimpleNamespace
from swift_build_support.swift_build_support.products.cmake_product import build
from swift_build_support.swift_build_support.nyxian_checkpoint_hook import Pause
try:
    build(SimpleNamespace(build_dir='llvm-iphoneos-arm64', args=SimpleNamespace(cmake_generator='Ninja'),
                          build_args=lambda: []))
except Pause:
    raise SystemExit(75)
""")
    (root / "build.sh").write_text('cd "$1" || exit 1\nshift 4\nexec ninja -j2 "$@"\n')
    graph = root / "llvm-iphoneos-arm64"
    graph.mkdir()
    (graph / "build.ninja").write_text("""rule compile
  command = echo $out >> log && touch $out
build LLVMCore: compile
build LLVMAArch64CodeGen: compile LLVMCore
build clangFrontend: compile LLVMCore
build lldMachO: compile LLVMCore
""")
    export = runpy.run_path(str(Path(__file__).with_name("export-targets.py")))["export"]
    directory = root / "build/LLVMClangSwift_iphoneos/llvm-iphoneos-arm64/lib"
    directory.mkdir(parents=True)
    archive = directory / "libLLVMCore.a"
    archive.write_bytes(b"!<arch>\nfixture")
    status.write_text(json.dumps({"targets": ["LLVMCore"]}))
    export(root, status, root / "output")
    assert (root / "output/libLLVMCore.a").read_bytes() == archive.read_bytes()
    archive.write_bytes(b"invalid archive")
    try:
        export(root, status, root / "bad")
    except ValueError:
        pass
    else:
        raise AssertionError("Invalid archive accepted")
    make = root / "Makefile"
    make.write_text('LLVM.xcframework:\n\tPYTHONPATH=swift/utils python3 probe.py\n')
    if shutil.which("ninja"):
        for goal in ("core", "pair", "clang", "lld"):
            os.environ["COMPILER_GOAL"] = goal
            assert run(root, status, 5, 100) == "ready"
            assert json.loads(status.read_text())["component"] == goal
        assert sorted((graph / "log").read_text().splitlines()) == sorted(
            ["LLVMCore", "LLVMAArch64CodeGen", "clangFrontend", "lldMachO"])
    else:
        print("Skipping native Ninja graph test (ninja unavailable)")
    os.environ.update(COMPILER_GOAL="full", RETRY_BUILD="true")
    make.write_text("LLVM.xcframework:\n\techo attempt >> attempts\n\ttest -f prior || (touch prior && exit 1)\n")
    assert run(root, status, 5, 100) == "complete"
    assert (root / "attempts").read_text().splitlines() == ["attempt"] * 2
    make.write_text("LLVM.xcframework:\n\techo retry >> failed\n\tfalse\n")
    try:
        run(root, status, 5, 100)
    except driver["BuildFailure"]:
        assert (root / "failed").read_text().splitlines() == ["retry"] * 2
        assert not status.exists()
    else:
        raise AssertionError("Persistent failure treated as success")
    make.write_text(""".SwiftToolchain-iphoneos:
	touch $@
package-existing framework-existing:
	touch $@
""")
    os.environ["COMPILER_GOAL"] = "staged"
    assert run(root, status, 5, 100) == "ready"
    os.environ["COMPILER_GOAL"] = "full"
    assert run(root, status, 5, 100) == "complete"
    assert all((root / name).exists() for name in ("package-existing", "framework-existing"))
print("Component supervisor fixtures passed")
