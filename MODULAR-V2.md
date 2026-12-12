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


## Steps 4–9 cumulative implementation

The completion branch adds opt-in durable component releases, exact driver action boundaries, checkpoint digest pins, source-free reassembly and a candidate-bound device acceptance record. The original build and existing installed toolchain remain the rollback path. No arbitrary independent CMake product configuration or cross-cohort build-cache import is enabled.

| Step | Implemented | Real validation required |
|---|---|---|
| 4 | Split component transport; draft release save and exact pinned restore | Real remote save/restore and disk budget |
| 5 | Ordered Swift driver action boundaries; replay existing prerequisite ledger | Verify actual action sequence and checkpoints |
| 6 | Component-sized build invocations within the same compatible checkpoint chain | Independent product build/cache extraction still requires real action and Ninja dependency audit |
| 7 | Reuse completed actions and Ninja state under exact workspace/environment/commit identity; assembly-only restore | Cross-revision cache invalidation and independent component reuse not enabled |
| 8 | Dedicated assembly-only workflow, applicable host checks, candidate archive hash | Real native artifact reassembly and CoreCompiler consumer ABI |
| 9 | Candidate-bound core/full device test checklist, including Nyxian self-build and Velora | Human device execution and acceptance |

### Workflow usage

- Build with `full_build=true`, fresh checkpoint chain, matching Xcode runner and baseline configuration. Use `max_actions=1` for one new driver action per slice, or set `stop_after_action` to an exact action key observed in the driver log (for example `product:iphoneos-arm64:llvm` if that key is actually emitted). All preceding actions still execute or replay in order. If the key is absent, the normal action/time limit applies; no dependency is bypassed.
- Continue with the identical commit, runner and configuration, the previous `checkpoint_tag` and optionally the externally recorded `checkpoint_pin`. See [restore rules](MODULAR-BUILD.md#storage-and-limitations).
- Set `save_components=true` on the final build slice to additionally create a draft component release after the verified full candidate release. This can consume substantial extra disk space and upload time. It is on by default and never replaces a prior candidate. Component stores currently require a complete verified build; partially completed work is protected by the existing checkpoint chain, not by component releases.
- To restore and assemble without compiler recompilation, dispatch the exact same producer commit with `full_build=false`, `native_swiftpm=false`, the component draft tag and its transport SHA-256 pin. The assembly job requires matching Xcode and iPhoneOS SDK version/build. It checks every downloaded asset, reconstructs regular bytes and relative symlinks from the pinned manifest, restores to a fresh tree, and reruns the applicable verification gates. Source/CMake provenance is inherited, not independently rechecked. The result is an Actions artifact, not a production release.
- Create a device acceptance record with `python3 Scripts/device-acceptance.py template --pin CANDIDATE_SHA256 --profile core --file device-results.json`. Record actual device model, iOS version, Nyxian revision and results with notes; use `verify` with the same pin to check completeness. The full profile additionally includes SwiftPM, language services and debugger tests. These are human-reported observations, not independent verification or automatic production approval.

Use fresh builds and keep all known-good artifacts. No Phase 14 or production installation is authorized merely by these fixture tests.
