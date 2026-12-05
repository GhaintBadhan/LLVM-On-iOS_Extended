# Modular Toolchain V2 — step 1

## Rechecked upstream

The original [LLVM-On-iOS Makefile](https://github.com/emexlab/LLVM-On-iOS/blob/master/Makefile) assembles static Swift/LLVM/Clang/LLD/CMark libraries, copies source and generated headers, creates LLVM.xcframework, and packages SwiftToolchain.zip separately. Preserve that structure.

The pinned Swift 6.4.0 driver declares [CMark as an LLVM dependency](https://github.com/swiftlang/swift/blob/swift-6.4.0-RELEASE/utils/swift_build_support/swift_build_support/products/llvm.py) and [CMark, LLVM, early Swift driver, libc++ and static Linux configuration as Swift product dependencies](https://github.com/swiftlang/swift/blob/swift-6.4.0-RELEASE/utils/swift_build_support/swift_build_support/products/swift.py). Actual host/target action boundaries depend on the configured driver. Do not treat all these products as independent parallel jobs. Clang/LLD share the LLVM configuration and generated headers. Preserve the driver order and existing Ninja checkpoints.

## First step: assembly without recompilation

The normal `make all` still runs the original source and compiler stages. Its final assembly delegates to:

- `make prepare-assembly-headers`: reproduce the inherited header collection order from the same source/build trees.
- `make assemble-existing`: consume prepared headers, staged compiler archives, CMark archives and support dylibs; run libtool, CMark symbol checks and xcodebuild. No compiler build prerequisite.
- `make package-existing`: verify and ZIP the existing staged toolchain without fetching or rebuilding source.

CoreCompiler.framework is the consumer wrapper, not the producer's LLVM.xcframework. Its current Nyxian sources were not available for verification in this audit. Do not change the consumer or assume extra services should be included in the static archive.

## Single-cohort component snapshot

After a real full candidate succeeds, retain the verified build workspace, its release manifest, and its verification report. Capture the exact staged assembly inputs in a new directory outside that workspace:

```sh
python3 Scripts/component-snapshot.py capture \
  --root .compiler-workspace --store component-store \
  --release release-manifest.json --report verification-report.json \
  --pin <release-manifest-sha256>
```

Five groups: llvm-clang-lld, swift-compiler, cmark, headers, toolchain-resources. The latter contains remaining files, including compiler executables and support dylibs. File hashes, permissions and relative symlinks are recorded; external or missing symlink targets are rejected. Pin the new snapshot manifest digest separately and store the component directories and manifest intact. The snapshot uses a trusted completed workspace: the release report authenticates the assembled archive/ZIP and report, not each unmerged archive individually. The new snapshot pin protects the captured inputs thereafter. Empty directories and timestamps are not preserved; this is not a CMake/Ninja build cache.

```sh
python3 Scripts/component-snapshot.py verify --store component-store --pin <snapshot-sha256>
python3 Scripts/component-snapshot.py restore --store component-store \
  --output restored-assembly --pin <snapshot-sha256>
# Copy matching producer Makefile and Scripts from the same source revision.
cp Makefile restored-assembly/
cp -R Scripts restored-assembly/
make -C restored-assembly package-existing assemble-existing
python3 Scripts/verify-toolchain.py --root restored-assembly --report restored-report.json
bash Scripts/host-link-probe.sh restored-assembly restored-report.json
```

Run all applicable verification gates again; some original workflow checks (source revisions, configured backend, language-service build-tree inventory) require the original source/build workspace or original pinned provenance. Do not publish this as a newly certified release solely from the reassembly commands. Test archive members, expected symbols, headers, support dylibs, ZIP identity and eventual consumer ABI; do not assume byte-identical libtool output.

## Next steps, gated on real artifacts

1. Confirm real compiler build, snapshot and source-free assembly on macOS. Capture logs and measure storage. No binary has been built by the fixture tests.
2. Add durable split component uploads and verified downloads; no automatic storage/upload has been enabled here. Never discard working checkpoints before validating the replacement.
3. Audit actual checkpoint ledger/action logs and Ninja dependency trees. Build an explicit dependency graph and preserve completed host tools/generated metadata at verified boundaries.
4. Implement safe dependency-aware component cache keys and restore of actual build inputs (not merely final archives), then test reuse by skipping compilation of already completed stages.
5. Keep optional SwiftPM, SourceKit/Clangd and debugger outputs isolated until their native builds and integrations pass. Only combine compatible components; arbitrary cross-cohort mixing is not supported in step 1.
6. Rebuild Nyxian with the validated toolchain and test self-hosting and Velora regression.

This step adds real assembly separation and snapshot integrity, not independent native component builds or device certification. Existing master, earlier phases and installed Nyxian are unchanged.
