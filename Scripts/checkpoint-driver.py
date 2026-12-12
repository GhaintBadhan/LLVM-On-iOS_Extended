#!/usr/bin/env python3
"""Install and supervise the checkpoint hook for the pinned Swift build driver."""
import argparse
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import math

HERE = Path(__file__).resolve().parent
PATCHES = {
    "class BuildScriptInvocation(object):":
        "from swift_build_support.swift_build_support import nyxian_checkpoint_hook\n\n\nclass BuildScriptInvocation(object):",
    "    def execute(self):\n":
        "    @nyxian_checkpoint_hook.invocation\n    def execute(self):\n",
    "    def _execute_action(self, action_name):\n":
        "    @nyxian_checkpoint_hook.impl_action\n    def _execute_action(self, action_name):\n",
    "    def execute_product_build_steps(self, product_class, host_target):\n":
        "    @nyxian_checkpoint_hook.product_action\n    def execute_product_build_steps(self, product_class, host_target):\n",
}


def install(root):
    path = root / "swift/utils/swift_build_support/swift_build_support/build_script_invocation.py"
    source = path.read_text()
    for old, new in PATCHES.items():
        if new in source:
            if source.count(new) != 1:
                raise RuntimeError("Duplicate checkpoint hook")
            continue
        if source.count(old) != 1:
            raise RuntimeError("Unsupported Swift driver layout: " + old.strip())
        source = source.replace(old, new, 1)
    compile(source, str(path), "exec")
    path.write_text(source) if path.read_text() != source else None
    hook = HERE / "nyxian_checkpoint_hook.py"
    dest = path.with_name(hook.name)
    if not dest.exists() or dest.read_bytes() != hook.read_bytes():
        shutil.copyfile(hook, dest)


def group_alive(pid):
    try:
        os.killpg(pid, 0)
        return True
    except ProcessLookupError:
        return False


def install_targets(root):
    path = root / "swift/utils/swift_build_support/swift_build_support/products/cmake_product.py"
    src = path.read_text()
    anchor = '            cmake_opts = [self.build_dir, "--config", build_type]\n'
    patch = anchor + """            if is_llvm:
                from ..nyxian_checkpoint_hook import component_targets
                component_targets(self, ["env"] + cmake_build + cmake_opts + ["--"] + build_args + _cmake.build_args())
"""
    if src.count(anchor) != 1:
        raise RuntimeError("Unsupported CMake driver layout for component build")
    if patch not in src:
        src = src.replace(anchor, patch)
        compile(src, str(path), "exec")
        path.write_text(src)


class BuildFailure(RuntimeError):
    pass


