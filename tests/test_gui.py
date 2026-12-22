"""Fluent GUI 离线冒烟测试（需要 PySide6 + PySide6-Fluent-Widgets）。

没有安装 GUI 依赖时自动跳过，不影响命令行核心测试。
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QApplication
    from gxnu_net import qt_widgets  # noqa: F401
except Exception:  # pragma: no cover - 未安装 GUI 依赖
    QApplication = None  # type: ignore[assignment]


@unittest.skipUnless(QApplication is not None, "需要 PySide6-Essentials")
class GuiSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_window_and_pages(self):
        from gxnu_net.config import Settings, save_config
        from gxnu_net.gui import Controller, MainWindow

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "config.ini")
            save_config(path, Settings(username="", password=""))
            controller = Controller(config_path=path)
            window = MainWindow(controller)
            window.show()
            controller.start()
            self.app.processEvents()
            self.assertEqual(controller.state, "unconfigured")
            self.assertEqual(window.home_page.objectName(), "homePage")
            self.assertEqual(window.account_page.objectName(), "accountPage")
            self.assertEqual(window.settings_page.objectName(), "settingsPage")
            self.assertIn("gxnu-net", window.windowTitle())
            window.close()
            controller.shutdown()

    def test_account_page_saves_and_encrypts(self):
        from gxnu_net.config import Settings, load, save_config
        from gxnu_net.gui import Controller, MainWindow

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "config.ini")
            save_config(path, Settings(username="", password=""))
            controller = Controller(config_path=path)
            window = MainWindow(controller)
            page = window.account_page
            page.username_edit.setText("2099000001")
            page.password_edit.setText("gui%pass.")
            page.isp_combo.setCurrentIndex(2)
            page.host_edit.setText("yc.gxnu.edu.cn")
            page.tls_check.setChecked(True)
            # 不启动真实网络线程，只验证 GUI -> save_config -> Controller 重载。
            with patch.object(Controller, "_start_monitor", lambda self: None):
                page._on_save()
            loaded = load(path)
            self.assertEqual(loaded.username, "2099000001")
            self.assertEqual(loaded.password, "gui%pass.")
            self.assertEqual(loaded.isp, "2")
            self.assertTrue(loaded.tls_verify)
            raw = Path(path).read_text(encoding="utf-8")
            self.assertNotIn("gui%pass.", raw)
            window.close()
            controller.shutdown()

    def test_setup_dialog_uses_qt_widgets(self):
        from gxnu_net.config import Settings
        from gxnu_net.setup_gui import ConfigDialog

        with tempfile.TemporaryDirectory() as tmp:
            dialog = ConfigDialog(
                Settings(username="2099000001", password="oldpass", isp="2"),
                os.path.join(tmp, "config.ini"),
            )
            self.assertEqual(dialog.user_edit.text(), "2099000001")
            self.assertEqual(dialog.pwd_edit.text(), "oldpass")
            self.assertEqual(dialog.isp_combo.currentIndex(), 2)
            self.assertFalse(dialog.saved)
            dialog.close()


if __name__ == "__main__":
    unittest.main()
