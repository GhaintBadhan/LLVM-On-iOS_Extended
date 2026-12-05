#!/usr/bin/env bash
# Uses Xcode's host compiler/linker, not the newly built iOS executables.
set -euo pipefail
root="$(cd "${1:?toolchain root}" && pwd)"
report="${2:?verification report}"
archive="$(python3 - "$root" "$report" <<'PY'
import json, pathlib, sys
print(pathlib.Path(sys.argv[1]) / json.load(open(sys.argv[2]))["archive"])
PY
)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
sdk="$(xcrun --sdk iphoneos --show-sdk-path)"
cat > "$tmp/cmark.c" <<'C'
#include <stddef.h>
typedef struct cmark_node cmark_node;
extern cmark_node *cmark_parse_document(const char *, size_t, int);
extern void cmark_node_free(cmark_node *);
int main(void) {
    cmark_node *n = cmark_parse_document("hello", 5, 0);
    if (!n) return 1;
    cmark_node_free(n);
    return 0;
}
C
xcrun --sdk iphoneos clang -target arm64-apple-ios17.0 -isysroot "$sdk" \
  "$tmp/cmark.c" "$archive" -Wl,-undefined,error -lc++ -lz -o "$tmp/cmark-probe"
python3 - "$root" "$report" "$tmp/cmark-probe" <<'PY'
import importlib.util, json, pathlib, sys
root, report, probe = map(pathlib.Path, sys.argv[1:])
spec = importlib.util.spec_from_file_location("verify", root / "Scripts/verify-toolchain.py")
v = importlib.util.module_from_spec(spec)
spec.loader.exec_module(v)
v.check_binary(probe, v.MH_EXECUTE)
data = json.loads(report.read_text())
data["status"] = "static checks and host CMark compile/link passed"
data["host_link_probe"] = "Xcode clang/ld, iOS ARM64, CMark parse and free; not executed"
report.write_text(json.dumps(data, indent=2) + "\n")
PY
echo "Host-driven iOS CMark compile/link probe passed (not executed)."
