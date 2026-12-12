# Phase 11 — runtime compatibility

The producer now inspects Mach-O load commands directly on macOS or Linux fixtures. It does not execute iOS binaries or change their load commands, code signatures, or source compiler versions.

## Gates

- Every Phase 10 native executable is a graph root; selected Clangd is included. Walk required, weak, lazy, upward and reexported dylib loads recursively. Preserve loader-relative paths and inherited rpaths; detect dependency cycles.
- Validate every reached native binary as ARM64 iPhoneOS, check its minimum deployment version against the declared iOS 17.0 floor, and record dylib install names and compatibility versions. Reject build-host paths and package escapes. Compare local dylib current version to its requested compatibility version.
- Missing required dependencies in the modeled standalone toolchain block a candidate. Missing weak/lazy loads are warnings, not proof that optional code paths work. Multiple local candidates are reported.
- Verify reached toolchain binaries against ZIP entries, including final-component symlinks and their targets.
- Audit CoreCompilerSupportLibs and selected in-process SourceKit separately: the Nyxian app executable and its Frameworks search paths are not present in this producer, so unresolved app-relative dependencies are integration findings, not certified closures. Non-system absolute build-host paths remain errors.
- The verification report is retained with build logs even if the gate fails. New release manifests require a passing audit and record its status and script hashes; old manifests remain readable.

## Deliberate limitations

This is a conservative static model, not a complete dyld simulator. It does not establish iOS shared-cache availability, exact runtime loader search semantics, signing, entitlement compatibility, app-bundle relocation, runtime dlopen calls, or Swift/Clang/LLD ABI. It does not prove the integrity of every ZIP entry or fully validate intermediate-directory symlinks. It does not automatically copy missing libraries or rewrite rpaths; use the report to choose exact compatible libraries and packaging changes after a real build. Target SDK libraries, compiler-rt archives, Swift target runtime libraries and SDK platform compatibility need separate Phase 12 tests.

## Integration acceptance

1. Build a fresh baseline on the cumulative producer commit. Older checkpoint commits cannot be silently reused.
2. Review all errors, warnings and integration findings. Check exact missing library provenance and licenses before staging additional files.
3. Validate the Nyxian app's actual executable, embedded libraries, framework layout, rpaths, install names, signatures and deployment compatibility after packaging.
4. On a real iPhone, test Swift and C-family compilation, linking, runtime startup, library loading, Nyxian self-build and Velora. Repeat with SourceKit and Clangd separately before combining experiments.

## Compiler and runtime build settings

- Preserve the original Mach-O linker patch, mandatory CMark archives and working-directory correction.
- Exclude standalone bare-metal Mach-O builtins while retaining ordinary Darwin builtins and code-generation targets.
- Make native Darwin runtime linking wait for the LTO plugin.
- Validate all 14 previously unresolved CMark definitions before assembling the XCFramework.
- The default runtime profile keeps upstream deployment floors. `MODERN_RUNTIME_TARGETS=true make all` enables experimental compiler-rt floors (macOS 11.0 and iOS 15.0 for the migrated settings), without changing the Swift compiler's iOS 17.0 host target. Use separate fresh source/build workspaces for each profile.
