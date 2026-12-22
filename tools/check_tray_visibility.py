"""Check the real Windows visibility after a hidden background launch."""
import argparse
import ctypes
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def worker(output):
    os.environ.pop("QT_QPA_PLATFORM", None)
    from ctypes import wintypes
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QMenu
    from gxnu_net.config import Settings, save_config
    from gxnu_net.gui import Controller, MainWindow, apply_theme

    app = QApplication([])
    apply_theme("light")
    config = output.with_suffix(".ini")
    save_config(str(config), Settings())
    controller = Controller(str(config))
    controller.paused = True
    window = MainWindow(controller)
    menu = QMenu()
    show_action = menu.addAction("显示主窗口")
    show_action.triggered.connect(window.show_and_raise)
    native = ctypes.WinDLL("user32", use_last_error=True)
    native.IsWindowVisible.argtypes = [wintypes.HWND]
    native.IsWindowVisible.restype = wintypes.BOOL
    native.IsIconic.argtypes = [wintypes.HWND]
    native.IsIconic.restype = wintypes.BOOL
    results = []

    def record(label):
        results.append(dict(case=label, qt_visible=window.isVisible(),
                            windows_visible=bool(native.IsWindowVisible(int(window.winId()))),
                            minimized=bool(native.IsIconic(int(window.winId())))))

    def first_click():
        show_action.trigger()
        QTimer.singleShot(100, second_click)

    def second_click():
        record("first_tray_click")
        show_action.trigger()
        QTimer.singleShot(100, after_second)

    def after_second():
        record("second_tray_click")
        window.hide()
        show_action.trigger()
        QTimer.singleShot(100, after_hide)

    def after_hide():
        record("hidden_to_tray")
        window.showMinimized()
        show_action.trigger()
        QTimer.singleShot(100, finish)

    def finish():
        record("minimized_restore")
        output.write_text(json.dumps(results), encoding="utf-8")
        controller.shutdown()
        app.quit()

    QTimer.singleShot(0, first_click)
    app.exec()


def run_check():
    with tempfile.TemporaryDirectory(prefix="gxnu-tray-visibility-") as tmp:
        result_file = Path(tmp) / "result.json"
        info = subprocess.STARTUPINFO()
        info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        info.wShowWindow = 0  # Matches a hidden Start-Process / startup launcher.
        pythonw = Path(sys.executable).with_name("pythonw.exe")
        executable = str(pythonw) if pythonw.exists() else sys.executable
        child = subprocess.Popen([executable, __file__, "--worker", str(result_file)],
                                 startupinfo=info, creationflags=subprocess.CREATE_NO_WINDOW,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        try:
            _, error = child.communicate(timeout=20)
        except subprocess.TimeoutExpired:
            child.terminate()
            child.communicate(timeout=5)
            raise
        if child.returncode or not result_file.exists():
            raise RuntimeError(error.decode("utf-8", errors="replace"))
        results = json.loads(result_file.read_text(encoding="utf-8"))
        print(json.dumps(results), flush=True)
        return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", type=Path)
    args = parser.parse_args()
    if args.worker:
        worker(args.worker)
    else:
        run_check()
