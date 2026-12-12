# Compiler verification — Phase 4

## Gates on completed compiler output

- XCFramework contains one arm64 iPhoneOS device slice; required LLVM, Clang, LLD and Swift headers exist.
- Archive native members are inspected for ARM64, object file type and iOS platform when tagged. Untagged and bitcode members are explicitly counted as limitations.
- Existing CMark symbol check remains mandatory.
- Primary compiler executables and support dylibs must be iOS ARM64 Mach-O files. Dependency load commands are recorded, not claimed to be fully resolved.
- ZIP integrity is checked by the existing workflow; primary compiler bytes inside ZIP must match the installed build. Archive, ZIP and primary binaries receive SHA-256 hashes.
- Xcode's host clang/ld compile and link a CMark iOS executable using the actual packaged static archive; output Mach-O is checked, not executed.

## Still required before integration or a production release

1. Complete a real checkpoint/restore and compiler build on the pinned revision.
2. Inspect the dependency inventory for install-name and rpath issues in Nyxian's packaging context.
3. Build Nyxian CoreCompiler against the exact framework headers/libraries; verify Swift, Clang and LLD C++ ABI/API compatibility.
4. On an iPhone, compile and link C, C++, Objective-C, Objective-C++, Swift and mixed-language projects with the new toolchain. Test SDK imports, error diagnostics, repeated linking, existing Velora compilation and launch.
5. Confirm compiler binary versions and device compatibility, including previously reported ABI/linker regressions. No source upgrade is part of Phase 4.

`make preflight` uses synthetic Mach-O and archive fixtures; it does not require Xcode or a compiler download. A failed static or host-link check blocks final artifact upload. Full device tests are not claimed by a green preflight.

## Regression checks for measurement changes

Run `make preflight` for the compiler workflow. Run `python3 Scripts/test-performance.py` separately with Python 3 and a C compiler. It tests exit codes, driver outputs when reports cannot be written, mismatched hosts and a synthetic device callback.

With `measure_slices=false`, the workflow calls the driver directly. With measurement enabled, check the same actions and outputs. Confirm that checkpoint jobs preserve the tag and pin and that failed builds cannot produce a candidate. See [performance methodology](Docs/Performance.md).
