# Car Battle provider QA policy (2026-12-29, local configuration stage)

## Model and JSON schema

Preferred Groq model: **`openai/gpt-oss-120b`**. Groq describes it as its flagship
120B open-weight model. Its official cards list MMLU 90.0 and MMMLU 81.3 versus
20b's 85.3 and 75.7. This is evidence for choosing a stronger general reasoning /
multilingual candidate, **not a benchmark of vehicle acceleration accuracy**.
The card lists higher prices and lower token speed than 20b; account limits,
current availability and actual latency have not been checked. No fallback is
silently attempted on model-not-found, authentication or quota errors.

- https://console.groq.com/docs/model/openai/gpt-oss-120b
- https://console.groq.com/docs/model/openai/gpt-oss-20b
- https://console.groq.com/docs/structured-outputs

The private application already listed 120b first among Groq choices; the old
QA driver explicitly selected 20b. The new own driver/probe and browser fixtures
select 120b. Existing user settings and other provider defaults are not migrated.

Groq officially supports `response_format.type = "json_schema"` with **both
strict:true and strict:false** on 120b and 20b. The existing original Astralab
helper converts uppercase Gemini schema types and nullable values recursively.
It deliberately retains **strict:false**, which is supported by 120b and accepts
the application's optional fields without changing their semantics. This is
best-effort output, not a guarantee of schema compliance; app-side validation
and invalid-output regression cases remain necessary. Strict mode requires all
object properties to be required and `additionalProperties:false`; simply
flipping the flag on these schemas would be wrong. No JSON-mode downgrade or
retry of invalid-schema HTTP 400 is implemented.

## Temporary Gemini errors and bounded retry

Official Gemini troubleshooting identifies 429 RESOURCE_EXHAUSTED and 503
UNAVAILABLE as retry candidates, recommends exponential backoff, jitter and a
maximum attempt count, and warns against retrying client errors such as 400,
402 and 403. A 429 may be a persistent quota issue, not temporary congestion.
We do not claim that the new Secret, a particular model, or current capacity is
working without a separately authorized live test.

- https://ai.google.dev/gemini-api/docs/troubleshooting (retrieved directly over
  HTTPS; a page extractor returned a misleading page-not-found shell)
- https://github.com/googleapis/python-genai/blob/main/google/genai/_api_client.py
  (official SDK reference, **not copied into this repository**)
- https://github.com/googleapis/googleapis/blob/master/google/rpc/error_details.proto
  (`RetryInfo.retry_delay` specifies the minimum wait)
- https://www.rfc-editor.org/rfc/rfc9110.html#name-retry-after (HTTP header syntax)

Our independent minimal policy is intentionally stricter than SDK defaults:

- At most **3 total attempts** (initial plus two retries) for HTTP
  429/500/502/503/504 only. No retries for 400/401/402/403/404/422, malformed JSON,
  schema errors or other statuses. Successful semantic follow-up requests
  (e.g. optional web-search enrichment) are separate requests, not retries.
- Deterministic exponential pauses of **1s, 2s**. Jitter is recommended by Google
  for distributed clients but is not added in this small bounded QA policy.
- Honor `Retry-After` seconds or HTTP-date and Google `RetryInfo.retryDelay`
  when present, taking the larger hint and never waiting less than backoff.
  The server is **not guaranteed** to supply either hint or expose the header
  to browser CORS clients. The native response header path is preserved.
- Each pause is limited to **10s**. If the minimum server hint exceeds 10s,
  **stop**, rather than retrying too early. Exhaustion returns the provider error.
- **30s per attempt**, no deliberate retry after network rejection/timeout.
  Browser fetch receives AbortSignal. Capacitor native connect/read timeouts
  are finite but cancellation is not guaranteed, so a timed-out native call
  is terminal and no potentially overlapping retry is launched.