def attempt(root, status, seconds, max_actions):
    install(root)
    ledger = root / ".nyxian-checkpoint/actions.json"
    status.unlink(missing_ok=True)
    env = dict(os.environ, NYXIAN_CHECKPOINT_LEDGER=str(ledger),
               NYXIAN_CHECKPOINT_STATUS=str(status),
               NYXIAN_CHECKPOINT_MAX_ACTIONS=str(max_actions))
    goal = env.get("COMPILER_GOAL", "full")
    if goal in ("core", "clang", "lld", "pair"):
        install_targets(root)
    if goal in ("llvm", "swift", "cmark"):
        env["NYXIAN_STOP_AFTER_ACTION"] = {
            "llvm": "product:iphoneos-arm64:llvm",
            "swift": "impl:iphoneos-arm64-swift-build",
            "cmark": "product:iphoneos-arm64:cmark"}[goal]
    command = ["make", "-o", "swift"]
    if goal == "staged":
        command.append(".SwiftToolchain-iphoneos")
    elif (root / ".SwiftToolchain-iphoneos").is_file() and goal == "full":
        command.extend(["-j2", "package-existing", "framework-existing"])
    else:
        command.append("LLVM.xcframework")
    process = subprocess.Popen(command,
                               cwd=root, env=env, start_new_session=True)
    interrupted = False
    try:
        code = process.wait(timeout=seconds)
    except subprocess.TimeoutExpired:
        print("NYXIAN: soft deadline reached; interrupting compiler group", flush=True)
        interrupted = True
        try:
            os.killpg(process.pid, signal.SIGINT)
        except ProcessLookupError:
            pass
        try:
            code = process.wait(timeout=90)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            raise RuntimeError("Compiler did not stop cleanly; no new checkpoint will be saved")
    # Never archive a workspace with a still-running compiler in this process group.
    for _ in range(30):
        if not group_alive(process.pid):
            break
        time.sleep(1)
    else:
        os.killpg(process.pid, signal.SIGKILL)
        raise RuntimeError("Compiler subprocesses still active; refusing checkpoint")
    if code == 0 and not status.exists():
        if goal == "staged" and (root / ".SwiftToolchain-iphoneos").is_file():
            status.write_text(json.dumps({"reason": "component-ready", "component": goal}))
            return "ready"
        if goal != "full":
            raise RuntimeError("Requested component boundary was not reached")
        print("NYXIAN: toolchain build completed", flush=True)
        return "complete"
    if interrupted:
        data = json.loads(ledger.read_text()) if ledger.exists() else []
        if not isinstance(data, list) or not all(isinstance(x, str) for x in data):
            raise RuntimeError("Invalid action ledger; refusing checkpoint")
        status.write_text(json.dumps({"reason": "interrupted-action-retry",
                                      "completed_actions": len(data)}, indent=2) + "\n")
        return "checkpoint"
    if status.exists():
        data = json.loads(status.read_text())
        if (data.get("reason") == "component-ready" and data.get("component") == goal
                and goal in ("core", "clang", "lld", "pair") and code != 0):
            return "ready"
        if (data.get("reason") == "completed-action-boundary" and code != 0
                and ledger.exists() and data.get("completed_actions") == len(json.loads(ledger.read_text()))):
            if goal in ("llvm", "swift", "cmark") and data["last_completed_action"] == env["NYXIAN_STOP_AFTER_ACTION"]:
                return "ready"
            return "checkpoint"
    raise BuildFailure("Compiler failed with exit code %d; not a checkpoint" % code)


def run(root, status, minutes, max_actions):
    deadline = time.monotonic() + minutes * 60
    try:
        return attempt(root, status, minutes * 60, max_actions)
    except BuildFailure:
        left = math.floor(deadline - time.monotonic())
        if os.environ.get("RETRY_BUILD") != "true" or left < 60:
            raise
        print("::warning::Retrying failed build once using existing Ninja state", flush=True)
        return attempt(root, status, left, max_actions)


