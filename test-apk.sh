#!/usr/bin/env bash
set -euo pipefail
export GH_PROMPT_DISABLED=1 GH_NO_UPDATE_NOTIFIER=1
repo=het2000/Astralab
workflow=test-apk.yml
apk=${1:-}
if (( $# < 1 || $# > 2 )) || [[ ! -f $apk || ! -s $apk || $apk != *.apk ]] ||
   { (( $# == 2 )) && [[ $2 != --allow-public-apk ]]; }; then
  echo 'Usage: ./test-apk.sh FILE.apk [--allow-public-apk] (Groq key: Actions Secret only)' >&2
  exit 2
fi
visibility=$(gh repo view "$repo" --json visibility --jq .visibility)
if [[ "$visibility" != PRIVATE && ${2:-} != --allow-public-apk ]]; then
  echo 'STOP: repository is public; an APK release would be publicly downloadable.' >&2
  echo 'Use --allow-public-apk only for an APK explicitly approved for public distribution.' >&2
  exit 2
fi
umask 077
work=$(mktemp -d)
tag=qa-apk-$(python3 -c 'import uuid; print(uuid.uuid4().hex)')
created=0
run=
finished=0
absent() {
  # Verify exact endpoints; neither API errors nor truncated listings prove absence.
  gh api --include "$1" > "$work/check" 2>/dev/null || true
  grep -Eq '^HTTP/[^ ]+ 404([[:space:]]|$)' "$work/check"
}
cleanup() {
  local status=$?
  trap - EXIT
  trap '' INT TERM HUP
  if [[ -n $run ]] && (( ! finished )); then
    gh run cancel "$run" -R "$repo" >/dev/null 2>&1 ||
      printf 'WARNING: could not confirm cancellation of run %s\n' "$run" >&2
  fi
  if (( created )); then
    gh release delete "$tag" --cleanup-tag --yes -R "$repo" >/dev/null 2>&1 || true
    if ! absent "repos/$repo/releases/tags/$tag" || ! absent "repos/$repo/git/ref/tags/$tag"; then
      printf 'WARNING: release cleanup failed or was not verified: %s\n' "$tag" >&2
      status=1
    else
      printf 'Temporary release removed: %s\n' "$tag"
    fi
  fi
  rm -rf -- "$work"
  if (( status != 0 )); then
    printf 'FAIL: APK test or cleanup did not complete successfully\n' >&2
  else
    printf 'PASS: workflow UI checks and actual test-count gate passed. See run summary for scope.\n'
  fi
  exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
cp -- "$apk" "$work/input.apk"
# The random tag is ours; try cleanup even if creation fails after upload starts.
created=1
gh release create "$tag" "$work/input.apk" -R "$repo" --target main \
  --prerelease --latest=false --title "Temporary APK smoke test: $tag" \
  --notes 'Temporary APK asset; visibility matches repository; removed by test-apk.sh.' >/dev/null
# No credential files or dispatch inputs: the workflow uses GROQ_API_KEY Secret.
gh workflow run "$workflow" -R "$repo" --ref main -f "release=$tag" >/dev/null
printf 'Started external APK smoke test (%s); waiting for GitHub Actions.\n' "$tag"

# gh run watch on the installed CLI requires checks:read, unavailable for a
# fine-grained PAT. Poll the Actions API in this one process, with a bounded wait.
for ((i=0; i<10; i++)); do
  run=$(gh run list -R "$repo" -w "$workflow" --branch main --event workflow_dispatch \
    --limit 50 --json databaseId,displayTitle --jq ".[] | select(.displayTitle == \"External APK $tag\") | .databaseId")
  [[ $run =~ ^[0-9]+$ ]] && break
  sleep 6
done
[[ $run =~ ^[0-9]+$ ]] || { run=; echo 'Could not find the dispatched run' >&2; exit 1; }
printf 'Run: https://github.com/%s/actions/runs/%s\n' "$repo" "$run"
for ((i=0; i<36; i++)); do
  if metadata=$(gh api "repos/$repo/actions/runs/$run" --jq '[.status,.conclusion] | join(":")'); then
    if [[ $metadata == completed:* ]]; then finished=1; break; fi
  fi
  sleep 40
done
(( finished )) || { echo 'Timed out waiting for GitHub Actions' >&2; exit 1; }
if [[ $metadata != completed:success ]]; then
  printf 'GitHub result: %s\n' "${metadata#*:}" >&2
  gh run view "$run" -R "$repo" --log-failed > "$work/errors" 2>/dev/null || true
  # Report only known CI diagnostics; do not echo arbitrary APK/runner output.
  grep -E 'test_launcher_shows_visible_ui|Ran [0-9]+ tests?|AssertionError: No visible|RuntimeError: adb|sdkmanager: command not found|/dev/kvm.*(No such file|Permission denied)|UI test gate failed|##\[error\]Process completed with exit code' "$work/errors" | tail -n 12 >&2 || true
  gh api "repos/$repo/actions/runs/$run/jobs" --jq '.jobs[].steps[] | select(.conclusion == "failure" or .conclusion == "cancelled") | "\(.conclusion): \(.name)"' >&2 || true
  exit 1
fi
