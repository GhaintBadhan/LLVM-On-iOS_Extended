#!/usr/bin/env bash
# Opt-in, durable draft releases. Never publish or overwrite artifacts.
set -euo pipefail
mode="${1:?save or restore}"
export COPYFILE_DISABLE=1
dir="$(mktemp -d "$RUNNER_TEMP/component-v2.XXXXXXXX")"
trap 'rm -rf "$dir"' EXIT
root="$GITHUB_WORKSPACE/.compiler-workspace"
tool="$GITHUB_WORKSPACE/Scripts/component-transport.py"
snap="$GITHUB_WORKSPACE/Scripts/component-snapshot.py"
release_id() {
  gh api --paginate "repos/$GITHUB_REPOSITORY/releases" |
    jq -r --arg tag "$1" '.[] | select(.draft == true and .tag_name == $tag) | .id'
}
case "$mode" in
save)
  pin="$(shasum -a 256 "$GITHUB_WORKSPACE/release-manifest.json" | awk '{print $1}')"
  python3 "$snap" capture --root "$root" --store "$dir/snapshot" \
    --release "$GITHUB_WORKSPACE/release-manifest.json" --report "$GITHUB_WORKSPACE/verification-report.json" --pin "$pin"
  snapshot_pin="$(shasum -a 256 "$dir/snapshot/manifest.json" | awk '{print $1}')"
  python3 "$tool" pack --store "$dir/snapshot" --directory "$dir/assets" --pin "$snapshot_pin"
  transport_pin="$(shasum -a 256 "$dir/assets/transport.json" | awk '{print $1}')"
  python3 "$tool" inspect --directory "$dir/assets" --pin "$transport_pin" --commit "$GITHUB_SHA" > "$dir/names"
  tag="components-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT"
  gh release create "$tag" --repo "$GITHUB_REPOSITORY" --draft --target "$GITHUB_SHA" \
    --title "Modular V2 components $tag" \
    --notes "Single-cohort assembly inputs. Native execution not tested. Do not publish before license review. Transport SHA-256: $transport_pin" \
    "$dir/assets/"*
  id="$(release_id "$tag")"
  [[ "$id" =~ ^[0-9]+$ ]]
  (
    cd "$dir/assets"
    for f in *; do printf '%s\t%s\n' "$f" "$(stat -f %z "$f")"; done | LC_ALL=C sort
  ) > "$dir/expected"
  gh api --paginate "repos/$GITHUB_REPOSITORY/releases/$id/assets" |
    jq -r '.[] | select(.state == "uploaded") | [.name,.size] | @tsv' | LC_ALL=C sort > "$dir/remote"
  cmp "$dir/expected" "$dir/remote"
  printf '### Component store (draft)\n\nTag: **%s**\n\nTransport SHA-256: \x60%s\x60\n\nProducer commit: \x60%s\x60\n' "$tag" "$transport_pin" "$GITHUB_SHA" >> "$GITHUB_STEP_SUMMARY"
  ;;
restore)
  tag="${COMPONENT_TAG:?component tag required}"
  pin="${COMPONENT_PIN:?transport SHA-256 required}"
  [[ "$tag" =~ ^components-[0-9]+-[0-9]+$ && "$pin" =~ ^[0-9a-f]{64}$ ]]
  test ! -e "$GITHUB_WORKSPACE/.component-assembly"
  id="$(release_id "$tag")"
  [[ "$id" =~ ^[0-9]+$ ]]
  gh api --paginate "repos/$GITHUB_REPOSITORY/releases/$id/assets" |
    jq -r '.[] | select(.state == "uploaded") | [.id,.name] | @tsv' > "$dir/assets.tsv"
  mkdir "$dir/assets"
  download() {
    local name="$1" asset
    asset="$(awk -F '\t' -v name="$name" '$2==name {print $1}' "$dir/assets.tsv")"
    [[ "$asset" =~ ^[0-9]+$ ]]
    gh api -H 'Accept: application/octet-stream' "repos/$GITHUB_REPOSITORY/releases/assets/$asset" > "$dir/assets/$name"
  }
  download transport.json
  python3 "$tool" inspect --directory "$dir/assets" --pin "$pin" --commit "$GITHUB_SHA" > "$dir/names"
  while IFS= read -r name; do download "$name"; done < "$dir/names"
  python3 "$tool" unpack --directory "$dir/assets" --store "$dir/snapshot" --pin "$pin" --commit "$GITHUB_SHA"
  snapshot_pin="$(shasum -a 256 "$dir/snapshot/manifest.json" | awk '{print $1}')"
  python3 "$snap" restore --store "$dir/snapshot" --output "$GITHUB_WORKSPACE/.component-assembly" --pin "$snapshot_pin"
  git archive HEAD Makefile Scripts | tar -xf - -C "$GITHUB_WORKSPACE/.component-assembly"
  cp "$dir/assets/transport.json" "$GITHUB_WORKSPACE/component-transport.json"
  ;;
*) exit 2 ;;
esac
