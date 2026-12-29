#!/usr/bin/env bash
set -euo pipefail
export GH_PROMPT_DISABLED=1 GH_NO_UPDATE_NOTIFIER=1
repo=het2000/Astralab
workflow=test-apk.yml
apk=${1:-}
if (( $# < 1 || $# > 2 )) || [[ ! -f $apk || ! -s $apk || $apk != *.apk ]]; then
  echo 'Usage: ./test-apk.sh FILE.apk [APPROVED_TEST_KEY_FILE]' >&2
  exit 2
fi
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
  --notes 'Temporary private asset; removed by test-apk.sh.' >/dev/null
# Approved temporary test key is sent through stdin, never CLI argv or logs.
# This opt-in mode retains it in GitHub dispatch metadata; revoke after use.
python3 - "$tag" "${2:-}" <<'PY' | gh workflow run "$workflow" -R "$repo" --ref main --json >/dev/null
import json
from pathlib import Path
import re
import sys
payload = {'release': sys.argv[1]}
if sys.argv[2]:
    content = Path(sys.argv[2]).read_text(encoding='utf-8-sig')
    match = re.search(r'\bgsk_[A-Za-z0-9]+', content)
    if not match:
        raise SystemExit('No Groq test key found in the supplied file')
    payload['groq_key'] = match.group(0)
print(json.dumps(payload))
PY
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
