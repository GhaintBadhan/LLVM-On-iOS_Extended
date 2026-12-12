"""Checkpoint Swift's actual product actions, without changing compiler flags."""
import functools
import json
import os
from pathlib import Path

_cursor = 0
_new = 0
_started = False


class Pause(BaseException):
    """An intentional boundary, not a failed compiler action."""


def _write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w") as file:
        json.dump(value, file, indent=2)
        file.write("\n")
        file.flush()
        os.fsync(file.fileno())
    os.replace(tmp, path)


def _ledger():
    path = Path(os.environ["NYXIAN_CHECKPOINT_LEDGER"])
    data = json.loads(path.read_text()) if path.exists() else []
    if not isinstance(data, list) or not all(isinstance(x, str) for x in data):
        raise RuntimeError("Invalid checkpoint action ledger")
    return path, data


def invocation(fn):
    @functools.wraps(fn)
    def wrapped(self, *args, **kwargs):
        global _started
        if "NYXIAN_CHECKPOINT_LEDGER" not in os.environ:
            return fn(self, *args, **kwargs)
        if _started or self.args.legacy_impl or self.args.dry_run:
            raise RuntimeError("Checkpoint mode requires one non-legacy, real Swift driver invocation")
        _started = True
        try:
            result = fn(self, *args, **kwargs)
        except Pause:
            raise SystemExit(75)
        _, data = _ledger()
        if _cursor != len(data):
            raise RuntimeError("Swift action sequence ended before replaying the saved ledger")
        return result
    return wrapped


def _perform(key, fn, *args, **kwargs):
    global _cursor, _new
    if "NYXIAN_CHECKPOINT_LEDGER" not in os.environ:
        return fn(*args, **kwargs)
    path, data = _ledger()
    if _cursor < len(data):
        if data[_cursor] != key:
            raise RuntimeError("Checkpoint order changed at action %d: expected %r, got %r"
                               % (_cursor, data[_cursor], key))
        print("NYXIAN REUSE: " + key, flush=True)
        _cursor += 1
        return None
    stop = os.environ.get("NYXIAN_STOP_AFTER_ACTION", "")
    boundaries = {stop} if stop else set()
    if os.environ.get("NYXIAN_PROTECT_LLVM") == "1":
        # Swift 6.4.2 routes LLVM through execute_product_build_steps.
        boundaries.update({"product:iphoneos-arm64:llvm", "impl:iphoneos-arm64-llvm-build"})
    # Only stop after a newly completed exact action; never skip prerequisites.
    if _new >= int(os.environ["NYXIAN_CHECKPOINT_MAX_ACTIONS"]) or (_new > 0 and data[-1] in boundaries):
        _write(os.environ["NYXIAN_CHECKPOINT_STATUS"],
               {"reason": "completed-action-boundary", "next_action": key,
                "last_completed_action": data[-1] if data else None,
                "completed_actions": len(data)})
        print("NYXIAN CHECKPOINT before: " + key, flush=True)
        raise Pause()
    print("NYXIAN START: " + key, flush=True)
    result = fn(*args, **kwargs)
    data.append(key)
    _write(path, data)
    _cursor += 1
    _new += 1
    print("NYXIAN COMPLETE: " + key, flush=True)
    return result


def impl_action(fn):
    @functools.wraps(fn)
    def wrapped(self, action_name):
        return _perform("impl:" + action_name, fn, self, action_name)
    return wrapped


def product_action(fn):
    @functools.wraps(fn)
    def wrapped(self, product_class, host_target):
        key = "product:%s:%s" % (host_target, product_class.product_name())
        return _perform(key, fn, self, product_class, host_target)
    return wrapped


def component_targets(product, command):
    """Run requested targets inside the configured LLVM graph, before 'all'."""
    import subprocess
    goal = os.environ.get("COMPILER_GOAL", "full")
    if goal not in ("core", "clang", "lld", "pair"):
        return
    build = Path(product.build_dir)
    if build.name != "llvm-iphoneos-arm64":
        return
    if product.args.cmake_generator != "Ninja" or not (build / "build.ninja").is_file():
        raise RuntimeError("Component targets require the configured iOS Ninja graph")
    targets = {"core": ["LLVMCore", "LLVMAArch64CodeGen"],
               "clang": ["clangFrontend"], "lld": ["lldMachO"],
               "pair": ["clangFrontend", "lldMachO"]}[goal]
    # Ninja owns parallelism, generated headers and shared dependency locking.
    subprocess.run(command + targets, check=True)
    _, actions = _ledger()
    _write(os.environ["NYXIAN_CHECKPOINT_STATUS"],
           {"reason": "component-ready", "component": goal, "targets": targets,
            "completed_actions": len(actions)})
    # Leave the enclosing LLVM action uncommitted until its full install runs.
    raise Pause()
