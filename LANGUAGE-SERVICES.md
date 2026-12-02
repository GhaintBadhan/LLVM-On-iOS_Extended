# Phase 9 — SourceKit and Clangd (experimental)

The pinned Swift release contains SourceKit's in-process sourcekitdInProc library and an independent SourceKit-LSP product. SourceKit requires libdispatch. Clangd is part of clang-tools-extra and requires LLVM threads. The optional profiles enable SourceKit and/or Clangd, disable Clangd XPC and remote indexing, keep all original install components and add clangd when requested. SourceKit-LSP is not enabled; it needs a separate SwiftPM/dependency and iOS execution audit.

## Verification

The effective preset changes with the selected profile, so changing profiles rejects an existing generated preset and checkpoint fingerprint. After a real build, the iPhoneOS Swift and LLVM build trees are checked for the native SourceKit shared library/framework or clangd executable. SourceKit must export sourcekitd_initialize and sourcekitd_send_request_sync. Architecture/platform and hashes are checked; load commands are inventoried. Absent or ambiguous outputs fail the build.

## Device integration remains pending

A language-service build is not a working IDE feature. The build inventory does not certify that binaries are installed in the compiler ZIP or that dependencies/rpaths resolve on device. SourceKit may need cross-compilation and framework packaging repairs. Clangd requires a supported on-device process or embedded transport; arbitrary iOS child processes must not be assumed. Verify a small in-process SourceKit request and a local Clangd LSP initialize/diagnostics exchange on device before connecting editor completion, symbols, references and rename.

Test baseline first, then SourceKit only and Clangd only separately on the same pinned compiler and SDK. Do not combine compiler-version or backend experiments until verified. Preserve baseline and keep experimental releases as drafts. No Nyxian editor changes or real compiler build are included.
