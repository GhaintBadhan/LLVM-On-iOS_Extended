#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
bash -n Scripts/build-swift-toolchain.sh
bash -n Scripts/preflight.sh
python3 - <<'PY'
import pathlib, re
make = pathlib.Path('Makefile').read_text()
script = pathlib.Path('Scripts/build-swift-toolchain.sh').read_text()
preset = pathlib.Path('Scripts/swift-ios-toolchain-presets.ini').read_text()
version = re.search(r'^SWIFT_BRANCH \?= (\S+)$', make, re.M).group(1)
assert 'SWIFT_BRANCH="${SWIFT_BRANCH:-' + version + '}"' in script, 'Swift defaults diverge'
floor = re.search(r'^darwin-deployment-version-ios=(\S+)$', preset, re.M).group(1)
assert floor == '17.0', 'Compiler host floor must be iOS 17.0'
assert re.search(r'^OS_VER \?= (\S+)"${IOS_DEPLOYMENT_TARGET:-' + floor + '}"' in script, 'iOS deployment defaults diverge'
assert 'ROOT := $(CURDIR)' in make
assert 'libcmark-gfm.a)' not in make and 'libcmark-gfm-extensions.a)' not in make, 'CMark archives must be mandatory'
compile(pathlib.Path('Scripts/patch-lld.py').read_text(), 'patch-lld.py', 'exec')
print('Configuration checks passed')
PY
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
printf '%s\n' '// Swift LLVM fork downstream change start' 'example();' '// Swift LLVM fork downstream change end' > "$tmp/InputFiles.cpp"
python3 Scripts/patch-lld.py "$tmp/InputFiles.cpp"
cp "$tmp/InputFiles.cpp" "$tmp/once.cpp"
python3 Scripts/patch-lld.py "$tmp/InputFiles.cpp"
cmp "$tmp/once.cpp" "$tmp/InputFiles.cpp"
echo "unexpected input" > "$tmp/unexpected.cpp"
if python3 Scripts/patch-lld.py "$tmp/unexpected.cpp"; then echo "Unexpected source should fail"; exit 1; fi
make -n all > "$tmp/build-plan.txt"
make -n clean > "$tmp/clean-plan.txt"
bash Scripts/build-swift-toolchain.sh --help >/dev/null
bash -n Scripts/verify-cmark.sh
PYTHONDONTWRITEBYTECODE=1 python3 Scripts/test-compiler-fixes.py
grep -Fq -- '-DBUILTINS_arm64-apple-darwin_COMPILER_RT_FORCE_BUILD_BAREMETAL_MACHO_BUILTINS_ARCHS:STRING=' Scripts/swift-ios-toolchain-presets.ini
bash -n Scripts/checkpoint-release.sh
PYTHONDONTWRITEBYTECODE=1 python3 Scripts/checkpoint-driver.py test
bash -n Scripts/host-link-probe.sh
PYTHONDONTWRITEBYTECODE=1 python3 Scripts/test-verification.py
bash -n Scripts/toolchain-release.sh
bash -n Scripts/restore-toolchain.sh
PYTHONDONTWRITEBYTECODE=1 python3 Scripts/test-release.py
PYTHONDONTWRITEBYTECODE=1 python3 Scripts/test-backend-profile.py
PYTHONDONTWRITEBYTECODE=1 python3 Scripts/test-compiler-version.py
PYTHONDONTWRITEBYTECODE=1 python3 Scripts/test-language-services.py
PYTHONDONTWRITEBYTECODE=1 python3 Scripts/complete-toolchain.py test
PYTHONDONTWRITEBYTECODE=1 python3 Scripts/runtime-dependencies.py test
PYTHONDONTWRITEBYTECODE=1 python3 Scripts/sdk-platforms.py test
PYTHONDONTWRITEBYTECODE=1 python3 Scripts/swiftpm-compatibility.py test
PYTHONDONTWRITEBYTECODE=1 python3 Scripts/build-native-swiftpm.py test
python3 - <<'PY'
from pathlib import Path
assert 'arm64-apple-ios17.0' in Path("Scripts/host-link-probe.sh").read_text()
assert '"compiler_deployment_floor": "17.0"' in Path("Scripts/release-manifest.py").read_text()
assert 'FLOOR = 17 << 16' in Path("Scripts/runtime-dependencies.py").read_text()
print("iOS 17 host deployment checks passed")
PY
echo "Phase 1 through 13 completion preflight passed (no compiler built)."
, make, re.M).group(1) == floor
assert 'IOS_DEPLOYMENT_TARGET="${IOS_DEPLOYMENT_TARGET:-' + floor + '}"' in script, 'iOS deployment defaults diverge'
assert 'ROOT := $(CURDIR)' in make
assert 'libcmark-gfm.a)' not in make and 'libcmark-gfm-extensions.a)' not in make, 'CMark archives must be mandatory'
compile(pathlib.Path('Scripts/patch-lld.py').read_text(), 'patch-lld.py', 'exec')
print('Configuration checks passed')
PY
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
printf '%s\n' '// Swift LLVM fork downstream change start' 'example();' '// Swift LLVM fork downstream change end' > "$tmp/InputFiles.cpp"
python3 Scripts/patch-lld.py "$tmp/InputFiles.cpp"
cp "$tmp/InputFiles.cpp" "$tmp/once.cpp"
python3 Scripts/patch-lld.py "$tmp/InputFiles.cpp"
cmp "$tmp/once.cpp" "$tmp/InputFiles.cpp"
echo "unexpected input" > "$tmp/unexpected.cpp"
if python3 Scripts/patch-lld.py "$tmp/unexpected.cpp"; then echo "Unexpected source should fail"; exit 1; fi
make -n all > "$tmp/build-plan.txt"
make -n clean > "$tmp/clean-plan.txt"
bash Scripts/build-swift-toolchain.sh --help >/dev/null
bash -n Scripts/verify-cmark.sh
PYTHONDONTWRITEBYTECODE=1 python3 Scripts/test-compiler-fixes.py
grep -Fq -- '-DBUILTINS_arm64-apple-darwin_COMPILER_RT_FORCE_BUILD_BAREMETAL_MACHO_BUILTINS_ARCHS:STRING=' Scripts/swift-ios-toolchain-presets.ini
bash -n Scripts/checkpoint-release.sh
PYTHONDONTWRITEBYTECODE=1 python3 Scripts/checkpoint-driver.py test
bash -n Scripts/host-link-probe.sh
PYTHONDONTWRITEBYTECODE=1 python3 Scripts/test-verification.py
bash -n Scripts/toolchain-release.sh
bash -n Scripts/restore-toolchain.sh
PYTHONDONTWRITEBYTECODE=1 python3 Scripts/test-release.py
PYTHONDONTWRITEBYTECODE=1 python3 Scripts/test-backend-profile.py
PYTHONDONTWRITEBYTECODE=1 python3 Scripts/test-compiler-version.py
PYTHONDONTWRITEBYTECODE=1 python3 Scripts/test-language-services.py
PYTHONDONTWRITEBYTECODE=1 python3 Scripts/complete-toolchain.py test
PYTHONDONTWRITEBYTECODE=1 python3 Scripts/runtime-dependencies.py test
PYTHONDONTWRITEBYTECODE=1 python3 Scripts/sdk-platforms.py test
PYTHONDONTWRITEBYTECODE=1 python3 Scripts/swiftpm-compatibility.py test
echo "Phase 1 through 13 preflight passed (no compiler built)."
