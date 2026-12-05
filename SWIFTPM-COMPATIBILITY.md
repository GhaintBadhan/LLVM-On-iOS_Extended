# Phase 13 — SwiftPM compatibility

The Swift 6.4.0 upstream SwiftPM [manifest](https://github.com/swiftlang/swift-package-manager/blob/swift-6.4.0-RELEASE/Package.swift) declares iOS 17 for its libraries, including SwiftPMDataModel and SwiftPM, and uses SQLite, Swift System, Swift Collections and additional dependencies. The [Swift build driver product](https://github.com/swiftlang/swift/blob/swift-6.4.0-RELEASE/utils/swift_build_support/swift_build_support/products/swiftpm.py) lists LLVM, Swift, libc++, CMark, Foundation, libdispatch, XCTest, SwiftTesting and llbuild dependencies. Its cross-build support is not proof of a runnable iPhoneOS package manager.

The [manifest loader](https://github.com/swiftlang/swift-package-manager/blob/swift-6.4.0-RELEASE/Sources/PackageLoading/ManifestLoader.swift) launches the compiler and then the generated manifest executable. [GitRepository](https://github.com/swiftlang/swift-package-manager/blob/swift-6.4.0-RELEASE/Sources/SourceControl/GitRepository.swift) invokes Git through subprocesses. The [build operation](https://github.com/swiftlang/swift-package-manager/blob/swift-6.4.0-RELEASE/Sources/Build/BuildOperation.swift) uses llbuild. Do not assume ordinary desktop subprocess execution, Git CLI or manifest execution is available in a native iOS app. The user approved raising the compiler host floor to iOS 17.0; this is now implemented in the completion revision.

## Implemented

- Export trusted manifest data using host SwiftPM. Explicit trust is required because Package.swift is executable Swift code.
- Plan local filesystem dependency graphs from evaluated manifests without executing code or contacting a network. Validate path containment, product references, target ordering, cycles, resource paths and local XCFramework slice metadata.
- Flag remote/registry dependencies, macros, plugins, system libraries, target settings, conditional dependencies and binary integration needs. The graph is an inventory, not an executable build plan, full resolver or complete source lock.
- Host fixture builds and runs a local Swift executable using a C target through a Swift library and a copied resource. The fixture has no remote dependencies; network isolation is not enforced.
- Candidate release checks require the host fixture and inventory any SwiftPM executables or PackageDescription/PackagePlugin libraries in the installed toolchain. Presence is not native verification.

## Commands

```sh
make preflight
python3 Scripts/swiftpm-compatibility.py host-probe --report host-swiftpm.json
python3 Scripts/swiftpm-compatibility.py export --workspace /trusted/workspace --package App --trusted-manifests --report manifests.json
python3 Scripts/swiftpm-compatibility.py plan --workspace /trusted/workspace --package App --manifests manifests.json --report plan.json
```

The export uses absolute paths returned by host SwiftPM; plan on the same workspace location, or explicitly re-export after moving it. The manifest hashes cover Package.swift only and do not authenticate the evaluated JSON or all source inputs. Version-specific manifests and advanced build semantics require additional provenance.

## Native integration remaining

1. Audit exact SwiftPM sibling revisions and decide whether to embed its data model at an optional iOS 17+ feature floor or adapt a smaller package subsystem.
2. Implement a manifest evaluation mechanism compatible with Nyxian's actual execution/runtime model; do not execute untrusted manifests by default. Preserve explicit source provenance.
3. Implement pinned remote dependency acquisition and an offline vendor store, verifying Git revisions and binary target checksums before importing.
4. Map the graph and compiler settings onto Nyxian's native compiler/linker APIs; generate module maps and resource accessors, choose verified XCFramework slices and test signing.
5. Investigate native llbuild integration, cache invalidation and cancellation. Add plugins/macros only after separate execution and safety audits.
6. On device, build representative source and binary dependencies, resources, multi-package projects and Nyxian itself with the exact candidate. Verify offline rebuild and existing Velora behavior.

The completion revision adds a separate native-library cross-build experiment; actual native outputs and runtime execution remain unverified. Compiler versions and backend settings remain unchanged.
