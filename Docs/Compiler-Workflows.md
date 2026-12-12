# Compiler workflow map

Both compiler workflows run manually. See the [current defaults](../README.md#start-a-build).

| Task | Workflow and settings | Result |
|---|---|---|
| Build the compiler | [Build or restore](../.github/workflows/build-compiler.yml) with defaults | Up to five sequential compiler jobs |
| Time compiler slices | Enable `measure_slices` | Optional JSON in the compiler logs |
| Compare upstream and Extended | [Compare clean builds](../.github/workflows/benchmark-toolchains.yml) | Linux fixture tests followed by two macOS builds and a comparison |
| Resume a build | Enter `checkpoint_tag` and `checkpoint_pin` on the producer revision | Restored workspace |
| Select libraries | Set a [compiler goal](../MODULAR-BUILD.md#building-selected-components) | Component checkpoint and selected archive exports |
| Assemble saved inputs | Disable `full_build` and `native_swiftpm`, supply `component_tag` and `component_pin` | Reassembled artifact |
| Test native SwiftPM | Disable `full_build`, enable `native_swiftpm` and leave tags blank | Experimental libraries |

The Linux SwiftPM host probe runs separately from the optional native SwiftPM build.

## Historical recovery references

The V4 assembly and incremental candidates are host-validated, not Nyxian device-approved. The V7.8 R3 framework producer still consumes Actions artifacts 15977225899 and 15976528975 from run 47623702334. Do not delete them before a verified durable backup and restore migration.

Keep checkpoint-47614512165-1, components-47621051890-1, V4 runtime, SourceKit, clangd, SwiftPM and assembly drafts. The incremental recovery recipes retain their original checkpoint and producer commit pins. The full build's known component-store restore explicitly checks out its original producer to avoid mixing scripts from different cohorts. SourceKit and clangd are separated so the known missing-generator workaround stays in the clangd recipe. Other full-build checkpoint compatibility checks are intentionally unchanged.

| Workflow | Previous ref | Original blob |
|---|---|---|
| assemble-toolchain.yml | modular-v4-final-assembly | e00a5c1764524699704282f95836d36cbce2c3e4 |
| recover-ios-builtins.yml | modular-v3-runtime-recovery | f50438eb9de03c098bdea437df0860e253c6f377 |
| build-clangd.yml | modular-v4-clangd-recovery | 4ff0b89208ff9e099e9b00d1181bde34ac4674c2 |
| build-sourcekit.yml | modular-v4-language-services | 0237dc851d03d16f410717f4a503226cd3661ece |
| recover-ios-runtimes.yml | modular-v4-missing-components | e179fc87063c932a2dd30be81be26d17fde2ddf2 |
| build-swiftpm.yml | modular-v4-native-swiftpm | f21c916c19702b74b97359755617dfb0a9f117f5 |
| build-compiler.yml | 42a0c624e2758334666458303cd9ff78bfd5ffb2 | 29ec5212ecb6e8b25a929d66a3784ec07fdf44b5 |
