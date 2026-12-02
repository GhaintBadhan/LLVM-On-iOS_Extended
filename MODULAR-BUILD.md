# Phase 3 — modular compiler build (experimental)

The Swift build driver hook preserves the existing action order and compiler flags. It records completed host/product actions and replays the exact sequence. It does not independently build arbitrary components or promise that a single action fits a hosted runner. A soft interruption retries the interrupted action using retained Ninja state. Ordinary build failures are not successful checkpoints.

## Validation sequence

1. Run push preflight on the Phase 3 branch; it executes the migrated hook fixture tests.
2. For manual dispatch, GitHub requires the workflow to exist on the default branch. After reviewing and merging the cumulative changes, select the branch/commit to build; do not switch revisions between slices.
3. Enable full_build, leave checkpoint_tag blank, keep modern_runtime_targets false, set max_actions=1 and slice_minutes=180. Inspect the named completed action and draft release tag in the job summary.
4. Dispatch the identical commit and runtime profile with the checkpoint_tag from step 3. Confirm NYXIAN REUSE logs and new action progress. If compatibility checks fail, do not force a restore.
5. Only after successful real replay increase max_actions. A successful checkpoint job does not mean a complete compiler. A completed output still requires ABI, link and iOS tests.

## Storage and limitations

The isolated .compiler-workspace is archived with sources, nested Git metadata, generated outputs, symlinks, timestamps and Ninja databases. The outer checkout and credentials are excluded. Draft release assets are split and checksummed; restore rejects commit, path, runner image, tool version or runtime profile changes. Do not publish checkpoints before reviewing upstream redistribution terms; draft releases are not an installable toolchain. Size, storage, upload time and hosted runner image churn can prevent recovery. Only use checkpoints produced by the trusted workflow. Keep old checkpoints until a new one is validated.

This is adapted from Nyxian Extended's modular toolchain implementation. The actual Swift 6.4 driver and GitHub macOS checkpoint save/restore must still be tested. No changes are made to Nyxian Extended.
