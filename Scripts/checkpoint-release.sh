#!/usr/bin/env bash
# Archive only the isolated compiler workspace, not the checkout or its credentials.
set -euo pipefail
export COPYFILE_DISABLE=1
mode="${1:?save or restore}"
root="$GITHUB_WORKSPACE/.compiler-workspace"
dir="$(mktemp -d "$RUNNER_TEMP/llvm-checkpoint.XXXXXXXX")"
heartbeat=""
cleanup() {
  if [[ -n "$heartbeat" ]]; then kill "$heartbeat" 2>/dev/null || true; wait "$heartbeat" 2>/dev/null || true; fi
  rm -rf "$dir"
}
trap cleanup EXIT
fingerprint="$dir/current-compatibility.txt"
{
  printf 'format=1\ncommit=%s\nworkspace=%s\nhome=%s\nruntime_profile=%s\n' "$GITHUB_SHA" "$root" "$HOME" "$MODERN_RUNTIME_TARGETS"
  printf 'backend_profile=%s\nswift_release=%s\n' "${LLVM_BACKEND_PROFILE:-baseline}" "${SWIFT_BRANCH:-swift-6.4.0-RELEASE}"
  printf 'language_services=%s\noptimization_profile=%s\n' "${LLVM_LANGUAGE_SERVICES:-off}" "${LLVM_OPTIMIZATION_PROFILE:-release}"
  printf 'runner=%s\nimage_os=%s\nimage_version=%s\n' "$RUNNER_OS/$RUNNER_ARCH" "$ImageOS" "$ImageVersion"
  uname -m
  sw_vers
  xcode-select -p
  xcodebuild -version
  xcrun --sdk iphoneos --show-sdk-path
  xcrun --sdk macosx --show-sdk-path
  xcrun --find clang
  for tool in cmake ninja python3; do command -v "$tool"; "$tool" --version; done
} > "$fingerprint"

release_id() {
  gh api --paginate "repos/$GITHUB_REPOSITORY/releases" |
    jq -r --arg tag "$1" '.[] | select(.draft == true and .tag_name == $tag) | .id'
}
case "$mode" in
save)
  test -d "$root"
  test -f "$RUNNER_TEMP/checkpoint-status.json"
  test ! -e "$root/.git"
  cp "$fingerprint" "$dir/checkpoint-compatibility.txt"
  cp "$RUNNER_TEMP/checkpoint-status.json" "$dir/checkpoint-status.json"
  du -sh "$root"
  df -h "$RUNNER_TEMP"
  # Preserve the same tar+gzip transport, but prioritize checkpoint throughput.
  # Use pigz only when already installed; no extra network dependency.
  compressor=(gzip -1)
  if command -v pigz >/dev/null 2>&1; then compressor=(pigz -1 -p 2); fi
  echo "Checkpoint compression: ${compressor[*]}"
  (
    while sleep 60; do
      printf 'Checkpoint save heartbeat %s\n' "$(date -u +%FT%TZ)"
      du -sh "$dir" || true
      df -h "$RUNNER_TEMP" || true
    done
  ) &
  heartbeat=$!
  tar --format pax -C "$GITHUB_WORKSPACE" -cf - .compiler-workspace |
    "${compressor[@]}" |
    split -b 1000m -a 3 - "$dir/workspace.tar.gz.part-"
  echo "Checkpoint compression complete; calculating asset hashes."
  (
    cd "$dir"
    shasum -a 256 checkpoint-compatibility.txt checkpoint-status.json workspace.tar.gz.part-* > SHA256SUMS
    shasum -a 256 -c SHA256SUMS
  )
  echo "Checkpoint hashes verified; uploading draft release assets."
  tag="checkpoint-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT${CHECKPOINT_SUFFIX:-}"
  gh release create "$tag" --repo "$GITHUB_REPOSITORY" --draft --target "$GITHUB_SHA" \
    --title "LLVM intermediate checkpoint $tag" \
    --notes "Intermediate compiler workspace. Not an installable toolchain. Keep draft pending redistribution review." \
    "$dir/checkpoint-compatibility.txt" "$dir/checkpoint-status.json" "$dir/SHA256SUMS" "$dir"/workspace.tar.gz.part-*
  id="$(release_id "$tag")"
  [[ "$id" =~ ^[0-9]+$ ]]
  (
    cd "$dir"
    for f in checkpoint-compatibility.txt checkpoint-status.json SHA256SUMS workspace.tar.gz.part-*; do
      printf '%s\t%s\n' "$f" "$(stat -f %z "$f")"
    done | LC_ALL=C sort > expected.tsv
  )
  gh api --paginate "repos/$GITHUB_REPOSITORY/releases/$id/assets" |
    jq -r '.[] | select(.state == "uploaded") | [.name,.size] | @tsv' |
    LC_ALL=C sort > "$dir/remote.tsv"
  cmp "$dir/expected.tsv" "$dir/remote.tsv"
  {
    printf '### CHECKPOINT ONLY — compiler not yet complete\n\nResume tag: **%s**\n\n' "$tag"
    cat "$dir/checkpoint-status.json"
    printf '\nCheckpoint SHA256SUMS pin: \x60%s\x60\n' "$(shasum -a 256 "$dir/SHA256SUMS" | awk '{print $1}')"
    printf '\nAsset sizes checked; restore verifies SHA-256 and environment.\n'
  } >> "$GITHUB_STEP_SUMMARY"
  pin="$(shasum -a 256 "$dir/SHA256SUMS" | awk '{print $1}')"
  printf 'tag=%s\npin=%s\n' "$tag" "$pin" >> "$GITHUB_OUTPUT"
  ;;
