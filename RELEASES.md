# Phase 5 — durable toolchain releases

A completed compiler candidate is distinct from a checkpoint. The completed-build workflow runs the Phase 4 checks before creating a draft release. Draft releases persist independently of Actions artifact retention but remain mutable/deletable by maintainers. No automatic publication, overwrite or cleanup is performed.

## Version and integrity

The release tag is `toolchain-<compiler commit prefix>-<run id>-<attempt>`. Each contains `manifest.json`, `verification-report.json` and contiguous 1,000 MiB archive parts. The manifest records source revisions, tracked source diff hashes, selected configuration hashes, Xcode/SDK and runner information, runtime profile, and exact per-asset size and SHA-256. Source hashes are provenance, not proof of a bit-for-bit reproducible build or a signed attestation.

## Restore and rollback

Record the release tag, full compiler source commit and manifest SHA-256 from the trusted workflow summary outside the release itself. Use an authenticated GitHub CLI with access to the draft:

```bash
bash Scripts/restore-toolchain.sh GhaintBadhan/LLVM-On-iOS_Extended \
  <release-tag> <full-commit> <manifest-sha256> ./LLVM-toolchain.tar.gz
```

The restore downloads the manifest first, checks its independently pinned hash and expected identity, verifies all assets, reassembles the gzip archive and refuses to overwrite an existing output. It does not extract or execute binaries. Use a different previously verified tag/commit/pin to roll back. Phase 6 will handle safe installation and Nyxian-specific compatibility gates; do not install a candidate merely because restore succeeds.

## Remaining validation

- Real compiler completion, release upload and authenticated restore on macOS.
- Full Nyxian CoreCompiler ABI, embedded compiler/linker and device tests.
- License and redistribution review (including bundled upstream dependencies and any SDK material). Keep releases draft until cleared.

Storage quota, disk capacity, upload time and GitHub availability may still limit release creation. Failed upload or restore does not approve a candidate; retain prior known-good releases. A successful checkpoint or preflight is not a successful compiler release.

## Nyxian integration candidate

For Phase 6 use the same Xcode 27 image and SDK build as Nyxian Extended. The macos-26 compiler-only profile cannot be used for an Xcode 27 integration test. The receiving workflow must validate the exact environment and release pin; no automatic adoption.
