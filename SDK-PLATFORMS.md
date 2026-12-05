# Phase 12 — Apple SDK and target compatibility

This producer still builds an ARM64 iPhoneOS-hosted compiler. Cross-compilation targets do not change the compiler host platform. SDKs are external user-supplied or Xcode-installed resources; this phase does not download, bundle, or redistribute them.

## Target matrix

| Target | SDK | Architecture | Requested deployment | Mach-O platform |
|---|---|---|---|---|
| iPhone/iPad | iphoneos | arm64 | iOS 17.0 | 2 |
| iPhone/iPad simulator | iphonesimulator | arm64 | iOS 17.0 | 7 |
| Apple Silicon Mac | macosx | arm64 | macOS 13.0 | 1 |
| Apple TV | appletvos | arm64 | tvOS 16.0 | 3 |
| Apple TV simulator | appletvsimulator | arm64 | tvOS 16.0 | 8 |
| Apple Watch | watchos | arm64_32 | watchOS 9.0 | 4 |
| Watch simulator | watchsimulator | arm64 | watchOS 9.0 | 9 |
| Vision Pro | xros | arm64 | visionOS 1.0 | 11 |
| Vision simulator | xrsimulator | arm64 | visionOS 1.0 | 12 |

These are probe targets, not certified support. The iOS 17 compiler-host floor is distinct from the deployment target of applications compiled with it; earlier app targets require their own validation. New SDK minimums may force higher deployment versions; the report records any increase. iOS at the declared compiler floor is the required candidate gate. Optional platforms are reported independently even when their SDKs are absent or probes fail. Other watch architectures and legacy Intel targets are not certified by this matrix.

## Commands

- `make preflight`: metadata, target-triple, Mach-O and resource inventory fixtures; no SDK needed.
- `python3 Scripts/sdk-platforms.py inspect --target ios --sdk /path/to/iPhoneOS.sdk`: inspect an external SDK locally, without Xcode.
- `python3 Scripts/sdk-platforms.py probe --report host-sdk-report.json`: discover Xcode SDKs and run host-only probes independently of the expensive LLVM build.
- `python3 Scripts/sdk-platforms.py verify --root . --report verification-report.json`: inventory candidate resources and run the host SDK matrix. Called by the completed-build workflow.

The inspector uses SDKSettings.json/plist, canonical SDK identity, supported architectures, SDK version and deployment metadata, Foundation directory and libSystem presence. Host probes compile and link C, C++, Objective-C, Objective-C++ and Swift, then inspect executable architecture, platform and deployment load commands. Compiler resource inventory counts Swift interfaces by immediate resource subdirectory and lists compiler-rt archives, without certifying their target ABI.

## Remaining acceptance work

1. Run the host probe on the exact Xcode runner selected for a fresh cumulative compiler build.
2. Verify target standard library modules, runtime archives, SDK stubs, module maps and framework availability against the actual embedded Swift/Clang version. Host Xcode tools are not equivalent to the newly built compiler.
3. Implement SDK selection and version checks in the Nyxian consumer, including device SDK imports and platform-specific project settings. Do not silently substitute a simulator SDK for a device SDK.
4. Run actual embedded C-family and Swift compiler/linker tests on an iPhone using each supplied SDK, including mixed language and watch ABI checks.
5. Verify signing, packaging and execution on each supported destination. A successful host probe does not demonstrate app execution or device-side compiler functionality.