- JS timeout covers fetch plus reading body; successful HTTP bodies are not
  retried if invalid. The Python probe uses urllib's 30s socket timeout rather
  than a strict whole-operation deadline; repeated streamed data can extend
  it. The overall existing job timeout remains 15 minutes.
- Never print key material, provider response bodies, or request headers.

`scripts/llm-retry.js` implements the JS policy; `llm_provider_probe.py` implements
the independent opt-in HTTP probe. They are not SDK installations. The private
QA v2 patch attaches the JS policy to Groq's actual bridge and Gemini's actual
`qe`/Capacitor path, not just to tests. It disables Gemini's old error fallback
that reissued requests on 400/403/429, avoiding nested retries and auth retries.
This changes fallback behavior: an incompatible Google-search/schema request
will now fail rather than silently retry without tools. The preexisting
non-Gemini providers retain their previous bridge timeout behavior.

## Workflow and verification boundary

`test-apk.yml` remains `workflow_dispatch` only; minimal contents:read,
ubuntu-latest, 15-minute timeout and clean-before-secrets AVD caching are retained.
Only the chosen provider's Secret is evaluated for injection. Missing unrelated
Secrets do not block a test; `smoke` needs neither. Keys are never dispatch inputs
or committed files. Secret-name listing was attempted with `gh secret list`,
but the configured token returned HTTP 403, so **GEMINI_API_KEY presence is
reported by the owner, not independently confirmed**, and no values were read.

Local quick checks (no APK/device/credentials):

```sh
node --test scripts/test_llm_json_schema.js scripts/test_llm_retry.js
python3 scripts/test_llm_provider_probe.py
python3 scripts/test_external_apk_geometry.py
```

Private-bundle VM tests and browser interception additionally check the patched
assets, including native-transport fixtures; these are **mocks, not live Android
or provider tests**. A mock marked native does not execute Capacitor on Android.
No new workflow run, temporary Release, APK upload, phone install or physical
phone interaction was performed in this stage.

The new APK is a separately named, privately stored **QA provider-v2** build,
not an official source build and **not Android-live-verified**. It uses a new
local QA signing key and cannot be treated as a signed update to the prior
QA APK. Earlier QA and original APK files are hash-checked as unchanged. No
third-party JS/APK or signing key is committed to this public repository.
The original source project and proper signing workflow are still missing.

### Recorded local results

- 10 schema + 17 bounded-retry Node tests: **27/27 PASS**.
- Independent Python probe fixtures: **8/8 PASS**; Android driver fixtures:
  **16/16 PASS**.
- Private patched-bundle VM fixtures: **19/19 PASS**, including browser/native
  transport fixtures and full Gemini wrapper no-nested-retry cases.
- Chromium 360×740: **6/6 scenario groups PASS**, 16 mocked Groq requests, all
  using 120b in the request payload; external traffic blocked. The first run
  exposed a stale test expectation of one attempt per 429/500; it was updated
  to assert the intended three-attempt behavior. This was not a live failure.
- Both workflow YAMLs parsed locally and verified manual-only, contents:read,
  ubuntu-latest and 15-minute job timeouts; selected Secret wiring checked.
- New QA APK signature verifies, and all **8 web assets** match tested files
  byte-for-byte. Original and previous QA APK hashes remain unchanged.

These results were obtained locally, not by a new GitHub Actions run. They do
not establish 120b account access, Gemini model availability, Android behavior,
API performance under real overload, or vehicle-data correctness.

## Later authorized Android live cycle

The subsequent three-attempt cycle is documented in
[live120b-android-qa.md](live120b-android-qa.md). Two independent 120b probes
succeeded, but **no 120b Android comparison result was reached**. Real keyboard
evidence exposed overlay/button-visibility and driver limitations. All runs
finished, all temporary releases/tags were removed and verified 404, and no
new APK was delivered to Download. Do not read the local-stage results above
or the successful earlier 20b run as an Android 120b integration PASS.
