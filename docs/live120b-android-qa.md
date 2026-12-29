# Car Battle: bounded live 120b / Android keyboard QA (2026-12-29)

**Outcome: NOT verified for delivery. All three newly authorized CI attempts
completed unsuccessfully; no fourth run. No APK copied to Download or installed.**
This does not replace the earlier successful **20b** run with a 120b success.

## Runs and API boundary

| Attempt | Run | UI test outcome / time | Stop point |
|---|---|---|---|
| 1 | [52597175941](https://github.com/het2000/Astralab/actions/runs/52597175941) | 1 executed, FAIL, 37.977 s | After successful 120b HTTP probe and two real-IME snapshots, driver could not find Battle navigation while editor focus remained. |
| 2 | [52598323519](https://github.com/het2000/Astralab/actions/runs/52598323519) | 1 executed, FAIL, 50.715 s | No accessible app UI after launch; custom skin conflicted with cached snapshot (snapshot load error). No provider probe reached. Root cause beyond this is unconfirmed. |
| 3 | [52599412838](https://github.com/het2000/Astralab/actions/runs/52599412838) | 1 executed, FAIL, 150.231 s | 120b HTTP probe and seven pre-secret snapshots completed; driver failed `Selected model not confirmed in UI` before saving garage / requesting comparison. |

The two completed independent probe operations explicitly requested
`openai/gpt-oss-120b`, not 20b, and received successful JSON responses containing
choices. The probe does not retain HTTP bodies or per-attempt telemetry; exact
HTTP attempt count and isolated probe latency are not logged (bounded 1–3
attempts per operation). The third probe's log interval after display reporting
was approximately 0.24 s, not a separately instrumented latency measurement.
Android comparison submissions/results: **0 / 0**. BMW M3 versus Audi RS5,
result-field validity, and saved user 3.9 s are **not verified in this new cycle**.
The model-selector failure is a driver/UI-verification failure, not evidence
that the provider rejected 120b or that 20b was used.

## Actual Android evidence, not CSS or mocks

API 35 Google APIs x86_64 emulator. Requested 1080×2400 / density 360, but
`wm size`, JSON and PNGs actually show **1080×1920 / density 360** (480×853 dp).
The requested profile was not achieved; do not call these 2400-high captures.
No second stable profile tested. Not POCO/HyperOS and not proof of the owner's
exact keyboard behavior.

Artifact: **`car-keyboard-qa-52599412838`**, retained three days. Its seven PNGs
and seven matching geometry JSONs were downloaded and every PNG read visually.
All captures happened before entering any API key into the clean app. Geometry
JSON contains whitelisted bounds, focus/password booleans and window/inset
lines, not editor text. No general screenshots, UI dumps or logcat artifacts
were restored. Native taps opened the real Android IME; this is separate from
accessibility text injection (none used for these keyboard captures).

Files inside the artifact:

- `garage-name-ime.png`: normal bottom-docked QWERTY keyboard begins at y=1146;
  own name field is visible around [90,882][990,1008].
- `garage-time-ime.png`: bottom-docked numeric keyboard with comma and dot,
  begins at y=1254; focused time [90,1030][990,1154] remains above it.
- `opponent-name-ime.png` and `opponent-name-ime-scrolled.png`: QWERTY begins
  y=1146; text remains readable but field bottom at y=1154 is clipped about
  8 px. Compare button accessibility bounds [90,1590][990,1723] are underneath
  the keyboard, not touch-visible.
- `opponent-time-ime.png` and `opponent-time-ime-scrolled.png`: numeric keyboard
  begins y=1254, focused time [90,1030][990,1154] is visible; compare button
  [90,1307][990,1440] is under the keyboard.
- `battle-ime-hidden.png`: IME hidden and app navigation restored after BACK plus
  moving focus with real TAB events. Compare bounds [90,1806][990,1868] overlap
  bottom app navigation beginning around y=1710 in this captured top-scroll
  state; successful closed-keyboard button access was not established.

Window evidence: app frame [0,54][1080,1920], system bars 54 px; IME's reported
`mGivenContentInsets` / `mGivenVisibleInsets` top 1092 (text), 1200 (numeric),
1812 (hidden). Adding app top 54 gives visual keyboard tops 1146 / 1254 / 1866.
Thus visible area below the status bar is about 1092 px / 485 dp with QWERTY,
1200 px / 533 dp with numeric IME. The fixed app header further consumes about
294 px; the usable form region is considerably smaller. Focus causes some
vertical positioning/scrolling, but the input is not always fully clear of IME.

**Driver limitation discovered:** `visible()` accounts for app navigation but
not overlay IME. The loop incorrectly treated the compare button as visible
and could skip swiping; the historical `-scrolled` filename does not prove a
scroll happened. No claim of successful auto-scroll or button reachability.
Future snapshots are renamed `-ime-button-check`; a proper IME-aware predicate
and independently verified model-selector state are prerequisites to a new
live cycle. Screenshot and accessibility focus timing can also disagree; use
combined visual/inset evidence, not accessibility bounds alone.

## APK, commits and privacy

Input remains the private **QA provider-v2**, a re-signed patched APK, not an
official source build or signed update. No new APK patch/signing occurred here.
Size **3,925,839 bytes**; QA certificate SHA-256
`aaf39c95d18416bde1c92bf0c713d5ecd204f8bdaf9af2e639e2fa6e0f1a6670`.
SHA-256 `4fa5add312e3abb41b93d6b5fc674e85292682956470cf79c6a1ef54a4f7174c`;
local `apksigner verify` passes. A separately downloaded temporary Release input
was also verified with the same SHA-256 and valid signature. No third-party JS,
APK or signing key entered Git. Secrets stayed exclusively in selected Actions
Secrets, never workflow inputs or evidence.

Test commits: `a80b710` → `a2fede6` → `de9f1e9`. Offline checks before the final
run: 27 Node schema/retry, 8 Python probe and 18 driver tests PASS. They do not
make the failed Android integration successful. Workflows remain manual-only,
ubuntu-latest, contents:read, 15-minute timeout, clean-before-secrets AVD cache.

## Cleanup

All three jobs explicitly logged `OK: killing emulator, bye bye`. Temporary
Release **and git-ref** endpoints were independently verified HTTP 404 for:

- `qa-apk-caebd65edc234ed6a01f84202a99c8cc`
- `qa-apk-240852b7456242cc8174bb6f543c5293`
- `qa-apk-d07a8c6ac06244748d6c4a8cadfe4c61`

Final queued/in_progress/waiting/pending/requested counts: 0/0/0/0/0.
Local browser/emulator processes: 0. No phone control/install; no new Download
APK because the required live comparison + UI success condition was not met.
