# Measuring iOS compiler builds

Use [Build or restore compiler toolchain](../.github/workflows/build-compiler.yml) with `measure_slices=true` to collect timings. Run `python3 Scripts/test-performance.py` locally to check the measurement scripts.

## Historical comparisons

The separate clean-build comparison workflow was retired. Its [last configuration](https://github.com/GhaintBadhan/LLVM-On-iOS_Extended/blob/08b8e794a1dd3cfcf16a644d38b15091320677c1/.github/workflows/benchmark-toolchains.yml) documents the original measurement procedure. To compare archived reports, run `python3 Scripts/compare-performance.py ORIGINAL_DIR EXTENDED_DIR` with both complete artifact directories. Extended also stages and packages SwiftToolchain.zip, so differences reflect both the compiler versions and the deliverables.

Choose the same runner label for both. Matching successful runs produce a summary with Extended's percentage change from the original. Negative values mean less time, memory or storage. Match image, CPU, SDK and machine details before comparing. Repeat paired measurements at least three times and compare medians. Queue time, checkout, artifact uploads and checkpoint transfers are excluded. A timeout does not establish a speed ratio. The normal checkpoint workflow runs the compiler directly by default. Enable `measure_slices` to collect `slice-metrics.json` in the compiler log artifact. Report and summary write failures produce warnings while preserving the compiler exit code. Treat a missing report as an unavailable measurement. Never compare a partial slice directly to a full build.

Process-tree RSS is sampled every five seconds. Shared memory may be counted multiple times and short peaks may be missed. Workspace and framework sizes use allocated disk space after the command. Free-space change is volume-wide. CPU seconds include children collected by the build command. None of these measures battery use.

## On-device compiler latency

Include Scripts/device-benchmark.h in a local test target linked against the actual compiler wrapper. Use the same app revision, device, OS, SDK, project digest and flags for both builds. Record each candidate SHA-256 alongside its report. Run offline on a serial worker at the same thermal state. Start a fresh process per candidate and workload. Alternate the order for three paired sessions.

Call measure_ios_compiler(csv, context, prepare, run) with a writable FILE. The prepare callback sets up each input outside timing. The run callback must wait for compilation or linking to finish and validate the output. Both return zero on success. Discard the file on any error. Measure separately a clean mixed Swift/C compile, a one-file edit with previous objects retained, and a Mach-O link using the same objects. For clean trials clear the same caches on each call. For edit trials restore the same baseline and apply the same edit every time.

Run `python3 Scripts/compare-performance.py original.csv extended.csv` for each matched pair. Match identities manually before comparison. The first invocation is separate from the median of seven repetitions. Peak memory is the process lifetime high-water mark, including the app. This measures compiler work inside the app. Measuring performance of generated apps requires a separate identical workload in those apps.
