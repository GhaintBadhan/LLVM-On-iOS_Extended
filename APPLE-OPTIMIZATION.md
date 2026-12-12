# Phase 7 — Apple-focused optimization (experimental)

The pinned Swift 6.4 build driver declares `--llvm-targets-to-build` with default `X86;ARM;AArch64;PowerPC;SystemZ;Mips;RISCV;WebAssembly;AVR;BPF`. Its LLVM product forwards that option to `LLVM_TARGETS_TO_BUILD`. References: [driver arguments](https://github.com/swiftlang/swift/blob/swift-6.4.0-RELEASE/utils/build_swift/build_swift/driver_arguments.py) and [LLVM product](https://github.com/swiftlang/swift/blob/swift-6.4.0-RELEASE/utils/swift_build_support/swift_build_support/products/llvm.py).

## Profiles

- `baseline` (local Make default) — original ten backends, no intentional codegen capability removal.
- `apple-arm64` (Actions default, experimental) — AArch64 only. Excludes Intel macOS/simulator codegen, legacy ARM32/watch targets, WebAssembly and all other non-AArch64 backends. Intended for modern Apple silicon devices and ARM64 simulators, not a guarantee of cross-platform SDK support. AArch64 also handles ARM64_32; actual watchOS ABI and target compilation must be tested.

Compiler executable host remains iPhoneOS ARM64. SDKs, Swift/Clang languages, linker, optimization level, runtime floors, threading, RTTI, assertions, SourceKit, Clangd and all original install components are unchanged. No unsupported CPU tuning or library stripping is applied. The independent modern runtime profile stays experimental.

## Verification and comparison

1. Build baseline first and validate checkpoint restore, final verification and Nyxian device integration.
2. Use a separate fresh build with `backend_profile=apple-arm64` on the same producer revision and runner/SDK. Never resume a baseline checkpoint under the experimental profile.
3. Enable `measure_slices` for both profiles. Compare total driver time across slices (excluding transfer), peak host/device memory, archive/ZIP size and final IPA size. The workflow records output sizes and the configured targets. No speed or memory improvement is claimed before measurement.
4. Verify actual Swift and C-family compile/link on iOS; test existing Velora compilation and playback. Probe ARM64 iOS, iPadOS, macOS, tvOS, watchOS ARM64/ARM64_32 and visionOS triples with appropriate SDKs and deployment targets. An enabled LLVM backend does not itself provide SDKs, app signing, platform packaging or device execution.
5. Keep baseline available for rollback; explicitly pin candidates. Do not promote optimized toolchains before ABI/device regression tests pass.

The verification checks the actual host and iPhoneOS LLVM CMake cache target lists; this proves the selected configuration, not that every listed platform runs on device. Fresh workspaces are mandatory when switching profiles. Source-level tests do not build compilers.

## Optimization experiments

The default `release` profile keeps the standard release settings. Compare `thinlto` in a separate fresh workspace while keeping the same backend and source pins. Check that the consumer can link the resulting bitcode. For device comparisons record cold, edited and unchanged builds, IPA size, thermal state and compiler job count. See the [measurement guide](Docs/Performance.md).
