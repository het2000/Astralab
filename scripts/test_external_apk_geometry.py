"""Offline regression tests; no device, network, APK or credentials required."""
import importlib.util
import os
from pathlib import Path
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

with patch.dict(os.environ, {'RUNNER_TEMP': '/tmp', 'APK_PACKAGE': 'test.example'}):
    spec = importlib.util.spec_from_file_location(
        'external_smoke', Path(__file__).with_name('external-apk-smoke.py'))
    smoke = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(smoke)


def node(bounds, **attrs):
    return ET.Element('node', {'bounds': bounds, **attrs})


class GeometryTests(unittest.TestCase):
    def setUp(self):
        self.case = smoke.AndroidSmoke('test_launcher_shows_visible_ui')
        self.adb_patch = patch.object(smoke, 'adb', return_value=b'Physical size: 320x640\n')
        self.adb = self.adb_patch.start()
        self.addCleanup(self.adb_patch.stop)
        sleep = patch.object(smoke.time, 'sleep')
        sleep.start()
        self.addCleanup(sleep.stop)

    def test_snapshot_forbidden_after_secret_entry(self):
        self.case.secret_entered = True
        with self.assertRaises(AssertionError):
            self.case.safe_snapshot('forbidden')
        self.adb.assert_not_called()

    def test_blur_uses_tab_without_back_when_ime_already_hidden(self):
        editor = node('[0,0][100,100]', **{'focused': 'true', 'class': 'android.widget.EditText'})
        button = node('[0,0][100,100]', **{'focused': 'true', 'class': 'android.widget.Button'})
        with patch.object(self.case, 'nodes', side_effect=[[editor], [button]]):
            self.case.hide_and_blur_test_input()
        self.assertIn(('shell', 'input', 'keyevent', 'KEYCODE_TAB'), [c.args for c in self.adb.call_args_list])
        self.assertNotIn(('shell', 'input', 'keyevent', 'KEYCODE_BACK'), [c.args for c in self.adb.call_args_list])

    def test_physical_viewport(self):
        self.assertEqual(self.case.viewport(), (320, 640))

    def test_override_viewport(self):
        self.adb.return_value = b'Physical size: 1080x1920\nOverride size: 320x640\n'
        self.assertEqual(self.case.viewport(), (320, 640))

    def test_missing_viewport_fails_closed(self):
        self.adb.return_value = b''
        with self.assertRaisesRegex(AssertionError, 'Cannot determine'):
            self.case.viewport()

    def test_small_emulator_swipe_stays_above_navigation(self):
        nav = node('[0,570][320,615]', **{'content-desc': 'Основна навігація'})
        self.case.scroll_content([nav])
        call = self.adb.call_args.args
        self.assertEqual(call[:3], ('shell', 'input', 'swipe'))
        x1, y1, x2, y2 = map(int, call[3:7])
        self.assertEqual((x1, x2), (304, 304))
        self.assertTrue(0 < y2 < y1 < 570)

    def test_large_emulator_swipe_scales(self):
        self.adb.return_value = b'Physical size: 1080x1920\n'
        self.case.scroll_content([])
        args = self.adb.call_args.args
        self.assertEqual((args[3], args[5]), ('1026', '1026'))
        self.assertTrue(0 < int(args[6]) < int(args[4]) < 1920)

    def test_swipe_avoids_centered_form_editor(self):
        editor = node('[45,300][275,540]', **{'class': 'android.widget.EditText'})
        self.case.scroll_content([editor])
        x = int(self.adb.call_args.args[3])
        self.assertGreater(x, self.case.bounds(editor)[2])
        self.assertLess(x, 320)

    def test_hidden_or_covered_controls_not_visible(self):
        nav = node('[0,570][320,615]', **{'content-desc': 'Основна навігація'})
        for bounds in ('[0,0][0,0]', '[0,550][320,590]', '[0,650][320,690]', ''):
            with self.subTest(bounds=bounds):
                self.assertFalse(self.case.visible(node(bounds), [nav]))
        self.assertTrue(self.case.visible(node('[16,300][304,340]'), [nav]))

    def test_offscreen_tap_rejected_without_input(self):
        with self.assertRaisesRegex(AssertionError, 'outside'):
            self.case.tap(node('[400,700][500,800]'))
        self.assertFalse(any(call.args[:3] == ('shell', 'input', 'tap')
                             for call in self.adb.call_args_list))

    def test_visible_tap_center(self):
        self.case.tap(node('[16,300][304,340]'))
        self.assertEqual(self.adb.call_args.args, ('shell', 'input', 'tap', '160', '320'))

    def test_find_scrolls_past_covered_button(self):
        nav = node('[0,570][320,615]', **{'content-desc': 'Основна навігація'})
        hidden = node('[16,560][304,600]', text='SAVE', clickable='true')
        visible = node('[16,300][304,340]', text='SAVE', clickable='true')
        with patch.object(self.case, 'nodes', side_effect=[[hidden, nav], [visible, nav]]), \
                patch.object(self.case, 'scroll_content') as scroll, \
                patch.object(self.case, 'tap') as tap:
            self.case.find('SAVE', scroll=True)
        scroll.assert_called_once()
        tap.assert_called_once_with(visible)

    def test_keyboard_fallback_taps_only_identified_visible_target(self):
        target = node('[16,300][304,340]', text='CHECK', clickable='true')
        with patch.object(self.case, 'nodes', side_effect=[[]] * 12 + [[target]]), \
                patch.object(self.case, 'scroll_content'), \
                patch.object(self.case, 'tap') as tap:
            self.case.find('CHECK', scroll=True, keyboard=True)
        tap.assert_called_once_with(target)
        self.assertIn(('shell', 'input', 'keyevent', 'KEYCODE_TAB'),
                      [call.args for call in self.adb.call_args_list])
        self.assertNotIn(('shell', 'input', 'keyevent', 'KEYCODE_ENTER'),
                         [call.args for call in self.adb.call_args_list])

    def test_failure_diagnostics_do_not_print_input_values(self):
        import io
        secret_field = node('[16,200][304,240]', text='do-not-log-this-test-value')
        target = node('[16,650][304,700]', text='CHECK result')
        with patch.object(self.case, 'nodes', return_value=[secret_field, target]), \
                patch.object(self.case, 'scroll_content'), \
                patch('sys.stdout', new_callable=io.StringIO) as output:
            with self.assertRaisesRegex(AssertionError, 'UI control not found'):
                self.case.find('CHECK', scroll=True)
        self.assertIn('UI geometry:', output.getvalue())
        self.assertNotIn('do-not-log-this-test-value', output.getvalue())
        self.assertNotIn('CHECK result', output.getvalue())

    def test_enter_selects_all_before_replacing_value(self):
        self.adb.side_effect = lambda *args: (
            b'Physical size: 320x640\n' if args == ('shell', 'wm', 'size') else b'')
        self.case.enter(node('[16,300][304,340]'), '3.9')
        inputs = [call.args for call in self.adb.call_args_list
                  if call.args[:2] == ('shell', 'input')]
        self.assertEqual(inputs[1:4], [
            ('shell', 'input', 'keycombination', 'KEYCODE_CTRL_LEFT', 'KEYCODE_A'),
            ('shell', 'input', 'keyevent', 'KEYCODE_DEL'),
            ('shell', 'input', 'text', '3.9')])
        self.assertNotIn(('shell', 'input', 'keyevent', 'KEYCODE_BACK'), inputs)

    def test_key_field_scrolls_and_reacquires_hidden_editor(self):
        hidden = node('[0,0][0,0]', **{'class': 'android.widget.EditText', 'password': 'true'})
        visible = node('[16,300][304,340]', **{'class': 'android.widget.EditText', 'password': 'true'})
        with patch.object(self.case, 'nodes', side_effect=[[hidden], [visible]]), \
                patch.object(self.case, 'scroll_content') as scroll:
            self.assertIs(self.case.key_field(), visible)
        scroll.assert_called_once_with([hidden])

    def test_key_field_fails_closed_when_never_visible(self):
        hidden = node('[0,0][0,0]', **{'class': 'android.widget.EditText', 'password': 'true'})
        with patch.object(self.case, 'nodes', return_value=[hidden]), \
                patch.object(self.case, 'scroll_content'):
            with self.assertRaisesRegex(AssertionError, 'Visible API key'):
                self.case.key_field()

    def test_select_skips_label_and_scrolls_to_control(self):
        label = node('[16,100][304,120]', text='Провайдер ШІ',
                     **{'class': 'android.widget.TextView'})
        control = node('[16,140][304,180]', **{
            'content-desc': 'Провайдер ШІ', 'class': 'android.view.View'})
        option = node('[16,200][304,240]', text='Groq')
        with patch.object(self.case, 'nodes', side_effect=[[label], [label, control], [option]]), \
                patch.object(self.case, 'scroll_content') as scroll, \
                patch.object(self.case, 'tap') as tap:
            self.case.select_option('Провайдер ШІ', 'Groq')
        scroll.assert_called_once()
        self.assertEqual([call.args[0] for call in tap.call_args_list], [control, option])


if __name__ == '__main__':
    unittest.main(verbosity=2)
