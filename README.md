# LLVM-On-iOS Extended

Build an ARM64 compiler toolchain for iPhone and iPad with Swift, LLVM, Clang and LLD. This fork of [emexlab/LLVM-On-iOS](https://github.com/emexlab/LLVM-On-iOS/tree/swift) adds resumable builds, component exports and verification for use with Nyxian Extended. The build fetches compiler sources separately. The compiler targets iOS 17.0 or later. Apps built with it have their own deployment targets.

## Start a build

Open [Build or restore compiler toolchain](https://github.com/GhaintBadhan/LLVM-On-iOS_Extended/actions/workflows/build-compiler.yml), select the revision and choose **Run workflow**. For a fresh build leave the tags, pins and custom stop action blank. The workflow runs manually. Each macOS job may incur charges.

| Workflow input | Default | Effect |
|---|---|---|
| `runner_image` | `xcode-27` | ARM64 macOS runner with Xcode 27 |
| `full_build` | `true` | Run the compiler pipeline |
| `compiler_goal` | `full` | Continue toward a complete toolchain |
| `swift_release` | `swift-6.4.2-RELEASE` | Use the matching Swift LLVM revision |
| `backend_profile` | `apple-arm64` | Build the AArch64 backend only |
| `optimization_profile` | `release` | Use release optimization |
| `modern_runtime_targets` | `false` | Keep upstream runtime deployment floors |
| `language_services` | `off` | Exclude SourceKit and clangd |
| `native_swiftpm` | `false` | Skip the experimental native libraries job |
| `max_slices` | `5` | Allow up to five sequential compiler jobs |
| `slice_minutes` | `180` | Soft compiler time limit per job |
| `max_actions` | `1000` | Cap newly completed driver actions per job |
| `retry_build` | `true` | Retry a failed compiler invocation once if at least a minute remains |
| `save_components` | `true` | Save assembly inputs after a verified candidate |
| `measure_slices` | `false` | Invoke the compiler driver directly |

### Read the job summary

A green job can mean that the build saved a checkpoint. Look for these outcomes before installing anything.

- **Checkpoint only** — The next eligible job restores the workspace automatically. If the limit is reached, resume with the last successful tag and SHA-256 pin on the same revision and settings. See [runner handoff](MODULAR-BUILD.md#automatic-runner-handoff).
- **Selected component ready** — The selected goal stops the chain. Use its checkpoint to continue toward a later goal. [Component instructions](MODULAR-BUILD.md#building-selected-components) explain which goals also export individual libraries.
- **Completed candidate** — Inspect the verification report and draft release. The outputs are `LLVM.xcframework` with static libraries and headers, `CoreCompilerSupportLibs/` with support dylibs, and `SwiftToolchain.zip` with the packaged compiler. Follow [restore instructions](RELEASES.md) and [device verification](VERIFICATION.md) before replacing a working installation.

## Build locally

Use Apple Silicon macOS with Xcode, the iPhoneOS SDK, CMake, Ninja, Python 3, Git, zip and unzip. Run through `make preflight` to check the repository without downloading compiler sources.

```sh
git clone https://github.com/GhaintBadhan/LLVM-On-iOS_Extended.git
cd LLVM-On-iOS_Extended
make preflight
export SWIFT_BRANCH=swift-6.4.2-RELEASE
export LLVM_BACKEND_PROFILE=apple-arm64
make all
make verify-swift-toolchain
```

Without the two exports, local Make uses Swift 6.4.0 and the ten-backend `baseline` profile. The exports align source and backend selection with Actions. Local Make does not schedule runner handoffs. Use a fresh workspace when changing versions or profiles. `make clean` removes deliverables and keeps compiler intermediates.

## Performance and verification

[Compare clean iOS toolchain builds](https://github.com/GhaintBadhan/LLVM-On-iOS_Extended/actions/workflows/benchmark-toolchains.yml) is a separate manual workflow. It checks the measurement code, then builds upstream and Extended on two macOS jobs. For timing a normal compiler job instead, enable `measure_slices`. Its log artifact includes `slice-metrics.json` when collection succeeds.

[Performance guidance](Docs/Performance.md) covers timing boundaries, memory accounting and the on-device test helper. Host measurements cannot establish iPhone runtime performance. Local fixtures exercise the build scripts. A complete macOS build and real device tests are still needed to verify the current candidate.

## Further reading

- [Workflow map](Docs/Compiler-Workflows.md), [checkpoint recovery](MODULAR-BUILD.md) and [assembly from stored components](MODULAR-V2.md)
- [Compiler version pins](COMPILER-UPGRADES.md), [backend profiles](APPLE-OPTIMIZATION.md) and [language services](LANGUAGE-SERVICES.md)
- [Package contents](TOOLCHAIN-COMPLETENESS.md), [runtime dependencies](RUNTIME-COMPATIBILITY.md) and [SDK validation](SDK-PLATFORMS.md)
- [SwiftPM compatibility](SWIFTPM-COMPATIBILITY.md) and [historical implementation audit](PHASE-13-COMPLETION.md)
