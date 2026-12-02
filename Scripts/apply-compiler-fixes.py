#!/usr/bin/env python3
"""Port the native-iOS source fixes from Nyxian Extended; fail on source drift."""
import argparse
from pathlib import Path

BAREMETAL = "compiler-rt/lib/builtins/CMakeLists.txt"
EXTERNAL = "llvm/cmake/modules/LLVMExternalProjectUtils.cmake"
BUILTINS = "compiler-rt/cmake/builtin-config-ix.cmake"
CONFIG = "compiler-rt/cmake/config-ix.cmake"
BARE_OLD = "  add_subdirectory(macho_embedded)"
BARE_NEW = "  # Nyxian native iOS profile: omit standalone bare-metal Mach-O archives."
LTO_OLD = "\n".join(("    if(CLANG_IN_TOOLCHAIN AND TARGET LLVMgold)",
                       "      list(APPEND ARG_DEPENDS LLVMgold)", "    endif()"))
LTO_NEW = LTO_OLD + "\n" + "\n".join((
    "    # Nyxian: wait for the native Darwin LTO plugin before linking runtimes.",
    "    if(APPLE AND CLANG_IN_TOOLCHAIN AND TARGET LTO)",
    "      list(APPEND ARG_DEPENDS LTO)", "    endif()"))
RUNTIME = {
    BUILTINS: (("set(DARWIN_osx_BUILTIN_MIN_VER 10.7)", "set(DARWIN_osx_BUILTIN_MIN_VER 11.0)"),
               ("set(DARWIN_ios_BUILTIN_MIN_VER 6.0)", "set(DARWIN_ios_BUILTIN_MIN_VER 15.0)")),
    CONFIG: (("set(DARWIN_ios_MIN_VER 9.0)", "set(DARWIN_ios_MIN_VER 15.0)"),
             ("set(DEFAULT_SANITIZER_MIN_OSX_VERSION 10.13)", "set(DEFAULT_SANITIZER_MIN_OSX_VERSION 11.0)")),
}


def replace_once(text, old, new, label):
    # Count outside the replacement so the LTO replacement may contain its anchor.
    if text.count(new) == 1 and old not in text.replace(new, "", 1):
        return text
    if text.count(old) == 1 and new not in text:
        return text.replace(old, new, 1)
    raise ValueError(f"Unexpected or ambiguous source: {label}")


def apply(root, modern=False):
    edits = {}
    for relative, pairs in ((BAREMETAL, ((BARE_OLD, BARE_NEW),)),
                            (EXTERNAL, ((LTO_OLD, LTO_NEW),)), *RUNTIME.items()):
        path = root / relative
        original = path.read_text()
        updated = original
        for old, new in pairs:
            if relative in RUNTIME and not modern:
                # Never silently reuse a modern checkout as a legacy build.
                if updated.count(old) != 1 or new in updated:
                    raise ValueError(f"Legacy runtime source mismatch: {relative}; use a clean checkout")
            else:
                updated = replace_once(updated, old, new, relative)
        edits[path] = (original, updated)
    # Validate all anchors before writing any source file.
    for path, (original, updated) in edits.items():
        if original != updated:
            path.write_text(updated)
            print(f"Patched {path.relative_to(root)}")
    print(f"Native iOS compiler fixes ready; runtime profile: {'modern (experimental)' if modern else 'legacy'}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("llvm_root", type=Path)
    parser.add_argument("--modern-runtime-targets", action="store_true")
    args = parser.parse_args()
    try:
        apply(args.llvm_root, args.modern_runtime_targets)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Compiler fix failed: {error}\n")
