"""The tray action must restore the HWND, not just Qt's visibility flag."""
import sys
import unittest
from tools.check_tray_visibility import run_check


class TrayActivationTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows native window visibility")
    def test_first_background_tray_action_and_subsequent_restores(self):
        results = run_check()
        self.assertEqual(len(results), 4)
        for result in results:
            with self.subTest(case=result["case"]):
                self.assertTrue(result["qt_visible"])
                self.assertTrue(result["windows_visible"])
                self.assertFalse(result["minimized"])
