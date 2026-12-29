#!/usr/bin/env bash
set -euo pipefail
run=${1:?Usage: download-apks.sh RUN_ID}
[[ $run =~ ^[0-9]+$ ]] || exit 2
repo=het2000/Astralab
export GH_PROMPT_DISABLED=1
workflow=$(gh api "repos/$repo/actions/workflows/android.yml" --jq '.id')
metadata=$(gh api "repos/$repo/actions/runs/$run" --jq '[.workflow_id, .head_branch, .conclusion, .head_repository.full_name, .event] | @tsv')
expected="$workflow"$'\tmain\tsuccess\thet2000/Astralab\t'
if [[ $metadata != "${expected}workflow_dispatch" ]]; then
  echo 'Expected a successful Astralab Android workflow run from main.' >&2
  exit 1
fi
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
# Extract each artifact into its own directory, even if only one matches.
gh run download "$run" --repo "$repo" --pattern 'apk-*' --dir "$work"
dest=/sdcard/Download/astra-apk
mkdir -p -- "$dest"
shopt -s nullglob
apks=("$work"/apk-*/*.apk "$work"/*.apk)
if (( ${#apks[@]} == 0 )); then
  echo 'No APKs in the run artifacts.' >&2
  exit 1
fi
for apk in "${apks[@]}"; do
  name=${apk##*/}
  [[ $name =~ ^[a-z0-9][a-z0-9-]*\.apk$ && -s $apk ]] || exit 1
  tmp=$(mktemp "$dest/.astralab.XXXXXXXX")
  if ! cp -- "$apk" "$tmp" || ! cmp -s -- "$apk" "$tmp" || ! mv -fT -- "$tmp" "$dest/$name"; then
    rm -f -- "$tmp"
    exit 1
  fi
  printf '%s\n' "$dest/$name"
done
