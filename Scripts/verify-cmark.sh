#!/usr/bin/env bash
set -euo pipefail
archive="${1:?Usage: verify-cmark.sh path/to/llvm.a}"
test -f "$archive"
xcrun lipo -verify_arch arm64 "$archive"
symbols="$(mktemp)"
trap 'rm -f "$symbols"' EXIT
xcrun nm -gUj "$archive" > "$symbols"
for symbol in cmark_iter_free cmark_iter_get_node cmark_iter_new cmark_iter_next cmark_node_free cmark_node_get_attributes cmark_node_get_fence_info cmark_node_get_heading_level cmark_node_get_list_type cmark_node_get_literal cmark_node_get_title cmark_node_get_type cmark_node_get_url cmark_parse_document; do
    grep -Fxq "_$symbol" "$symbols" || { echo "Missing compiler definition: $symbol" >&2; exit 1; }
done
echo "All 14 required CMark definitions are present."
