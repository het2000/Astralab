import json
from pathlib import Path
import re
import subprocess
import sys
import time
import unittest
import xml.etree.ElementTree as ET

PACKAGE = 'ua.astra.localsmoke'
DUMP = '/data/local/tmp/astralab-ui.xml'


def adb(*args):
    result = subprocess.run(['adb', *args], check=True, capture_output=True,
                            text=True, encoding='utf-8', timeout=25)
    return result.stdout


def wait_for(*labels):
    deadline = time.monotonic() + 45
    visible = {}
    while time.monotonic() < deadline:
        adb('shell', 'rm', '-f', DUMP)
        try:
            adb('shell', 'uiautomator', 'dump', DUMP)
            nodes = ET.fromstring(adb('exec-out', 'cat', DUMP)).iter('node')
            visible = {node.get('text'): node for node in nodes
                       if node.get('package') == PACKAGE}
        except (subprocess.SubprocessError, ET.ParseError):
            time.sleep(1)
            continue
        if all(label in visible for label in labels):
            return visible
        time.sleep(1)
    raise SystemExit(f'Expected {labels!r}; last observed: {list(visible)!r}')


class CounterTest(unittest.TestCase):
    def test_one_tap_increments_counter(self):
        print(adb('install', '-r', apk).strip(), flush=True)
        print(adb('shell', 'am', 'start', '-W', '-n', f'{PACKAGE}/.MainActivity').strip(), flush=True)
        label = 'Додати +1'
        button = wait_for('Натискань: 0', label)[label]
        bounds = re.fullmatch(r'\[(\d+),(\d+)\]\[(\d+),(\d+)\]', button.get('bounds', ''))
        self.assertIsNotNone(bounds, 'Button has invalid bounds')
        self.assertEqual(button.get('clickable'), 'true')
        x1, y1, x2, y2 = map(int, bounds.groups())
        self.assertTrue(x1 < x2 and y1 < y2, 'Button has empty bounds')
        adb('shell', 'input', 'tap', str((x1 + x2) // 2), str((y1 + y2) // 2))
        wait_for('Натискань: 1')


if __name__ == '__main__':
    apk, report = sys.argv[1:]
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(CounterTest)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    counts = dict(total=result.testsRun, failures=len(result.failures),
                  errors=len(result.errors), skipped=len(result.skipped),
                  expected_failures=len(result.expectedFailures),
                  unexpected_successes=len(result.unexpectedSuccesses))
    Path(report).write_text(json.dumps(counts) + '\n', encoding='utf-8')
    sys.exit(not result.wasSuccessful())
