import json
import os
from pathlib import Path
import re
import subprocess
import urllib.request
import urllib.error
import time
import unittest
import xml.etree.ElementTree as ET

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
        print('Emulator viewport: 1080x2400 px / density 360 (480 dp wide)', flush=True)
        self.assertIn(b'Success', adb('install', str(TEMP / 'input.apk')))
        adb('shell', 'monkey', '-p', PACKAGE, '-c', 'android.intent.category.LAUNCHER', '1')
        deadline = time.monotonic() + 45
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
            time.sleep(2)
        else:
            self.fail('No visible text or accessibility label from the app after launch')
        if os.environ.get('TEST_GROQ_KEY'):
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
        key = os.environ['TEST_GROQ_KEY']
        request = urllib.request.Request(
            'https://api.groq.com/openai/v1/chat/completions',
            data=json.dumps({'model': 'openai/gpt-oss-20b',
                'messages': [{'role': 'user', 'content': 'Reply with exactly OK'}],
                'max_completion_tokens': 256}).encode(),
            headers={'Authorization': 'Bearer '+key, 'Content-Type': 'application/json',
                     'User-Agent': 'Astralab-QA/1.0'})
        try:
            with urllib.request.urlopen(request, timeout=45) as response:
                answer = json.load(response)
            self.assertTrue(answer.get('choices'), 'Groq returned no choices')
        except urllib.error.HTTPError as error:
            body = error.read(8192).decode(errors='replace')
            reason = 'provider access denied'
            if '1010' in body or 'cloudflare' in body.lower():
                reason = 'edge protection rejected the HTTP client'
            elif 'invalid_api_key' in body:
                reason = 'invalid_api_key'
            elif 'model_not_found' in body:
                reason = 'model_not_found'
            self.fail(f'Groq HTTP status {error.code}; {reason}')
        except (urllib.error.URLError, TimeoutError):
            self.fail('Groq network request failed')
        print('Groq live request: HTTP 200; model openai/gpt-oss-20b', flush=True)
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
        self.enter(self.key_field(), key)
        # Select an available model instead of the app default 120b.
        try:
            self.select_option('Модель groq', 'openai/gpt-oss-20b')
        except AssertionError:
            self.fail('Groq model selector unavailable')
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
        print('App configured: Groq / openai/gpt-oss-20b; opponent time blank', flush=True)
        self.find('ПЕРЕВІРИТИ 0–100', scroll=True, keyboard=True)
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            text = ' '.join(n.get('text', '') for n in self.nodes())
            if 'РЕЗУЛЬТАТ ПОРІВНЯННЯ' in text.upper():
                self.assertIn('Audi', text, 'Result does not identify the requested opponent')
                self.assertIn('BMW', text, 'Result does not identify the configured own car')
                self.assertRegex(text, r'3[.,]9', 'Fixed own-car time was not preserved')
                print('App comparison UI: result shown for BMW M3 vs Audi RS5; fixed own time 3.9 s', flush=True)
                return
            time.sleep(3)
        self.fail('App did not show a comparison result within 90 seconds')


if __name__ == '__main__':
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(AndroidSmoke)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    counts = dict(total=result.testsRun, failures=len(result.failures), errors=len(result.errors),
                  skipped=len(result.skipped), expected_failures=len(result.expectedFailures),
                  unexpected_successes=len(result.unexpectedSuccesses))
    (TEMP / 'external-apk-ui.json').write_text(json.dumps(counts) + '\n', encoding='utf-8')
    raise SystemExit(not result.wasSuccessful())
