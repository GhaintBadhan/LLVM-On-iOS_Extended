# Resumable compiler builds

The driver records completed actions in order. Interrupted actions can reuse Ninja objects. Failed actions remain pending. See the [current defaults](README.md#start-a-build) for a normal build.

## Test a manual handoff

1. Run `make preflight` locally.
2. In **Build or restore compiler toolchain**, keep `full_build=true` and `compiler_goal=full`. Start with blank tags and pins. Set `max_slices=1` and `max_actions=1` to inspect one driver action.
3. Record the draft checkpoint tag, SHA-256 pin and completed action from the summary.
4. Dispatch the identical revision and profiles with the recorded `checkpoint_tag` and `checkpoint_pin`. Check for `NYXIAN REUSE` followed by a new action.
5. Restore `max_actions=1000` and `max_slices=5` for normal continuation. Leave `stop_after_action` blank unless targeting an exact driver key.

## Storage and limitations

The split draft checkpoint retains sources, generated headers, host tools, objects, symlinks, timestamps and Ninja databases. Keep a known-good checkpoint until the next one restores successfully. Review redistribution terms before publication.

Restore checks the producer commit, paths, tool versions, runner image and profiles. Even a documentation commit changes the revision. Resume older checkpoints on the original revision. The single historical migration in [checkpoint-release.sh](Scripts/checkpoint-release.sh) has additional pin and source checks.

## Automatic runner handoff

Use the [default compiler settings](README.md#start-a-build) for automatic continuation. Keep the same image and build settings throughout. The optional `measure_slices` setting controls reporting only.

The default for `max_slices` is 5. Choose 1 for manual continuation. Values 2–5 authorize up to that many sequential macOS compiler jobs, each with its own slice_minutes budget, queue time and workspace transfers. Extra jobs can incur charges. They start only after a successful checkpoint upload. The next job restores the previous draft by tag and checks the SHA-256 pin and environment before replay. Failures and completed builds stop the chain.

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

For a small first test choose core, then pass its checkpoint_tag and checkpoint_pin to pair. Continue from the pair checkpoint with full. Keep the same commit, source release, profiles and runner environment. Each next goal must still be ahead of the saved driver position. Use an earlier checkpoint for a different branch of work. Never merge independent Ninja directories. Select `full` directly to avoid manual component stops.

Core, clang, lld and pair also export the named static archives with SHA-256 hashes as workflow artifacts. They are individual link inputs requiring matching headers and transitive libraries. The complete draft checkpoint carries those dependencies for continued compilation. The LLVM product stays pending until the full driver completes it. A staged checkpoint lets full build the ZIP and XCFramework concurrently without invoking the compiler.

The default retry_build setting permits one retry per slice using retained local objects if at least 60 seconds remain. Repeated errors fail the job. A hard cancellation, machine loss or failed upload requires restoring the previous durable checkpoint. A correction that changes the checkout requires a fresh build under the current compatibility rules.