restore)
  tag="$CHECKPOINT_TAG"
  [[ "$tag" =~ ^checkpoint-[0-9]+-[0-9]+(-slice[2-5])?$ ]] || { echo "Invalid checkpoint tag"; exit 1; }
  test ! -e "$root"
  id="$(release_id "$tag")"
  [[ "$id" =~ ^[0-9]+$ ]]
  legacy_commit="b4d5ed061acdc6018fdbe6ab6024a7f13841af15"
  legacy_tag="checkpoint-47614512165-1"
  migration_file=Scripts/complete-toolchain.py
  # Slice 2 of run 48912045922. Pin the manifest recorded by the next job.
  if [[ "$tag" == "checkpoint-48912045922-1-slice2" ]]; then
    legacy_tag="$tag"
    legacy_commit="18ed2bcbc61c1cbe689ff82515a735343ab71c23"
    migration_file=Scripts/target-runtime-audit.py
    recorded_pin=742678b00fe78c65d697c3292ff5c49237bbf006863a77fb80eca5ca85d87451
    CHECKPOINT_PIN="${CHECKPOINT_PIN:-$recorded_pin}"
    [[ "$CHECKPOINT_PIN" == "$recorded_pin" ]] || { echo "Slice 2 pin mismatch"; exit 1; }
    [[ "$(shasum -a 256 "$GITHUB_WORKSPACE/$migration_file" | awk '{print $1}')" == 7bb7a398634d1609b5e2da576afc39e54d22565974e4c0da6af69566ea5be971 ]] || {
      echo "Unexpected runtime audit revision"; exit 1;
    }
    git -C "$GITHUB_WORKSPACE" diff --quiet "$legacy_commit" "$GITHUB_SHA" -- . ':(exclude)Scripts/checkpoint-release.sh' ':(exclude)Scripts/target-runtime-audit.py'
  fi
  migrate=false
  if [[ "$tag" == "$legacy_tag" && "$GITHUB_SHA" != "$legacy_commit" ]]; then
    # Older checkpoints require an independently supplied pin.
    if [[ ! "${CHECKPOINT_PIN:-}" =~ ^[0-9a-f]{64}$ ]]; then
      echo "Migration requires the exact SHA256SUMS pin from workflow #65 summary."
      exit 1
    fi
    legacy_pin="$CHECKPOINT_PIN"
    test "$(gh api "repos/$GITHUB_REPOSITORY/releases/$id" --jq '.target_commitish')" = "$legacy_commit"
    git -C "$GITHUB_WORKSPACE" cat-file -e "$legacy_commit^{commit}"
    git -C "$GITHUB_WORKSPACE" merge-base --is-ancestor "$legacy_commit" "$GITHUB_SHA"
    # Fail closed if anything in compiler/build orchestration besides these
    # two reviewed packaging/restore scripts differs.
    changed="$(git -C "$GITHUB_WORKSPACE" diff --name-only "$legacy_commit" "$GITHUB_SHA" -- Makefile Scripts | LC_ALL=C sort)"
    expected="$(printf '%s\n' Scripts/checkpoint-release.sh "$migration_file")"
    [[ "$changed" == "$expected" ]]
    migrate=true
    echo "Pinned legacy checkpoint migration: $legacy_commit -> $GITHUB_SHA"
  fi
  gh api --paginate "repos/$GITHUB_REPOSITORY/releases/$id/assets" |
    jq -r '.[] | select(.state == "uploaded") | [.id,.name] | @tsv' > "$dir/assets.tsv"
  for name in checkpoint-compatibility.txt checkpoint-status.json SHA256SUMS; do
    asset="$(awk -F '\t' -v name="$name" '$2==name {print $1}' "$dir/assets.tsv")"
    [[ "$asset" =~ ^[0-9]+$ ]]
    gh api -H 'Accept: application/octet-stream' "repos/$GITHUB_REPOSITORY/releases/assets/$asset" > "$dir/$name"
  done
  if [[ -n "${CHECKPOINT_PIN:-}" ]]; then
    [[ "$CHECKPOINT_PIN" =~ ^[0-9a-f]{64}$ ]]
    [[ "$(shasum -a 256 "$dir/SHA256SUMS" | awk '{print $1}')" == "$CHECKPOINT_PIN" ]]
  fi
  if [[ "$migrate" == true ]]; then
    # Only the producer commit may differ; all profile, path, host, SDK,
    # tool and image identity checks remain byte-for-byte identical.
    sed "s/^commit=$GITHUB_SHA$/commit=$legacy_commit/" "$fingerprint" > "$dir/legacy-expected.txt"
    cmp "$dir/checkpoint-compatibility.txt" "$dir/legacy-expected.txt"
  else
    cmp "$dir/checkpoint-compatibility.txt" "$fingerprint"
  fi
  awk -F '\t' '$2 ~ /^workspace\.tar\.gz\.part-[a-z][a-z][a-z]$/ {print $1 "\t" $2}' "$dir/assets.tsv" > "$dir/parts.tsv"
  test -s "$dir/parts.tsv"
  while IFS=$'\t' read -r asset name; do
    [[ "$asset" =~ ^[0-9]+$ ]]
    gh api -H 'Accept: application/octet-stream' "repos/$GITHUB_REPOSITORY/releases/assets/$asset" > "$dir/$name"
  done < "$dir/parts.tsv"
  (
    cd "$dir"
    printf '%s\n' checkpoint-compatibility.txt checkpoint-status.json workspace.tar.gz.part-* | LC_ALL=C sort > expected-files.txt
    awk '{print $2}' SHA256SUMS | LC_ALL=C sort > manifest-files.txt
    cmp expected-files.txt manifest-files.txt
    shasum -a 256 -c SHA256SUMS
  )
  # Only accept checkpoints produced by this repository's trusted workflow.
  # Preserve original relative symlinks, modes and timestamps for Ninja.
  cat "$dir"/workspace.tar.gz.part-* | tar -xzpf - -C "$GITHUB_WORKSPACE"
  test -f "$root/Makefile"
  test -f "$root/swift/utils/build-script"
  test ! -e "$root/.git"
  # Ensure the build orchestration still equals the reviewed checkout.
  if [[ "$migrate" == true ]]; then
    mkdir "$dir/legacy"
    git -C "$GITHUB_WORKSPACE" archive "$legacy_commit" Makefile Scripts | tar -xf - -C "$dir/legacy"
    cmp "$root/Makefile" "$dir/legacy/Makefile"
    diff -r -x __pycache__ "$root/Scripts" "$dir/legacy/Scripts"
    # Replace only the two checked orchestration files; preserve all
    # compiler sources, action ledger, Ninja databases and object timestamps.
    for f in Scripts/checkpoint-release.sh "$migration_file"; do
      test -f "$root/$f" && test ! -L "$root/$f"
      cp -p "$GITHUB_WORKSPACE/$f" "$root/$f"
    done
    printf '%s\n' "$legacy_commit $legacy_tag $legacy_pin" >> "$root/.nyxian-checkpoint/migrated-from.txt"
    echo "Migrated verified checkpoint; compiler inputs and build state unchanged."
  fi
  cmp "$root/Makefile" "$GITHUB_WORKSPACE/Makefile"
  diff -r -x __pycache__ "$root/Scripts" "$GITHUB_WORKSPACE/Scripts"
  echo "Restored checkpoint $tag"
  ;;
*) echo "Usage: $0 save|restore"; exit 2 ;;
esac
