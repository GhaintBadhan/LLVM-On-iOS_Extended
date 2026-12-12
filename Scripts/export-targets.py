"""Export selected static archives alongside a resumable build workspace."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys


def export(root, status, destination):
    targets = json.loads(status.read_text()).get("targets", [])
    if not targets:
        return
    directory = root / "build/LLVMClangSwift_iphoneos/llvm-iphoneos-arm64/lib"
    files = {}
    destination.mkdir()
    for name in targets:
        if name not in {"LLVMCore", "LLVMAArch64CodeGen", "clangFrontend", "lldMachO"}:
            raise ValueError("Unknown archive target")
        archive = directory / ("lib" + name + ".a")
        if archive.is_symlink() or not archive.is_file() or archive.stat().st_size <= 8:
            raise ValueError(f"Missing or empty archive {archive}")
        copy = destination / archive.name
        shutil.copyfile(archive, copy)
        digest = hashlib.sha256()
        with copy.open("rb") as stream:
            if stream.read(8) != b"!<arch>\n":
                raise ValueError(f"Expected ordinary static archive {archive}")
            stream.seek(0)
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        files[archive.name] = digest.hexdigest()
    settings = {key: os.environ.get(key) for key in
                ("GITHUB_SHA", "SWIFT_BRANCH", "LLVM_BACKEND_PROFILE", "LLVM_LANGUAGE_SERVICES",
                 "LLVM_OPTIMIZATION_PROFILE", "MODERN_RUNTIME_TARGETS", "RUNNER_IMAGE")}
    (destination / "manifest.json").write_text(json.dumps(
        {"settings": settings, "archives_sha256": files}, indent=2) + "\n")


if __name__ == "__main__":
    export(*map(Path, sys.argv[1:]))
