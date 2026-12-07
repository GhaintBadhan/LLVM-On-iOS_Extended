#!/usr/bin/env bash
# Download only a specifically pinned release; no "latest" or mutable alias.
set -euo pipefail
repo="${1:?owner/repository}"
tag="${2:?release tag}"
commit="${3:?compiler source commit}"
pin="${4:?expected manifest SHA-256}"
dest="${5:?new output archive path}"
[[ "$repo" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ && "$tag" =~ ^toolchain-[0-9a-f]{12}-[0-9]+-[0-9]+$ ]]
[[ "$commit" =~ ^[0-9a-f]{40}$ && "$pin" =~ ^[0-9a-f]{64}$ ]]
test ! -e "$dest" && test ! -L "$dest"
here="$(cd "$(dirname "$0")" && pwd)"
dir="$(mktemp -d)"
out=""
trap 'rm -rf "$dir"; if [[ -n "$out" ]]; then rm -f "$out"; fi' EXIT
prefix=""
if [[ "$repo" == GhaintBadhan/LLVM-On-iOS_Extended && "$tag" == toolchain-4388668b7e69-47621051890-1 ]]; then
  id=470985503
  prefix="$tag--"
  gh api "repos/$repo/releases/$id" | jq -e '.draft == true and .tag_name == "components-47621051890-1"' >/dev/null
else
  id="$(gh api --paginate "repos/$repo/releases" | jq -r --arg tag "$tag" '.[] | select(.tag_name == $tag) | .id')"
fi
[[ "$id" =~ ^[0-9]+$ ]]
gh api --paginate "repos/$repo/releases/$id/assets" |
  jq -r '.[] | select(.state == "uploaded") | [.id,.name] | @tsv' > "$dir/remote.tsv"
download() {
  local name="$1" asset
  asset="$(awk -F '\t' -v name="$prefix$name" '$2==name {print $1}' "$dir/remote.tsv")"
  [[ "$asset" =~ ^[0-9]+$ ]]
  gh api -H 'Accept: application/octet-stream' "repos/$repo/releases/assets/$asset" > "$dir/$name"
}
download manifest.json
python3 "$here/release-manifest.py" inspect --directory "$dir" --tag "$tag" \
  --commit "$commit" --repository "$repo" --manifest-sha256 "$pin" > "$dir/assets.txt"
while IFS= read -r name; do
  download "$name"
done < "$dir/assets.txt"
python3 "$here/release-manifest.py" verify --directory "$dir" --tag "$tag" \
  --commit "$commit" --repository "$repo" --manifest-sha256 "$pin"
# Reassemble but do not extract or execute downloaded contents.
out="$(mktemp "$(dirname "$dest")/.toolchain.XXXXXXXX")"
cat "$dir"/toolchain.tar.gz.part-* > "$out"
gzip -t "$out"
# No replacement of an existing archive, even if it appeared during download.
python3 - "$out" "$dest" <<'PY'
import os, sys
os.link(sys.argv[1], sys.argv[2])
PY
echo "Verified archive restored: $dest"
