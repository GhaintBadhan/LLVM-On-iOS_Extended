# Phase 10 — functional toolchain acceptance

This branch makes the inherited toolchain package more complete; it does not change the default compiler versions, runtime floors, backend selection or language-service profile.

## Delivered native tools

The packaging step requires Swift, swiftc, swift-frontend, clang, clang++, ld64.lld, llvm-ar, llvm-ranlib, llvm-nm, llvm-objdump, llvm-objcopy, llvm-profdata, llvm-cov and llvm-symbolizer. It checks iPhoneOS ARM64 Mach-O format, executable permissions and selected packaged hashes. Missing or wrong-platform tools can be recovered from the device compiler build trees; supported multicall aliases are materialized. Clang resource headers and a nonempty Swift resource directory are required. It checks representative Clang headers, not every standard library or resource file.

The opt-in clangd profile stages the native executable. SourceKit is staged in lib/nyxian-language-services as an in-process dylib or framework, retaining internal framework symlinks. Existing source-tree symbol checks remain required. Packaging these files is not proof of dependency closure, code signing, API compatibility, or device execution. SourceKit-LSP, SwiftPM, LLDB, and libffi are not enabled by this phase. In particular, do not assume subprocess execution on iOS.

## Acceptance order

1. Run make preflight. Fixtures cover native tool recovery, driver aliases, rejecting missing or altered package entries, and optional service staging. They do not execute a compiler.
2. Build the Actions profile (Swift 6.4.2, `apple-arm64`, upstream runtime floors and language services off) on Apple Silicon macOS. Validate checkpoints and release restoration. Keep existing Nyxian toolchain untouched.
3. Verify the candidate archive and CoreCompilerSupportLibs; inspect dylib install names, rpaths, minimum OS versions and signed embedding. Import the user-supplied, version-compatible platform SDK separately; do not bundle or redistribute Xcode SDKs by default.
4. Rebuild Nyxian against the exact candidate headers/libraries. On device, test C, C++, Objective-C, Objective-C++, Swift, bridging headers/module maps, incremental multi-file compilation, static/dynamic libraries and extensions. Verify archive tooling, Mach-O linking, SDK imports, invalid syntax diagnostics, IPA signing/export, launch and repeated compilation.
5. Recompile Nyxian and existing Velora, launch both and verify existing behavior. Preserve the known-good toolchain for rollback.
6. Test SourceKit only and clangd only separately, including a real device request/response and dependency resolution. Only then connect editor features. Test the combined profile after both individual profiles work.
7. Test ARM64-only backends and Swift 6.4.3 independently. Check platform SDKs/triples separately for iOS/iPadOS, watchOS, tvOS and other Apple targets.

## Further functional gaps to audit

SDK discovery and version matching; build graph and dependency resolution; SwiftPM host compatibility; resource and compiler runtime completeness; dynamic-library closure; signing/entitlements; language service transport; debugging support compatible with iOS restrictions. No claims of complete self-hosting or production readiness until the device acceptance sequence passes.
