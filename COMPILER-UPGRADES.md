# Phase 8 — coordinated compiler upgrades

Local Make selects Swift 6.4.0. Actions selects Swift 6.4.2. Swift 6.4.3 is opt-in. All three report LLVM 21.1.6. Swift 6.4.2 and 6.4.3 share an LLVM revision, while 6.4.0 uses a separate pin. Do not replace Swift's LLVM fork with an unrelated llvmorg release: Swift and the Nyxian embedded C++ interfaces require coordinated compatibility.

Reviewed source pairs live in `Scripts/compiler-versions.json`. Exact Swift and LLVM Git revisions are checked after upstream update-checkout and before builds; other sibling source revisions are recorded in release provenance, not independently pinned by this lock. A changed tag or LLVM version fails closed. Release identity, backend profile, runtime profile and runner environment are recorded separately.

Eight upstream source files were compared between 6.4.0 and 6.4.3, with identical blob hashes: LLVM CMakeLists, Swift driver arguments, Swift build_script_invocation.py, LLD InputFiles.cpp, compiler-rt builtins CMakeLists, LLVMExternalProjectUtils.cmake, builtin-config-ix.cmake and config-ix.cmake. This is source-level compatibility evidence, not a real build or ABI test.

## Test sequence

1. Complete the baseline full build, checkpoint replay and Nyxian integration first.
2. On the same reviewed orchestration commit, fresh workspace and matching runner, select swift-6.4.3-RELEASE, the same backend as the control build and original runtime floors. Do not combine the version and backend experiments initially.
3. Complete static artifact and host link verification, restore the pinned candidate, and review the consumer's embedded Swift/LLVM/LLD API and required dylibs before expanding its accepted Swift version. The existing Nyxian consumer intentionally rejects 6.4.3 until that review.
4. Build the IDE against the new exact headers/libraries and perform actual on-device Swift, C-family, mixed-language and Velora regression tests. Only then consider promotion.

No upstream major LLVM migration or Swift development snapshot is enabled. Validate each new compiler candidate on device before promotion.
