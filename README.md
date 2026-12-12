# LLVM-On-iOS Extended

A fork of [emexlab/LLVM-On-iOS](https://github.com/emexlab/LLVM-On-iOS), the build system for native iOS Swift, LLVM, Clang and LLD compiler infrastructure used by Nyxian. The compiler sources are fetched from upstream; this repository is not a complete compiler source tree.

## Baseline

- Swift source tag: `swift-6.4.0-RELEASE` (the LLVM revision is selected by Swift's upstream checkout configuration).
- Host for full builds: Apple Silicon macOS with Xcode and the iPhoneOS SDK, CMake, Ninja, Python 3, Git, zip/unzip and standard build tools.
- Compiler host target: arm64 iPhoneOS; the current preset uses an iOS 17.0 deployment floor.
- No compiler feature or version upgrades in Phase 1. SourceKit and Clangd remain disabled.

## Build and check

```sh
git clone https://github.com/GhaintBadhan/LLVM-On-iOS_Extended.git
cd LLVM-On-iOS_Extended
make preflight
make all
make verify-swift-toolchain
```

Preflight runs without downloading the compiler or requiring an SDK. A full build is expensive and may exceed the GitHub-hosted runner limit. The manual workflow defaults to a full Swift 6.4.2 ARM64 release build with up to five sequential compiler jobs, one retry per job within its time budget, and component backups. Native SwiftPM, SourceKit and clangd are opt-in. For automatic continuation see [runner handoff](MODULAR-BUILD.md#automatic-runner-handoff). See [modular build instructions](MODULAR-BUILD.md). Completed builds create durable draft toolchain candidates; see [release and restore instructions](RELEASES.md).

## Generated deliverables

- `LLVM.xcframework` — static compiler archive and headers.
- `CoreCompilerSupportLibs/` — compiler support dynamic libraries.
- `SwiftToolchain.zip` — packaged native Swift/Clang toolchain.

CoreCompiler's integration wrapper lives in Nyxian Extended. The initial checks validate archive shape and primary executable architecture/platform; full ABI, link and device tests remain required. Build artifacts are not production releases. Review upstream component licenses and any redistribution constraints before distributing binaries.

`make clean` removes generated deliverables and keeps fetched sources and compiler intermediates. The iOS deployment floor is controlled by the Swift preset; the script's default mirrors it.

## Phase 2: migrated Nyxian compiler fixes

- Preserve the original Mach-O linker patch, mandatory CMark archives and working-directory correction.
- Exclude standalone bare-metal Mach-O builtins while retaining ordinary Darwin builtins and code-generation targets.
- Make native Darwin runtime linking wait for the LTO plugin.
- Validate all 14 previously unresolved CMark definitions before assembling the XCFramework.
- The default runtime profile keeps upstream deployment floors. `MODERN_RUNTIME_TARGETS=true make all` enables experimental compiler-rt floors (macOS 11.0 and iOS 15.0 for the migrated settings), without changing the Swift compiler's iOS 17.0 host target. Use separate fresh source/build workspaces for each profile.

`make preflight` includes synthetic source fixtures; it does not replace a real compiler build or on-device tests.

## Phase 4: compiler verification

The completed-build job now verifies the XCFramework device slice, selected public headers, every native archive object, the 14 CMark symbols, primary executables, support dylibs, packaged compiler identity and a host-driven iOS CMark compile/link probe. It produces `verification-report.json` with hashes, dependency load commands and explicit limitations. Untagged ARM64 objects and bitcode are counted, not falsely certified as iOS. The host probe uses Xcode's clang and linker, not the embedded compiler; actual Swift/C-family compilation, LLD, full Nyxian ABI and device execution remain integration tests. See [verification plan](VERIFICATION.md).

## Phase 5: permanent toolchain candidates

Completed builds that pass Phase 4 gates create uniquely named draft GitHub releases with split assets, pinned SHA-256 manifests, source revisions, tracked patch digests, build environment and verification report. Restore uses an explicit release tag, source commit and manifest digest; old releases are not overwritten. Draft candidates are not production-approved, and GitHub draft assets are not inherently immutable. See [RELEASES.md](RELEASES.md).

## Phase 7: Apple-focused code generation

`baseline` explicitly preserves Swift 6.4's original ten LLVM backends. `apple-arm64` is an experimental AArch64-only profile for modern Apple silicon; it excludes x86, 32-bit ARM, WebAssembly and other backends. It does not remove SDKs or change the Swift version, deployment floor, compiler language features or runtime profile. Checkpoints, effective presets, and release manifests identify the backend profile. See [APPLE-OPTIMIZATION.md](APPLE-OPTIMIZATION.md).

## Phase 8: coordinated compiler upgrades

Local make defaults to Swift 6.4.0. GitHub Actions defaults to Swift 6.4.2. The optional `swift_release=swift-6.4.3-RELEASE` selects the reviewed Swift and matching Swift LLVM fork revisions (both report LLVM 21.1.6). The workflow pins and verifies both source commits and rejects incompatible checkpoint versions. Other sibling revisions are recorded in the final release manifest. See [COMPILER-UPGRADES.md](COMPILER-UPGRADES.md).

## Phase 9: experimental language service builds

The default remains `language_services=off`. Select `sourcekit`, `clangd`, or `both` only in a fresh workspace. The generated preset enables the upstream SourceKit in-process build and/or Clangd without XPC/remote indexing. Completed experimental builds must pass iPhoneOS binary and SourceKit public symbol checks. This is build infrastructure, not a certified editor integration or runnable service package. See [LANGUAGE-SERVICES.md](LANGUAGE-SERVICES.md).

## Phase 10: toolchain completeness

The completion branch stages and checks Swift drivers, Clang/Clang++, Mach-O LLD, archive and object utilities, profiling utilities and Clang resource headers. Missing tools are recovered only from native iPhoneOS build outputs or supported driver aliases; incompatible or missing executables block packaging. When requested, Clangd and the SourceKit library/framework are staged in the toolchain; the completed-build verification compares selected packaged bytes against installed files. SDKs, runtime dependency closure, signing, SourceKit/Clangd device transport, actual on-device execution and the Nyxian ABI remain separate validation requirements. See [toolchain completeness](TOOLCHAIN-COMPLETENESS.md).

## Phase 11: runtime compatibility

Completed compiler candidates now undergo a recursive native Mach-O dependency audit, minimum-iOS checks, package path and ZIP integrity checks, and a separate audit of embedded compiler support libraries and SourceKit. Unresolved required standalone dependencies and build-host paths block new candidates; iOS system libraries and app-specific embedding remain explicitly unverified. See [runtime compatibility](RUNTIME-COMPATIBILITY.md).

## Phase 12: external SDK and platform validation

The candidate workflow validates SDK metadata, architecture, deployment limits and resource inventory, and runs Xcode-host C, C++, Objective-C, Objective-C++ and Swift compile/link probes for available Apple SDKs. iOS at the updated 17.0 floor is the required gate; other targets are reported independently. No SDK is bundled, and host probes do not certify the embedded iOS compiler. See [SDK and platform validation](SDK-PLATFORMS.md).

## Phase 13: SwiftPM compatibility groundwork

An offline graph planner inventories trusted, evaluated package manifests, local source dependencies, products, target ordering, resource paths and local XCFramework metadata. Unsupported remote dependencies, plugins, macros, settings and binary integration needs are reported rather than silently treated as buildable. A separate host SwiftPM fixture builds and runs a local mixed C/Swift dependency with a resource bundle. This does not install or certify native SwiftPM. See [SwiftPM compatibility](SWIFTPM-COMPATIBILITY.md).

## Phase 13 completion revision

The producer host deployment floor is now iOS 17.0, consistently across the Makefile, Swift preset, linker probe, runtime audit, SDK host probes and release metadata. Existing checkpoints cannot be reused across this change. A separately selectable native SwiftPM library experiment uses the reviewed Swift release siblings and matching Xcode host Swift compiler to cross-build PackageDescription, SwiftPMDataModel and SwiftPM, recording native Mach-O and source provenance. It does not claim successful device execution or integrate these libraries into Nyxian automatically. See [phase completion audit](PHASE-13-COMPLETION.md).

## Modular Toolchain V2 — assembly separation

The legacy compiler build order remains unchanged. The final header preparation, static framework assembly and toolchain ZIP packaging now have separate Makefile targets. A component snapshot can preserve exact assembly inputs from one verified build in five groups, with a pinned manifest, file hashes, modes and relative symlinks. Restore into a fresh directory and assemble without running the Swift build driver or Ninja. This is the first step toward component-level reuse, not independent component compilation. See [Modular V2](MODULAR-V2.md).

## Modular V3 — compiler performance candidates

V3 preserves the Modular V2 assembly and checkpoint machinery. The Swift 6.4.2 option pins the same Swift/LLVM source pair as the existing Nyxian Extended device baseline (LLVM 21.1.6); this producer's iOS 17 compiler floor and different build configuration still require consumer ABI validation. The original 6.4.0 default remains available.

- The `release` optimization profile preserves the existing optimized release build. The opt-in `thinlto` profile uses Swift's upstream `--lto=thin` option for compiler tools and limits parallel LTO link jobs to one per product. Effective presets, LLVM/Swift CMake cache settings, release metadata and checkpoints are checked. No performance improvement is certified by those checks.
- Host validation captures Xcode version output before matching it, avoiding a broken pipe with `grep -q`.
- Checkpoints use fast gzip-compatible compression (two pigz workers when already available, otherwise gzip level 1), progress heartbeats, and the existing checksum/restore gates. Faster compression can increase storage and transfer size. No prior checkpoint may be resumed across producer commits or profiles.

First build a fresh `swift-6.4.2-RELEASE`, `apple-arm64`, `release` candidate with optional services and native SwiftPM disabled, using the standard ARM64 Xcode runner. Verify actual C-family/Swift builds and CoreCompiler/MobileDevelopmentKit integration, then record repeated cold, edited and unchanged builds, wall time, peak memory, IPA size, thermals and job counts against the current device baseline. Preserve complete candidate and component stores. Compare ThinLTO in a separate fresh workspace only after this candidate passes. ThinLTO bitcode may require compatible consumer link tools; a static host probe is not a full framework ABI check. Do not activate PGO without matched representative training profiles and validation. Swift batch scheduling, incremental dependency handling, and isolated compiler workers remain consumer work; independent cross-cohort component compilation/reuse remains unimplemented.

## Modular V3 — packaging recovery

The Swift 6.4.2 native frontend supports the upstream legacy `swift` / `swiftc` aliases. The completeness gate prefers valid iPhoneOS executables and falls back to native `swift-frontend` for those two names, inventories every required tool before staging, and still rejects missing or nonnative tools. No compiler flags, compiler source pins, driver actions or Makefile changes are made.

The reviewed recovery branch can migrate **only** checkpoint `checkpoint-47579588389-1` from producer commit `87b0a26b469d0811aa02ed73fc17bbfda8188036`, draft release ID 470840732, pinned SHA256SUMS digest `b881377206cdbff432219634faad729bc2a85a1295c7802ce2168a94033f0a0e`. Restore checks every asset, exact environment, ancestor identity, old orchestration files and a two-file diff allowlist; only the restore and staging scripts are replaced. No other cross-revision checkpoint is accepted. New checkpoints use the new producer commit.

With blank `stop_after_action`, the workflow protects the next newly completed native Swift build at the observed `impl:iphoneos-arm64-swift-build` boundary. Resume the resulting checkpoint on the same recovery commit with blank `stop_after_action` again: replay skips the already-completed action, then performs remaining install/package actions. This extra checkpoint protects compiler objects even if a later verification or packaging stage fails. A checkpoint tag accidentally entered in `stop_after_action` is rejected before source fetching. Compiler and device verification still required.

## Next milestones

Validate real checkpoint and release restore, benchmark both backend profiles, integrate only a validated candidate into Nyxian Extended, and complete ABI/device and licensing review before production publication.

For individual LLVM, Clang, LLD and Swift build goals see [Building selected components](MODULAR-BUILD.md#building-selected-components).

[Performance comparison and on-device timing](Docs/Performance.md)