def test():
    # Exercise the actual hook in fresh processes, including replay and hard
    # failures. No compiler or network is required for this test.
    fixture = """
import os
from pathlib import Path
from types import SimpleNamespace
from nyxian_checkpoint_hook import invocation, impl_action, product_action
class Product:
    @staticmethod
    def product_name(): return 'cmark'
class Fake:
    args = SimpleNamespace(legacy_impl=False, dry_run=False)
    @invocation
    def execute(self):
        self.execute_product_build_steps(Product, 'macosx-arm64')
        self._execute_action(os.environ.get('TEST_FIRST','macosx-arm64-llvm-build'))
        if os.environ.get('TEST_PRODUCT_LLVM'):
            self.execute_product_build_steps(SimpleNamespace(product_name=lambda: 'llvm'), 'iphoneos-arm64')
        else:
            self._execute_action('iphoneos-arm64-llvm-build')
        if os.environ.get('TEST_CHAIN'):
            self._execute_action('iphoneos-arm64-swift-build')
            self._execute_action('package')
    @impl_action
    def _execute_action(self, action_name):
        if os.environ.get('TEST_FAIL') == action_name:
            raise RuntimeError('intentional compiler failure')
        with open(os.environ['TEST_LOG'], 'a') as f: f.write(action_name+'\\n')
    @product_action
    def execute_product_build_steps(self, product_class, host_target):
        with open(os.environ['TEST_LOG'], 'a') as f: f.write(product_class.product_name() + '\\n')
Fake().execute()
"""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        ledger, status, log = (root / n for n in ("ledger.json", "status.json", "log"))
        env = dict(os.environ, PYTHONPATH=str(HERE),
                   NYXIAN_CHECKPOINT_LEDGER=str(ledger),
                   NYXIAN_CHECKPOINT_STATUS=str(status),
                   NYXIAN_CHECKPOINT_MAX_ACTIONS="1", TEST_LOG=str(log))
        def call(expected, **extra):
            p = subprocess.run([sys.executable, "-c", fixture], env=dict(env, **extra),
                               capture_output=True, text=True)
            if p.returncode != expected:
                raise RuntimeError("Unexpected test exit: " + p.stdout + p.stderr)
        call(75)
        assert json.loads(ledger.read_text()) == ["product:macosx-arm64:cmark"]
        assert log.read_text().splitlines() == ["cmark"]
        status.unlink()
        call(75)
        assert len(json.loads(ledger.read_text())) == 2
        assert log.read_text().splitlines() == ["cmark", "macosx-arm64-llvm-build"]
        status.unlink()
        call(1, TEST_FIRST="changed")
        assert not status.exists()
        call(1, TEST_FAIL="iphoneos-arm64-llvm-build")
        assert len(json.loads(ledger.read_text())) == 2 and not status.exists()
        call(0)
        assert log.read_text().splitlines() == ["cmark", "macosx-arm64-llvm-build", "iphoneos-arm64-llvm-build"]
        assert len(json.loads(ledger.read_text())) == 3
        # An exact component boundary must not skip prerequisites.
        ledger.unlink()
        log.unlink()
        call(75, NYXIAN_CHECKPOINT_MAX_ACTIONS="10", NYXIAN_STOP_AFTER_ACTION="impl:macosx-arm64-llvm-build")
        assert log.read_text().splitlines() == ["cmark", "macosx-arm64-llvm-build"]
        assert json.loads(status.read_text())["last_completed_action"] == "impl:macosx-arm64-llvm-build"
        status.unlink()
        call(0, NYXIAN_CHECKPOINT_MAX_ACTIONS="10", NYXIAN_STOP_AFTER_ACTION="impl:macosx-arm64-llvm-build")
        assert log.read_text().splitlines() == ["cmark", "macosx-arm64-llvm-build", "iphoneos-arm64-llvm-build"]
        ledger.unlink()
        log.unlink()
        chain = dict(TEST_CHAIN="1", NYXIAN_PROTECT_LLVM="1", NYXIAN_CHECKPOINT_MAX_ACTIONS="100",
                     NYXIAN_STOP_AFTER_ACTION="impl:iphoneos-arm64-swift-build")
        for component in ("llvm", "swift"):
            call(75, **chain)
            assert json.loads(status.read_text())["last_completed_action"] == f"impl:iphoneos-arm64-{component}-build"
            status.unlink()
        call(0, **chain)
        assert log.read_text().splitlines() == ["cmark", "macosx-arm64-llvm-build",
            "iphoneos-arm64-llvm-build", "iphoneos-arm64-swift-build", "package"]
        ledger.unlink()
        log.unlink()
        chain["TEST_PRODUCT_LLVM"] = "1"
        for key in ("product:iphoneos-arm64:llvm", "impl:iphoneos-arm64-swift-build"):
            call(75, **chain)
            assert json.loads(status.read_text())["last_completed_action"] == key
            status.unlink()
        call(0, **chain)
        assert log.read_text().splitlines() == ["cmark", "macosx-arm64-llvm-build", "llvm",
                                                "iphoneos-arm64-swift-build", "package"]
        # Check the source transformation, its idempotence and syntax.
        fake = root / "swift/utils/swift_build_support/swift_build_support/build_script_invocation.py"
        fake.parent.mkdir(parents=True)
        fake.write_text("class BuildScriptInvocation(object):\n"
                        "    def execute(self):\n        pass\n"
                        "    def _execute_action(self, action_name):\n        pass\n"
                        "    def execute_product_build_steps(self, product_class, host_target):\n        pass\n")
        install(root)
        first = fake.read_bytes()
        install(root)
        assert fake.read_bytes() == first
    print("Checkpoint hook self-test passed: boundaries, replay, mismatch, failure, patch idempotence")


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("test")
    cmd = sub.add_parser("run")
    cmd.add_argument("--root", type=Path, required=True)
    cmd.add_argument("--status", type=Path, required=True)
    cmd.add_argument("--minutes", type=int, required=True)
    cmd.add_argument("--max-actions", type=int, required=True)
    args = parser.parse_args()
    if args.command == "test":
        test()
    else:
        if not 5 <= args.minutes <= 210 or not 1 <= args.max_actions <= 1000:
            parser.error("minutes must be 5..210; max-actions 1..1000")
        result = run(args.root.resolve(), args.status.resolve(), args.minutes, args.max_actions)
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            out.write("result=" + result + "\n")


if __name__ == "__main__":
    main()
