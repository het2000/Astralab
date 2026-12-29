# Astralab

Публічне монорепо Android-застосунків. Перший застосунок — `apps/astra-android-smoke/` («Астра Тест»).

## Додати застосунок

Створи `apps/<name>/` (малі латинські літери, цифри та дефіси), додай `AndroidManifest.xml`, Java-джерела в `src/` і `ui-test.py`. Спільний пайплайн для цього шаблону використовує Java 17 та Android SDK 35, підтримує `res/` і генерує підписані тестові APK. Список доступних застосунків можна перевірити командою `python3 scripts/discover-apps.py`. Для додатків з іншою системою збірки спочатку розшир спільний сценарій.

`ui-test.py <apk> <report.json>` виконується на хості, коли емулятор готовий: тест встановлює APK **на емулятор** через `adb`, керує його UI, записує лічильники реально виконаних тестів і повертає ненульовий код при помилці. Формат лічильників перевіряє `scripts/verify-ui-report.py`. Нуль тестів або пропущений тест блокують публікацію APK. Для «Астра Тест» перевіряється, що кнопка змінює лічильник із 0 на 1.

## CI та отримання APK

Workflow **Android APK and UI tests** запускається лише вручну (`workflow_dispatch`), без автоматичних запусків на push, PR чи за розкладом. Вказуй лише потрібний застосунок через поле `app`; наприклад, `gh workflow run android.yml --repo het2000/Astralab --ref main -f app=astra-android-smoke`.

Швидкі перевірки та збірка передують запуску емулятора Android 35 з KVM. Єдине завдання працює на `ubuntu-latest` не більш як 15 хвилин. Новий запуск для тієї самої гілки й застосунку скасовує попередній. Тільки після успішного UI-тесту публікується `apk-<name>` із терміном зберігання 3 дні.

З Ubuntu на телефоні, де `gh` уже авторизований:

```bash
bash scripts/download-apks.sh <run-id>
```

Скрипт приймає лише успішний запуск цього workflow із `main` та зберігає APK у `/sdcard/Download/astra-apk/`. GitHub runner не має доступу до папки телефону. APK тестові: CI створює новий ключ підпису на кожну збірку, тому ці APK не призначені для оновлення вже встановлених версій.

### Сторонній APK: один запуск

```bash
./test-apk.sh /path/to/file.apk
```

Скрипт завантажує APK у тимчасовий prerelease, запускає ручний workflow, чекає на результат і прибирає реліз разом із його тегом із перевіркою видалення. **Репозиторій і його релізи публічні:** прапорець `--allow-public-apk` дозволений лише за окремою явною згодою на публікацію конкретного APK. У разі помилки показується невдалий крок і коротка безпечна діагностика. Потрібні налаштований `gh` з Contents / Actions R/W та `python3`; APK не додається до Git. Встановлення відбувається лише на CI-емулятор з мережею, не на телефон. Поточний сценарій Car Battle із живим Groq описаний нижче; він не є повним тестуванням застосунку. Groq-ключ передається лише через Actions Secret `GROQ_API_KEY`, не через файл, dispatch input, APK або Release.

## External Car Battle live-test scope

The external APK workflow runs offline driver/schema regressions before starting
an emulator. With `GROQ_API_KEY` in Actions Secrets, its single UI integration test
also checks provider access, now prefers Groq / `openai/gpt-oss-120b` through Android
controls, saves a fixed own-car time, leaves the opponent time blank, and requires
a comparison result identifying both cars and preserving the fixed time. A direct
HTTP probe alone is not a successful app comparison. The test uses a 1080×2400 px,
360 dpi emulator viewport; it does not establish small-screen compatibility.

Quick checks, without a device, APK or credentials:

```sh
python3 scripts/test_external_apk_geometry.py
node --test scripts/test_llm_json_schema.js
```

`scripts/llm-json-schema.js` is an original, standalone compatibility helper for
converting Gemini-style schema types/nullability to JSON Schema. It is not an APK
builder and is not automatically injected into arbitrary APKs. Car Battle's
original source project and signing key are not in this repository. A locally
patched, QA-signed APK is a separate test input, not an official source build.
Keep third-party app JavaScript and APK binaries out of Git; use only an explicitly
authorized temporary release for the test, then verify release/tag cleanup.
Neither these checks nor a passing single comparison constitute a full app,
provider, vehicle-data-accuracy, security or physical-phone test.

### Verified QA result (2026-12-29)

[Run 52590811000](https://github.com/het2000/Astralab/actions/runs/52590811000)
completed successfully: **1 real Android UI integration test**, 85.661 s;
16 offline driver tests and 10 schema tests also passed. The Secret-backed Groq
probe returned HTTP 200, and the QA-signed input APK showed a BMW M3 / Audi RS5
comparison with the opponent time left blank and the fixed own-car time of 3.9 s
preserved. This is one live comparison, not a full validation of vehicle data or
all app features. Browser tests using mocked responses are separate offline
checks, not evidence of live provider access. The CI emulator was terminated;
the temporary APK release and tag were removed after the run.

### Local browser edge regressions (mocked API only)

`scripts/test_car_browser_edges.py` accepts a private, user-provided QA web
extraction; no third-party app source or APK is included here. With Playwright
and its Chromium browser already available:

```sh
python3 scripts/test_car_browser_edges.py /path/to/private/qa-web-root
```

Six scenario groups cover blank/whitespace car inputs; invalid/boundary/empty
and comma/dot times; switching Google search off and returning to Groq;
HTTP 400/401/429/500/503 with per-status retry-count assertions when the private retry helper is present; malformed outer/inner JSON and invalid field types; manual-time
confirmation, comparison and reload persistence. External traffic is intercepted
at browser-context level; only mocked Groq responses are supplied and all other
external requests are blocked and fail the test. This is browser QA, not Android,
live API, arbitrary-car-name validation, or evidence of vehicle-data accuracy.

### Provider configuration stage (local only, 2026-12-29)

The manual external-APK workflow has a `provider` choice: `groq` (HTTP probe plus
Android app integration), `gemini` (HTTP probe plus launch smoke **only**, not
Gemini Android integration), or `smoke` (no provider key). Only the selected
provider's Actions Secret is required/injected: `GROQ_API_KEY` or
`GEMINI_API_KEY`. Gemini requires an explicit `model` input: no account model
availability is assumed. Groq defaults to `openai/gpt-oss-120b`; a model override
is optional. There is no silent downgrade to 20b on access/quota errors.
`test-apk.sh` still uses the workflow defaults; it does not expose these new
provider/model choices as shell arguments. A future Gemini run would need a
separately authorized manual dispatch with those choices.

No new Actions or live provider calls were made for this configuration stage.
The earlier successful live run above used **20b**, not 120b. Offline checks do
not confirm either new-model access or the Gemini Secret. Secret-name listing
was attempted but denied (GitHub HTTP 403); no secret values were read.

See [provider QA policy and official references](docs/provider-qa.md) for model
selection, structured-output mode, bounded retry behavior and private APK limits.
