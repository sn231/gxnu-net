"""Regression coverage for the v1.2.2 failures, using no real authentication."""
import os
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from gxnu_net.config import Settings, find_config, load, save_config
from gxnu_net.drcom import DrcomClient, LoginResult
from gxnu_net.ratelimit import RateLimiter
from gxnu_net.watchdog import Watchdog, probe_http


class AuthenticationTests(unittest.TestCase):
    def make_watchdog(self, message):
        client = Mock(host="gateway.example", timeout=1)
        client.login.return_value = LoginResult(False, "fail", message, {"result": 0, "msga": message})
        return Watchdog(client, "fictional-user", "fictional-password")

    def test_password_error_suspends_automatic_retries_without_five_minute_penalty(self):
        wd = self.make_watchdog("userid error2")
        first = wd.try_login()
        self.assertEqual(first.status, "credentials_required")
        self.assertEqual(wd.limiter.cooldown_remaining(), 0)
        self.assertLessEqual(wd.limiter.wait_time(), 30)
        self.assertEqual(wd.try_login().status, "credentials_required")
        self.assertEqual(wd.client.login.call_count, 1)
        wd.password = "corrected-fictional-password"
        wd.limiter.reset_local()
        wd.client.login.return_value = LoginResult(True, "ok", "success", {"result": 1})
        wd.limiter.suspend_credentials()
        self.assertTrue(wd.try_login(manual=True).ok)
        self.assertFalse(wd.limiter.credential_error)

    def test_server_duration_is_parsed_and_survives_password_change(self):
        wd = self.make_watchdog("user lock ... 120 s")
        self.assertEqual(wd.try_login().status, "server_limited")
        self.assertGreater(wd.limiter.cooldown_remaining(), 118)
        self.assertLessEqual(wd.limiter.cooldown_remaining(), 120)
        wd.limiter.reset_local()
        self.assertEqual(wd.try_login(manual=True).status, "rate_limited")
        self.assertEqual(wd.client.login.call_count, 1)

    def test_unrelated_lock_word_is_not_reported_as_server_lock(self):
        wd = self.make_watchdog("clock synchronization failed")
        self.assertEqual(wd.try_login().status, "fail")
        self.assertEqual(wd.limiter.cooldown_remaining(), 0)

    def test_unknown_gateway_does_not_trigger_login(self):
        wd = self.make_watchdog("unused")
        wd.client.is_online.return_value = None
        outcome = wd.check_and_recover()
        self.assertIsNone(outcome.online)
        self.assertFalse(outcome.login_attempted)
        wd.client.login.assert_not_called()

    def test_invalid_json_does_not_fabricate_offline_state(self):
        client = DrcomClient()
        data = client._parse_jsonp("<html>not a gateway response</html>")
        self.assertNotIn("result", data)
        with patch.object(client, "_get", return_value=data):
            self.assertIsNone(client.is_online())
            self.assertEqual(client.login("fake", "fake").status, "error")

    def test_daemon_reports_unknown_without_offline_or_login(self):
        wd = self.make_watchdog("unused")
        wd.client.is_online.return_value = None
        wd.log = Mock()
        with patch.object(wd, "_sleep", side_effect=lambda _: wd.stop()):
            wd.run_forever()
        wd.client.login.assert_not_called()
        self.assertIn("待确认", str(wd.log.warning.call_args))
        self.assertNotIn("检测到离线", str(wd.log.warning.call_args))

    def test_captive_portal_redirect_is_not_external_connectivity(self):
        opener = Mock()
        response = opener.open.return_value.__enter__ = Mock()
        response.return_value.status = 200
        response.return_value.geturl.return_value = "https://gateway.example/login"
        opener.open.return_value.__exit__ = Mock(return_value=False)
        with patch("urllib.request.build_opener", return_value=opener):
            self.assertFalse(probe_http(["https://outside.example/"]))
            response.return_value.geturl.return_value = "https://outside.example/"
            self.assertTrue(probe_http(["https://outside.example/"]))

    def test_state_is_bound_to_gateway_and_account(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / ".gxnu-net.state")
            first = RateLimiter(state_path=path, scope="account-a")
            first.penalize(120, kind="server")
            self.assertGreater(RateLimiter(state_path=path, scope="account-a").wait_time(), 100)
            self.assertEqual(RateLimiter(state_path=path, scope="account-b").wait_time(), 0)


class ConfigurationTests(unittest.TestCase):
    def test_embedded_template_is_not_selected_as_persistent_config(self):
        from gxnu_net import config
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "app"
            bundle = Path(tmp) / "_MEI123"
            exe.mkdir()
            bundle.mkdir()
            (bundle / "config.ini.example").write_text("[account]\nusername=your_id\n", encoding="utf-8")
            with patch.object(sys, "frozen", True, create=True), \
                 patch.object(sys, "executable", str(exe / "gxnu-net.exe")), \
                 patch.object(sys, "_MEIPASS", str(bundle), create=True):
                self.assertIsNone(find_config(search_dirs=[str(bundle)]))
                self.assertEqual(config.user_config_path(), str(exe / "gxnu-net.ini"))


try:
    from PySide6.QtWidgets import QApplication
    from gxnu_net.gui import Controller, MainWindow
except ImportError:
    QApplication = None


