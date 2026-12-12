# Cumulative Phases 1–13 completion audit

The approved compiler host deployment target is now iOS 17.0. The minimum OS for applications built by the compiler is a separate matter. This historical audit records the original phase tests. For new builds see the [current settings](README.md#start-a-build). Use a fresh source/build workspace and checkpoint chain.

| Phase | Implemented | Remaining acceptance |
|---|---|---|
| 1 | Baseline source/build stabilization | Complete real compiler construction |
| 2 | Compiler fixes and runtime patches | Compile patched source on selected runner |
| 3 | Bounded checkpoint workflow | Real interrupted build, save, restore, resume |
| 4 | Archive, Mach-O and host link verification | Full compiler archive/ABI and device tests |
| 5 | Candidate releases and integrity manifests | Real candidate publication and restore |
| 6 | Integration design and candidate contract | Rebuild Nyxian with exact candidate |
| 7 | Explicit baseline and experimental ARM64 backend profiles | Actual build and measured size/performance/target tests |
| 8 | Reviewed Swift/LLVM version pairs | Build and device ABI verification of each version |
| 9 | Optional SourceKit/Clangd build profiles | Native service builds and execution |
| 10 | Native package completeness checks | Check real installed outputs |
| 11 | Static runtime dependency checks | Actual dependency closure, signing and runtime execution |
| 12 | External SDK validation and host target probes | Real Xcode SDK matrix and embedded compiler target tests |
| 13 | Local SwiftPM graph, host build fixture, native-library cross-build experiment | Build libraries, integrate manifest execution and native build graph, test offline and remote dependency acquisition |

Previous Phase 13 CI passed preflight and host SwiftPM mixed Swift/C/resource build. This is real host execution, not on-device execution.

## Native SwiftPM experiment

Upstream Swift 6.4.0 `DarwinPlatform` inherits the base `swiftpm_config` implementation which raises NotImplementedError; enabling the build-script SwiftPM option for an iPhoneOS cross host alone is not sufficient. The upstream SwiftPM manifest declares iOS 17, and uses local dependencies when SWIFTCI_USE_LOCAL_DEPS is set.

To reproduce this historical test, use the compiler workflow with `native_swiftpm=true`, `full_build=false`, a compatible Apple Silicon Xcode runner and Swift release 6.4.0. The job fetches reviewed compiler siblings, requires a matching host Swift version, resolves and checks the local sibling graph, then independently attempts PackageDescription, SwiftPMDataModel and SwiftPM library builds for arm64-apple-ios17.0. Native library outputs, modules, bundles and a report are uploaded separately. The host may contact the network during dependency resolution; this is not a network-isolated build.

Native SwiftPM libraries are candidates only; their load commands, source provenance and architecture are checked, not the entire runtime dependency closure, module ABI or device loading. The selected host compiler version alone does not prove ABI equivalence to the newly built embedded Swift. Missing host version, source siblings or unsupported upstream APIs are explicit failures rather than reasons to silently downgrade the compiler.

## Required next actions before phase 14

1. Run the native SwiftPM experiment and investigate each failing product. Inspect native library dependencies, module metadata and resource layout.
2. Run a fresh real compiler build with Swift 6.4.0 and baseline backend; complete checkpoint/restore, verify SDK probes and produce a candidate.
3. Integrate exact compatible libraries with Nyxian, using its native compiler infrastructure. Implement trusted manifest evaluation, remote resolution with pinned local vendor storage, compiler invocation adapters, resource generation and actual build execution. Do not silently assume that desktop subprocess execution works.
4. Test on device: local mixed Swift/C package, library and resource bundle, pinned offline dependency rebuild, remote source and binary dependency validation, malformed manifests, cancellation, original Velora and Nyxian self-hosting.
5. Run language service and optimized backend experiments separately; keep working compiler and IDE releases for rollback.

Phase 14 is not authorized merely by a successful static preflight. All acceptance results must be reported separately from implementation status.
