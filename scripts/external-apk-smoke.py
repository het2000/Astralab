import json
import os
from pathlib import Path
import subprocess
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
        # No Internet access or accounts for an APK supplied from outside CI.
        adb('shell', 'cmd', 'connectivity', 'airplane-mode', 'enable')
        adb('shell', 'svc', 'wifi', 'disable')
        self.assertEqual(adb('shell', 'settings', 'get', 'global', 'airplane_mode_on').strip(), b'1')
        self.assertEqual(adb('shell', 'settings', 'get', 'global', 'wifi_on').strip(), b'0')
        # Airplane mode can leave routes on virtual Ethernet. Enforce isolation
        # in the guest kernel, independently of its interfaces or routing tables.
        adb('root')
        adb('wait-for-device')
        self.assertEqual(adb('shell', 'id', '-u').strip(), b'0')
        for firewall in ('iptables', 'ip6tables'):
            for chain in ('INPUT', 'OUTPUT'):
                interface = '-i' if chain == 'INPUT' else '-o'
                rule = ('!', interface, 'lo', '-j', 'DROP')
                adb('shell', firewall, '-w', '5', '-I', chain, '1', *rule)
                rules = adb('shell', firewall, '-w', '5', '-S', chain).splitlines()
                active = next((line for line in rules if line.startswith(b'-A ')), b'')
                self.assertEqual(active, f'-A {chain} ! {interface} lo -j DROP'.encode(),
                                 f'Guest firewall did not block non-loopback {chain} ({firewall})')
        adb('unroot')
        adb('wait-for-device')
        self.assertNotEqual(adb('shell', 'id', '-u').strip(), b'0')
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
                    return
            except (RuntimeError, ET.ParseError, subprocess.TimeoutExpired):
                pass
            time.sleep(2)
        self.fail('No visible text or accessibility label from the app after launch')


if __name__ == '__main__':
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(AndroidSmoke)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    counts = dict(total=result.testsRun, failures=len(result.failures), errors=len(result.errors),
                  skipped=len(result.skipped), expected_failures=len(result.expectedFailures),
                  unexpected_successes=len(result.unexpectedSuccesses))
    (TEMP / 'external-apk-ui.json').write_text(json.dumps(counts) + '\n', encoding='utf-8')
    raise SystemExit(not result.wasSuccessful())
