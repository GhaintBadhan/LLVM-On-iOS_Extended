# LLVM-On-iOS Extended

A fork of [emexlab/LLVM-On-iOS](https://github.com/emexlab/LLVM-On-iOS), the build system for native iOS Swift, LLVM, Clang and LLD compiler infrastructure used by Nyxian. The compiler sources are fetched from upstream; this repository is not a complete compiler source tree.

## Baseline

- Swift source tag: `swift-6.4.0-RELEASE` (the LLVM revision is selected by Swift's upstream checkout configuration).
- Host for full builds: Apple Silicon macOS with Xcode and the iPhoneOS SDK, CMake, Ninja, Python 3, Git, zip/unzip and standard build tools.
- Compiler host target: arm64 iPhoneOS; the inherited preset uses an iOS 16.0 deployment floor.
- No compiler feature or version upgrades in Phase 1. SourceKit and Clangd remain disabled.

## Build and check

```sh
git clone https://github.com/GhaintBadhan/LLVM-On-iOS_Extended.git
cd LLVM-On-iOS_Extended
make preflight
make all
make verify-swift-toolchain
```

Preflight runs without downloading the compiler or requiring an SDK. A full build is expensive and may exceed the GitHub-hosted runner limit. The manual workflow defaults to preflight; select full_build only when a complete build is intended. Modular checkpoint recovery and durable releases are separate milestones.

## Generated deliverables

- `LLVM.xcframework` — static compiler archive and headers.
- `CoreCompilerSupportLibs/` — compiler support dynamic libraries.
- `SwiftToolchain.zip` — packaged native Swift/Clang toolchain.

CoreCompiler's integration wrapper lives in Nyxian Extended. The initial checks validate archive shape and primary executable architecture/platform; full ABI, link and device tests remain required. Build artifacts are not production releases. Review upstream component licenses and any redistribution constraints before distributing binaries.

`make clean` removes generated deliverables and keeps fetched sources and compiler intermediates. The iOS deployment floor is controlled by the Swift preset; the script's default mirrors it.

## Next milestones

Port the existing Nyxian compiler-specific build patches, add resumable compilation and immutable provenance, strengthen ABI/link verification, and integrate only a validated release into Nyxian Extended.
