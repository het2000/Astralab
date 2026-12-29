import json
import os
from pathlib import Path
import re
import subprocess
import time
import unittest
import xml.etree.ElementTree as ET
from llm_provider_probe import GROQ_MODEL, probe

TEMP = Path(os.environ['RUNNER_TEMP'])
PACKAGE = os.environ['APK_PACKAGE']
DUMP = '/data/local/tmp/astralab-external.xml'


def adb(*args):
    result = subprocess.run(['adb', '-e', *args], capture_output=True, timeout=45)
    if result.returncode:
        raise RuntimeError(f'adb {args[0]} failed (exit {result.returncode})')
    return result.stdout


class AndroidSmoke(unittest.TestCase):
    def test_launcher_shows_visible_ui(self):
        # Network stays enabled for online UI/API tests. No credentials are
        # embedded in APKs, workflow inputs, releases, or diagnostic output.
        adb('shell', 'cmd', 'connectivity', 'airplane-mode', 'disable')
        adb('shell', 'svc', 'wifi', 'enable')
        # Use a realistic phone viewport (480 x 1067 dp). The runner's tiny
        # default 320 x 640 px profile is not representative of modern phones.
        adb('shell', 'wm', 'size', '1080x2400')
        adb('shell', 'wm', 'density', '360')
        print('Requested emulator viewport: 1080x2400 px / density 360; measured profile follows after launch', flush=True)
        self.assertIn(b'Success', adb('install', str(TEMP / 'input.apk')))
        adb('shell', 'input', 'keyevent', 'KEYCODE_WAKEUP')
        adb('shell', 'wm', 'dismiss-keyguard')
        adb('shell', 'monkey', '-p', PACKAGE, '-c', 'android.intent.category.LAUNCHER', '1')
        deadline = time.monotonic() + 75
        relaunched = False
        while time.monotonic() < deadline:
            adb('shell', 'rm', '-f', DUMP)
            try:
                adb('shell', 'uiautomator', 'dump', DUMP)
                root = ET.fromstring(adb('exec-out', 'cat', DUMP))
                if any(n.get('package') == PACKAGE and (n.get('text') or n.get('content-desc'))
                       for n in root.iter('node')):
                    break
            except (RuntimeError, ET.ParseError, subprocess.TimeoutExpired):
                pass
            if not relaunched and time.monotonic() > deadline - 45:
                adb('shell', 'input', 'keyevent', 'KEYCODE_WAKEUP')
                adb('shell', 'wm', 'dismiss-keyguard')
                adb('shell', 'am', 'force-stop', PACKAGE)
                adb('shell', 'monkey', '-p', PACKAGE, '-c', 'android.intent.category.LAUNCHER', '1')
                relaunched = True
            time.sleep(2)
        else:
            self.safe_snapshot('launch-timeout-before-secret')
            self.fail('No visible text or accessibility label from the app after launch')
        # A cached AVD can finish restoring display overrides during launch.
        adb('shell', 'wm', 'size', '1080x2400')
        adb('shell', 'wm', 'density', '360')
        time.sleep(2)
        print('Stabilized Android display:', adb('shell', 'wm', 'size').decode().strip(), adb('shell', 'wm', 'density').decode().strip(), flush=True)
        provider = os.environ.get('TEST_PROVIDER', 'groq')
        if provider == 'gemini':
            # Explicitly probe-only for Gemini; not an Android API integration claim.
            probe('gemini', os.environ['TEST_API_KEY'], os.environ['TEST_MODEL'])
            print('Gemini HTTP probe passed; Android checked only for launch UI', flush=True)
        elif provider == 'groq' and (os.environ.get('TEST_API_KEY') or os.environ.get('TEST_GROQ_KEY')):
            self.run_groq_checks()

    def nodes(self):
        adb('shell', 'uiautomator', 'dump', DUMP)
        return list(ET.fromstring(adb('exec-out', 'cat', DUMP)).iter('node'))

    @staticmethod
    def bounds(node):
        match = re.fullmatch(r'\[(\d+),(\d+)\]\[(\d+),(\d+)\]', node.get('bounds', ''))
        return tuple(map(int, match.groups())) if match else None

    def viewport(self):
        output = adb('shell', 'wm', 'size').decode(errors='replace')
        sizes = re.findall(r'(?:Physical|Override) size:\s*(\d+)x(\d+)', output)
        self.assertTrue(sizes, 'Cannot determine emulator screen size')
        width, height = map(int, sizes[-1])
        self.assertTrue(width >= 100 and height >= 100, 'Invalid emulator screen size')
        return width, height

    def content_bottom(self, nodes, height):
        bottom = height * 0.94
        for node in nodes:
            if 'Основна навігація' in (node.get('content-desc', '')+' '+node.get('text', '')):
                bounds = self.bounds(node)
                if bounds and 0 < bounds[1] < bottom:
                    bottom = bounds[1]
        return int(bottom)

    def scroll_content(self, nodes=None):
        width, height = self.viewport()
        nodes = self.nodes() if nodes is None else nodes
        bottom = self.content_bottom(nodes, height)
        start, end = int(bottom * 0.88), int(bottom * 0.30)
        self.assertGreater(start, end, 'No scrollable screen area')
        # Stay in the content gutter, outside centered form inputs. A drag
        # starting inside an editor can be consumed as text/cursor selection.
        x = int(width * 0.95)
        adb('shell', 'input', 'swipe', str(x), str(start),
            str(x), str(end), '400')
        time.sleep(0.3)

    def visible(self, node, nodes):
        width, height = self.viewport()
        bounds = self.bounds(node)
        if not bounds:
            return False
        x1, y1, x2, y2 = bounds
        return (0 <= x1 < x2 <= width and 0 <= y1 < y2 <=
                self.content_bottom(nodes, height))

    def tap(self, node):
        bounds = self.bounds(node)
        self.assertIsNotNone(bounds, 'UI control has no bounds')
        x1, y1, x2, y2 = bounds
        width, height = self.viewport()
        self.assertTrue(0 <= x1 < x2 <= width and 0 <= y1 < y2 <= height,
                        'UI control is outside the emulator screen')
        adb('shell', 'input', 'tap', str((x1+x2)//2), str((y1+y2)//2))
        time.sleep(0.5)

    def find(self, label, scroll=False, keyboard=False):
        for attempt in range(12 if scroll else 1):
            nodes = self.nodes()
            matches = [node for node in nodes
                       if label in node.get('text', '') or label in node.get('content-desc', '')]
            if scroll:
                matches = [node for node in matches if self.visible(node, nodes)]
            if matches:
                node = next((n for n in matches if n.get('clickable') == 'true'), matches[-1])
                self.tap(node)
                return
            if scroll:
                self.scroll_content(nodes)
        if keyboard:
            # WebView can retain focus on an input after the IME closes.
            # TAB uses normal browser focus/scroll behavior; never activate an
            # unknown focused control or inject JavaScript into the app.
            for _ in range(8):
                adb('shell', 'input', 'keyevent', 'KEYCODE_TAB')
                nodes = self.nodes()
                matches = [n for n in nodes
                           if (label in n.get('text', '') or label in n.get('content-desc', ''))
                           and n.get('clickable') == 'true' and self.visible(n, nodes)]
                if matches:
                    self.tap(matches[-1])
                    return
        # Whitelist geometry only: never print UI text, input values or dumps.
        token = label.split()[0].casefold()
        diagnostics = []
        for n in nodes:
            text = n.get('text', '')+' '+n.get('content-desc', '')
            kind = ('target' if token in text.casefold() else
                    'navigation' if 'Основна навігація' in text else
                    'scrollable' if n.get('scrollable') == 'true' else
                    'keyboard' if 'inputmethod' in n.get('package', '') else None)
            if kind:
                diagnostics.append({'kind': kind, 'bounds': self.bounds(n),
                                    'clickable': n.get('clickable') == 'true'})
        print('UI geometry:', label, self.viewport(), json.dumps(diagnostics[:24]), flush=True)
        self.fail(f'UI control not found: {label}')

    def select_option(self, label, option):
        # A WebView select has the same accessible name as its label. Choose
        # the View control, not the preceding TextView label.
        for attempt in range(12):
            nodes = self.nodes()
            controls = [n for n in nodes
                        if (n.get('text') == label or n.get('content-desc') == label)
                        and n.get('class') != 'android.widget.TextView'
                        and self.visible(n, nodes)]
            if controls:
                control = controls[-1]
                print('Select control:', label, control.get('class'),
                      control.get('bounds'), 'clickable='+str(control.get('clickable')), flush=True)
                self.tap(control)
                options = [n for n in self.nodes()
                           if option in (n.get('text', '')+' '+n.get('content-desc', ''))]
                if options:
                    self.tap(options[-1])
                    return
                # Some WebView builds expose focus but do not open the select
                # until SPACE/DPAD_CENTER. This still uses real Android input.
                adb('shell', 'input', 'keyevent', 'KEYCODE_SPACE')
                options = [n for n in self.nodes()
                           if option in (n.get('text', '')+' '+n.get('content-desc', ''))]
                if options:
                    self.tap(options[-1])
                    return
                # Native HTML select can be navigated through Android keyboard
                # events even when its option rows have no accessibility nodes.
                for _ in range(1 if option == 'Groq' else 2):
                    adb('shell', 'input', 'keyevent', 'KEYCODE_DPAD_DOWN')
                adb('shell', 'input', 'keyevent', 'KEYCODE_ENTER')
                time.sleep(0.5)
                return
            self.scroll_content(nodes)
        self.fail('Select control unavailable: '+label)

    def key_field(self):
        # WebView exposes off-screen editors with empty bounds. Reacquire the
        # password editor after each scroll; never tap stale/hidden geometry.
        for _ in range(12):
            nodes = self.nodes()
            fields = [n for n in nodes if n.get('class') == 'android.widget.EditText'
                      and (n.get('password') == 'true' or 'API Key' in n.get('text', ''))
                      and self.visible(n, nodes)]
            if fields:
                return fields[0]
            self.scroll_content(nodes)
        self.fail('Visible API key input unavailable')

    def enter(self, node, text):
        self.tap(node)
        # A long DEL key event does not reliably clear a prefilled WebView input.
        adb('shell', 'input', 'keycombination', 'KEYCODE_CTRL_LEFT', 'KEYCODE_A')
        adb('shell', 'input', 'keyevent', 'KEYCODE_DEL')
        # Only test data / alphanumeric key; captured subprocess output is never logged.
        self.assertRegex(text, r'^[A-Za-z0-9_ ./+-]+$')
        adb('shell', 'input', 'text', text.replace(' ', '%s'))
        # BACK with no IME visible exits the activity instead of hiding a keyboard.
        ime = adb('shell', 'dumpsys', 'input_method').decode(errors='replace')
        if 'mInputShown=true' in ime or 'isInputViewShown=true' in ime:
            adb('shell', 'input', 'keyevent', 'KEYCODE_BACK')

    def run_groq_checks(self):
        key = os.environ.get('TEST_API_KEY') or os.environ['TEST_GROQ_KEY']
        model = os.environ.get('TEST_MODEL') or GROQ_MODEL
        probe('groq', key, model)
        print('Groq HTTP probe passed; preferred model selected for UI', flush=True)
        self.keyboard_checks_before_secret()
        self.configure_groq_ui(key, model)

    def safe_snapshot(self, label):
        # Called ONLY before any credential is typed; never a general UI logger.
        self.assertFalse(getattr(self, 'secret_entered', False))
        out = TEMP / 'car-keyboard-qa'
        out.mkdir(exist_ok=True)
        nodes = self.nodes()
        geometry = []
        for n in nodes:
            if n.get('class') == 'android.widget.EditText' or n.get('focused') == 'true' or 'ПЕРЕВІРИТИ' in n.get('text', ''):
                geometry.append(dict(bounds=self.bounds(n), focused=n.get('focused'),
                                     class_name=n.get('class'), password=n.get('password'),
                                     compare='ПЕРЕВІРИТИ' in n.get('text', '')))
        ime = adb('shell', 'dumpsys', 'input_method').decode(errors='replace')
        window = adb('shell', 'dumpsys', 'window', 'windows').decode(errors='replace')
        # Strict geometry-only extraction: no editor info, text or credentials.
        lines = [line.strip() for line in window.splitlines()
                 if any(t in line for t in ('mFrame=', 'Frames:', 'mWindowFrames=', 'mDisplayFrame=', 'mContentFrame=', 'mVisibleFrame=', 'mGivenContentInsets=', 'mGivenVisibleInsets=', 'type=ime', 'type=statusBars', 'type=navigationBars'))]
        record = dict(viewport=self.viewport(), wm_size=adb('shell', 'wm', 'size').decode().strip(), wm_density=adb('shell', 'wm', 'density').decode().strip(), density=360, nodes=geometry,
                      ime_shown=('mInputShown=true' in ime or 'isInputViewShown=true' in ime),
                      window_geometry=lines)
        (out / (label+'.json')).write_text(json.dumps(record, indent=2))
        (out / (label+'.png')).write_bytes(adb('exec-out', 'screencap', '-p'))
        print('Safe pre-secret keyboard snapshot:', label, 'IME shown:', record['ime_shown'], flush=True)
        return record

    def hide_and_blur_test_input(self):
        ime = adb('shell', 'dumpsys', 'input_method').decode(errors='replace')
        if 'mInputShown=true' in ime or 'isInputViewShown=true' in ime:
            adb('shell', 'input', 'keyevent', 'KEYCODE_BACK')
        time.sleep(1)
        # App intentionally hides navigation while an editor retains focus.
        # Move real keyboard focus to a non-editor; no JS / a11y injection.
        for _ in range(5):
            nodes = self.nodes()
            if not any(n.get('focused') == 'true' and n.get('class') == 'android.widget.EditText' for n in nodes):
                break
            adb('shell', 'input', 'keyevent', 'KEYCODE_TAB')
            time.sleep(0.4)
        time.sleep(0.5)

    def keyboard_checks_before_secret(self):
        # Real Android IME from tapped inputs, distinct from a11y text injection.
        adb('shell', 'settings', 'put', 'secure', 'show_ime_with_hard_keyboard', '1')
        self.find('Гараж')
        for index, label in ((0, 'garage-name'), (1, 'garage-time')):
            fields = [n for n in self.nodes() if n.get('class') == 'android.widget.EditText']
            self.tap(fields[index])
            time.sleep(1)
            record = self.safe_snapshot(label+'-ime')
            self.assertTrue(record['ime_shown'], 'Real Android keyboard did not open')
            self.hide_and_blur_test_input()
        self.find('Бій')
        self.find('Вручну', scroll=True)
        for index, label in ((0, 'opponent-name'), (1, 'opponent-time')):
            fields = [n for n in self.nodes() if n.get('class') == 'android.widget.EditText']
            self.tap(fields[index])
            time.sleep(1)
            record = self.safe_snapshot(label+'-ime')
            self.assertTrue(record['ime_shown'], 'Real Android keyboard did not open')
            # Collect button geometry without submitting. IMPORTANT: visible()
            # currently excludes app navigation but not the overlay IME. These
            # snapshots do NOT establish button reachability; compare them with
            # real screenshot / window insets. Fix requires a separately tested
            # IME-aware visibility predicate before treating this as a UI gate.
            for _ in range(3):
                current = self.nodes()
                if any('ПЕРЕВІРИТИ' in n.get('text', '') and self.visible(n, current) for n in current):
                    break
                self.scroll_content()
            self.safe_snapshot(label+'-ime-button-check')
            self.hide_and_blur_test_input()
            # Return scroll to top before locating the next field.
            adb('shell', 'input', 'swipe', '1026', '500', '1026', '1800', '350')
        self.safe_snapshot('battle-ime-hidden')
        self.find('Гараж')

    def configure_groq_ui(self, key, model):
        # Configure the app through real Android UI, without changing its code.
        editable = [n for n in self.nodes() if n.get('class') == 'android.widget.EditText']
        if not any('Volkswagen' in n.get('text', '') for n in editable):
            self.find('Гараж')
            editable = [n for n in self.nodes() if n.get('class') == 'android.widget.EditText']
        self.assertGreaterEqual(len(editable), 2, 'Garage editable fields unavailable')
        self.enter(editable[0], 'BMW M3 Competition 2024 3.0 automatic')
        editable = [n for n in self.nodes() if n.get('class') == 'android.widget.EditText']
        self.enter(editable[1], '3.9')
        self.select_option('Провайдер ШІ', 'Groq')
        self.assertTrue(any('API Key (groq)' in n.get('text', '') for n in self.nodes()),
                        'Groq provider was not selected')
        # Password input may expose its hint in text, never output the dump.
        self.secret_entered = True
        self.enter(self.key_field(), key)
        # Prefer 120b; access is established only by an explicitly authorized probe.
        try:
            self.select_option('Модель groq', model)
        except AssertionError:
            self.fail('Groq model selector unavailable')
        self.assertTrue(any(model in (n.get('text', '')+' '+n.get('content-desc', '')) for n in self.nodes()), 'Selected model not confirmed in UI')
        print('Android UI model confirmed:', model, flush=True)
        self.find('ЗБЕРЕГТИ ГАРАЖ', scroll=True)
        self.find('Бій')
        self.find('Вручну', scroll=True)
        fields = [n for n in self.nodes() if n.get('class') == 'android.widget.EditText']
        self.assertTrue(fields, 'Opponent field unavailable')
        self.enter(fields[0], 'Audi RS5 Sportback 2024 2.9 automatic')
        fields = [n for n in self.nodes() if n.get('class') == 'android.widget.EditText']
        self.assertGreaterEqual(len(fields), 2, 'Optional opponent time field unavailable')
        self.assertIn(fields[1].get('text', ''), ('', 'Залиште порожнім для оцінки ШІ'),
                      'Opponent time must remain blank to require a live API lookup')
        print('App configured: Groq / selected model; opponent time blank', flush=True)
        self.find('ПЕРЕВІРИТИ 0–100', scroll=True, keyboard=True)
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            text = ' '.join(n.get('text', '') for n in self.nodes())
            if 'РЕЗУЛЬТАТ ПОРІВНЯННЯ' in text.upper():
                self.assertIn('Audi', text, 'Result does not identify the requested opponent')
                self.assertIn('BMW', text, 'Result does not identify the configured own car')
                self.assertRegex(text, r'3[.,]9', 'Fixed own-car time was not preserved')
                # Battle result contains only synthetic car data, but persist text
                # only after excluding credentials and password editors entirely.
                self.assertTrue(key not in text, 'Secret unexpectedly visible in result UI')
                result_nodes = self.nodes()
                self.assertFalse(any(n.get('password') == 'true' for n in result_nodes))
                (TEMP / 'car-keyboard-qa' / 'comparison-result.json').write_text(json.dumps(dict(model=model, visible_result_text=text), ensure_ascii=False, indent=2))
                print('App comparison UI: result shown for BMW M3 vs Audi RS5; fixed own time 3.9 s', flush=True)
                return
            time.sleep(3)
        self.fail('App did not show a comparison result within 120 seconds')


if __name__ == '__main__':
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(AndroidSmoke)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    counts = dict(total=result.testsRun, failures=len(result.failures), errors=len(result.errors),
                  skipped=len(result.skipped), expected_failures=len(result.expectedFailures),
                  unexpected_successes=len(result.unexpectedSuccesses))
    (TEMP / 'external-apk-ui.json').write_text(json.dumps(counts) + '\n', encoding='utf-8')
    raise SystemExit(not result.wasSuccessful())
