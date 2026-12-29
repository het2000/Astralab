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
        adb('shell', 'wm', 'size', '1080x2400')
        adb('shell', 'wm', 'density', '180')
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
                    if os.environ.get('TEST_GROQ_KEY'):
                        self.run_groq_checks()
                    return
            except (RuntimeError, ET.ParseError, subprocess.TimeoutExpired):
                pass
            time.sleep(2)
        self.fail('No visible text or accessibility label from the app after launch')

    def nodes(self):
        adb('shell', 'uiautomator', 'dump', DUMP)
        return list(ET.fromstring(adb('exec-out', 'cat', DUMP)).iter('node'))

    def tap(self, node):
        bounds = re.fullmatch(r'\[(\d+),(\d+)\]\[(\d+),(\d+)\]', node.get('bounds', ''))
        self.assertIsNotNone(bounds, 'UI control has no bounds')
        x1, y1, x2, y2 = map(int, bounds.groups())
        adb('shell', 'input', 'tap', str((x1+x2)//2), str((y1+y2)//2))
        time.sleep(0.5)

    def find(self, label, scroll=False):
        for attempt in range(7 if scroll else 1):
            matches = [node for node in self.nodes()
                       if label in node.get('text', '') or label in node.get('content-desc', '')]
            if matches:
                # HTML select exposes its label, not its selected option.
                node = next((n for n in matches if n.get('clickable') == 'true'), matches[-1])
                self.tap(node)
                return
            if scroll:
                adb('shell', 'input', 'swipe', '540', '1650', '540', '650', '400')
        # Accessibility labels only, scrub the exact credential before logging.
        key = os.environ.get('TEST_GROQ_KEY', '')
        labels = [(n.get('class', '').split('.')[-1],
                   (n.get('text') or n.get('content-desc') or '')[:160])
                  for n in self.nodes() if n.get('password') != 'true']
        diagnostic = json.dumps(labels, ensure_ascii=False)
        if key:
            diagnostic = diagnostic.replace(key, '[REDACTED]')
        print('UI labels: '+diagnostic, flush=True)
        self.fail(f'UI control not found: {label}')

    def enter(self, node, text):
        self.tap(node)
        adb('shell', 'input', 'keyevent', 'KEYCODE_MOVE_END')
        adb('shell', 'input', 'keyevent', '--longpress', 'KEYCODE_DEL')
        # Only test data / alphanumeric key; captured subprocess output is never logged.
        self.assertRegex(text, r'^[A-Za-z0-9_ ./+-]+$')
        adb('shell', 'input', 'text', text.replace(' ', '%s'))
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
        self.find('Провайдер ШІ', scroll=True)
        self.find('Groq', scroll=True)
        # Password input may expose its hint in text, never output the dump.
        fields = [n for n in self.nodes() if n.get('class') == 'android.widget.EditText'
                  and (n.get('password') == 'true' or 'ключ' in n.get('text', '').lower())]
        self.assertTrue(fields, 'API key input unavailable')
        self.enter(fields[0], key)
        # Select an available model instead of the app default 120b.
        try:
            self.find('Модель groq', scroll=True)
            self.find('openai/gpt-oss-20b', scroll=True)
        except AssertionError:
            self.fail('Groq model selector unavailable')
        self.find('ЗБЕРЕГТИ ГАРАЖ', scroll=True)
        adb('shell', 'input', 'keyevent', 'KEYCODE_BACK')
        self.find('Вручну', scroll=True)
        fields = [n for n in self.nodes() if n.get('class') == 'android.widget.EditText']
        self.assertTrue(fields, 'Opponent field unavailable')
        self.enter(fields[0], 'Audi RS5 Sportback 2024 2.9 automatic')
        self.find('Порівняти вручну', scroll=True)
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            text = ' '.join(n.get('text', '') for n in self.nodes())
            if 'РЕЗУЛЬТАТ ПОРІВНЯННЯ' in text.upper():
                print('App comparison UI: result shown for BMW M3 vs Audi RS5', flush=True)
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
