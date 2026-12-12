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

## Automatic runner handoff

In **Build or restore compiler toolchain**, enable full_build, leave component_tag blank and set max_slices to 3 for an initial chained run. Disable native_swiftpm and choose language_services = off for compiler-only work. Keep the same image and build settings throughout. Start fresh on the updated commit. Older checkpoints normally require their original commit.

The default is 5. Choose 1 for manual continuation. Values 2–5 authorize up to that many sequential macOS compiler jobs, each with its own slice_minutes budget, queue time and workspace transfers. Extra jobs can incur charges. They start only after a successful checkpoint upload. The next job restores the previous draft by tag and checks the SHA-256 pin and environment before replay. Failures and completed builds stop the chain.

The driver retains its dependency order. In chained mode the hook pauses before the next action after product:iphoneos-arm64:llvm (Swift 6.4.2) or impl:iphoneos-arm64-llvm-build, in addition to the configured stop_after_action (default impl:iphoneos-arm64-swift-build). These boundaries depend on the selected driver emitting those exact keys and a subsequent action. Time and action limits still apply. A slice can end inside a component. Interrupted compilation resumes from the retained Ninja workspace.

If the last summary shows CHECKPOINT ONLY, use that tag and pin in a new dispatch on the same revision with matching settings. A green checkpoint job alone does not verify a compiler. Check the final verification report and run device tests before deployment.

## Building selected components

Use **Build or restore compiler toolchain** with full_build enabled, native_swiftpm disabled, component_tag empty and the Swift 6.4.2 release. Select compiler_goal. The default full keeps the original compiler path. Each other goal stops with a draft workspace checkpoint. A deadline can end a job earlier. Check the status JSON in the summary for the completed component or last action.

| Goal | Work completed before stopping |
| --- | --- |
| cmark | iOS CMark product and its prerequisites |
| core | LLVMCore and LLVMAArch64CodeGen |
| clang | clangFrontend and required dependencies |
| lld | lldMachO and required dependencies |
| pair | clangFrontend and lldMachO in a single parallel Ninja graph |
| llvm | Complete iOS LLVM product including configured Clang and LLD |
| swift | iOS Swift build action |
| staged | Compiler installation and staging before packaging |
| full | Final packaging, assembly and verification |

For a small first test choose core, then pass its checkpoint_tag and checkpoint_pin to pair. Continue from the pair checkpoint with full. Keep the same commit, source release, profiles and runner environment. Each next goal must still be ahead of the saved driver position. Use an earlier checkpoint for a different branch of work. Never merge independent Ninja directories. For the shortest full build, select full directly and use automatic slices to reduce workspace transfers.

Core, clang, lld and pair also export the named static archives with SHA-256 hashes as workflow artifacts. They are individual link inputs requiring matching headers and transitive libraries. The complete draft checkpoint carries those dependencies for continued compilation. The LLVM product stays pending until the full driver completes it. A staged checkpoint lets full build the ZIP and XCFramework concurrently without invoking the compiler.

The default retry_build setting permits one retry per slice using retained local objects if at least 60 seconds remain. Repeated errors fail the job. A hard cancellation, machine loss or failed upload requires restoring the previous durable checkpoint. A correction that changes the checkout requires a fresh build under the current compatibility rules.
