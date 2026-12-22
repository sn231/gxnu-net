"""Render documentation with an empty account and no network monitor."""
import os
import sys
import tempfile
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from gxnu_net.config import Settings, save_config
from gxnu_net.gui import Controller, MainWindow, apply_theme

app = QApplication([])
with tempfile.TemporaryDirectory() as tmp:
    config = str(Path(tmp) / "gxnu-net.ini")
    save_config(config, Settings(theme="light"))
    controller = Controller(config)
    apply_theme("light")
    window = MainWindow(controller)
    window.show()
    controller._emit("unconfigured", "请在账号页填写校园网账号")
    for name, page in (("home", window.home_page), ("account", window.account_page),
                       ("settings", window.settings_page)):
        window.switchTo(page)
        QTest.qWait(350)
        window.grab().save(str(ROOT / "docs" / "images" / f"gui-{name}.png"))
    window.switchTo(window.home_page)
    window.resize(880, 640)
    QTest.qWait(350)
    window.grab().save(str(ROOT / "docs" / "images" / "gui-home-compact.png"))
    window.close()
    controller.shutdown()