@unittest.skipUnless(QApplication, "needs Qt Widgets")
class ControllerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = str(Path(self.tmp.name) / "gxnu-net.ini")
        save_config(self.path, Settings(username="fake-user", password="wrong-password"))
        self.controller = Controller(self.path)
        self.controller.paused = True

    def tearDown(self):
        self.controller.shutdown()
        self.tmp.cleanup()

    def test_saving_corrected_password_clears_only_local_pause_and_survives_reload(self):
        wd = self.controller._watchdog
        wd.limiter.suspend_credentials()
        wd.limiter.penalize(300)
        self.controller.save_settings(replace(self.controller.settings, password="corrected-password"))
        self.assertFalse(self.controller._watchdog.limiter.credential_error)
        self.assertEqual(self.controller._watchdog.limiter.wait_time(), 0)
        self.assertEqual(load(self.path).password, "corrected-password")
        self.assertNotIn("corrected-password", Path(self.path).read_text(encoding="utf-8"))

    def test_manual_reconnect_observes_browser_login_even_during_cooldown(self):
        wd = self.controller._watchdog
        wd.limiter.penalize(120, kind="server")
        wd.client = Mock()
        wd.client.is_online.return_value = True
        self.controller._run_manual = lambda fn, label: fn()
        self.controller.reconnect()
        self.assertEqual(self.controller.state, "online")
        wd.client.login.assert_not_called()

    def test_template_save_target_is_persistent(self):
        from gxnu_net import gui
        self.controller.settings.config_path = str(Path(self.tmp.name) / "_MEI" / "config.ini.example")
        with patch.object(gui, "user_config_path", return_value=self.path):
            self.assertEqual(self.controller.config_target, self.path)

    def test_window_creation_never_starts_network(self):
        with patch.object(Watchdog, "check_and_recover") as request:
            window = MainWindow(self.controller)
            self.assertIsNone(window._account_host.page)
            self.assertIsNone(window._settings_host.page)
            window.show()
            self.app.processEvents()
            request.assert_not_called()
            window.switchTo(window.account_page)
            self.assertIsNotNone(window._account_host.page)
            self.assertIsNone(window._settings_host.page)
            window.close()

    def test_small_window_does_not_compress_information_labels(self):
        from PySide6.QtGui import QFont
        from PySide6.QtWidgets import QLabel, QScrollArea
        window = MainWindow(self.controller)
        window.resize(880, 640)
        for label in window.home_page.findChildren(QLabel):
            font = QFont(label.font())
            font.setPointSizeF(font.pointSizeF() * 1.5)
            label.setFont(font)
        window.show()
        self.app.processEvents()
        page = window.home_page
        scroll = page.findChild(QScrollArea)
        self.assertIsNotNone(scroll)
        self.assertGreater(scroll.verticalScrollBar().maximum(), 0)
        for value in page.info_labels.values():
            with self.subTest(text=value.text()):
                self.assertGreaterEqual(value.height(), value.fontMetrics().height())
                field = value.parentWidget()
                labels = field.findChildren(QLabel)
                self.assertEqual(len(labels), 2)
                self.assertLess(labels[0].geometry().bottom(), labels[1].geometry().top())
        window.close()

    def test_window_application_and_tray_icons_use_the_same_state_color(self):
        from PySide6.QtWidgets import QSystemTrayIcon
        window = MainWindow(self.controller)
        tray = QSystemTrayIcon()
        window.set_tray(tray)
        for state, color in (("online", "#2ecc71"), ("offline", "#e74c3c"),
                             ("unknown", "#95a5a6"), ("paused", "#f39c12")):
            with self.subTest(state=state):
                self.controller._emit(state, "simulated state")
                for icon in (window.windowIcon(), self.app.windowIcon(), tray.icon()):
                    self.assertEqual(icon.pixmap(64, 64).toImage().pixelColor(12, 32).name(), color)
        window.set_tray(None)
        window.close()

    def test_current_run_logs_do_not_display_previous_countdown(self):
        self.controller.shutdown()
        log_path = Path(self.tmp.name) / "gxnu-net.log"
        history = "2026-12-22 17:43:45 WARNING 触发保护，182 秒后才允许再次登录\n"
        log_path.write_text(history, encoding="utf-8")
        self.controller = Controller(self.path)
        window = MainWindow(self.controller)
        window.home_page.refresh_log()
        self.assertNotIn("182 秒", window.home_page.log_view.toPlainText())
        self.assertIn("本次运行开始", window.home_page.log_view.toPlainText())
        self.controller.log.warning("本次测试告警")
        window.home_page.refresh_log()
        self.assertIn("本次测试告警", window.home_page.log_view.toPlainText())
        self.assertIn(history, log_path.read_text(encoding="utf-8"))
        window.close()


class InstanceTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows activation event")
    def test_activation_request_survives_until_window_polls(self):
        from gxnu_net import single_instance
        import uuid
        identity = uuid.uuid4().hex
        acquire = single_instance.acquire
        with patch.object(single_instance, "acquire", side_effect=lambda: acquire("GxnuNetTest_" + identity)), \
             patch.object(single_instance, "_EVENT_NAME", "GxnuNetActivateTest_" + identity):
            self.assertTrue(single_instance.begin())
            try:
                self.assertTrue(single_instance.request_activation())
                self.assertTrue(single_instance.pending_activation())
                self.assertFalse(single_instance.pending_activation())
            finally:
                single_instance.end()


if __name__ == "__main__":
    unittest.main()
