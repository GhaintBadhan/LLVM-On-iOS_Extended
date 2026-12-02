#!/usr/bin/env bash
# Completed compiler candidates only; checkpoints use checkpoint-release.sh.
set -euo pipefail
dir="$(mktemp -d "$RUNNER_TEMP/llvm-final.XXXXXXXX")"
trap 'rm -rf "$dir"' EXIT
root="$GITHUB_WORKSPACE/.compiler-workspace"
tag="toolchain-${GITHUB_SHA:0:12}-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT"
test -s "$GITHUB_WORKSPACE/LLVM-toolchain.tar.gz"
cp "$GITHUB_WORKSPACE/verification-report.json" "$dir/"
split -b 1000m -a 3 "$GITHUB_WORKSPACE/LLVM-toolchain.tar.gz" "$dir/toolchain.tar.gz.part-"
python3 Scripts/release-manifest.py create --directory "$dir" --root "$root" \
  --tag "$tag" --commit "$GITHUB_SHA" --repository "$GITHUB_REPOSITORY" --profile "$MODERN_RUNTIME_TARGETS"
pin="$(shasum -a 256 "$dir/manifest.json" | awk '{print $1}')"
python3 Scripts/release-manifest.py verify --directory "$dir" --tag "$tag" \
  --commit "$GITHUB_SHA" --repository "$GITHUB_REPOSITORY" --manifest-sha256 "$pin"
# No automatic publication or replacement of prior release assets.
gh release create "$tag" --repo "$GITHUB_REPOSITORY" --draft --target "$GITHUB_SHA" \
  --title "Completed compiler candidate $tag" \
  --notes "Host/static verification passed. Full ABI and device tests pending. Do not publish before license and redistribution review. Manifest SHA-256: $pin" \
  "$dir/manifest.json" "$dir/verification-report.json" "$dir"/toolchain.tar.gz.part-*
id="$(gh api --paginate "repos/$GITHUB_REPOSITORY/releases" | jq -r --arg tag "$tag" '.[] | select(.draft == true and .tag_name == $tag) | .id')"
[[ "$id" =~ ^[0-9]+$ ]]
(
  cd "$dir"
  for file in manifest.json verification-report.json toolchain.tar.gz.part-*; do
    printf '%s\t%s\n' "$file" "$(stat -f %z "$file")"
  done | LC_ALL=C sort > expected.tsv
)
gh api --paginate "repos/$GITHUB_REPOSITORY/releases/$id/assets" |
  jq -r '.[] | select(.state == "uploaded") | [.name,.size] | @tsv' |
  LC_ALL=C sort > "$dir/remote.tsv"
cmp "$dir/expected.tsv" "$dir/remote.tsv"
cp "$dir/manifest.json" "$GITHUB_WORKSPACE/release-manifest.json"
{
  printf '### Completed compiler candidate (draft)\n\n'
  printf 'Release: **%s**\n\nCommit: \x60%s\x60\n\nManifest SHA-256: \x60%s\x60\n\n' "$tag" "$GITHUB_SHA" "$pin"
  printf 'Remote asset sizes checked. Pin this digest when restoring. Device and full ABI verification are pending.\n'
} >> "$GITHUB_STEP_SUMMARY"
