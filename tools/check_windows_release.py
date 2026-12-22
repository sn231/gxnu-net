"""Exercise shipped EXEs with a local mock portal; no campus credentials."""
import argparse
import concurrent.futures
import ctypes
import json
import subprocess
import tempfile
import threading
import time
from ctypes import wintypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import psutil

user32 = ctypes.WinDLL("user32", use_last_error=True)
Callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = [Callback, wintypes.LPARAM]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.IsIconic.argtypes = [wintypes.HWND]
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]


def owned_windows(process):
    try:
        pids = {process.pid} | {child.pid for child in psutil.Process(process.pid).children(recursive=True)}
    except psutil.Error:
        pids = {process.pid}
    result = []

    @Callback
    def inspect(hwnd, _):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in pids:
            title = ctypes.create_unicode_buffer(512)
            user32.GetWindowTextW(hwnd, title, len(title))
            if title.value.startswith("gxnu-net"):
                result.append(hwnd)
        return True

    user32.EnumWindows(inspect, 0)
    return result


def wait_for(predicate, timeout=15):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = predicate()
        if result:
            return result
        time.sleep(0.02)
    raise AssertionError("Timed out waiting for application state")


class Portal(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_GET(self):
        query = parse_qs(urlsplit(self.path).query)
        if urlsplit(self.path).path == "/drcom/login":
            self.server.logins += 1
            body = {"result": 0, "msga": "userid error2"}
        else:
            self.server.checks += 1
            body = {"result": 1 if self.server.online else 0}
        data = (query.get("callback", ["dr1001"])[0] + "(" + json.dumps(body) + " );").encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def check(executable, launches, background=False):
    portal = ThreadingHTTPServer(("127.0.0.1", 0), Portal)
    portal.logins, portal.checks, portal.online = 0, 0, False
    threading.Thread(target=portal.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory(prefix="gxnu-release-test-") as tmp:
        config, log = Path(tmp) / "gxnu-net.ini", Path(tmp) / "probe.log"
        config.write_text("\n".join([
            "[account]", "username=fictional-user", "password=fictional-wrong-password", "isp=0",
            "[network]", f"host=127.0.0.1:{portal.server_port}", "https=false",
            "[daemon]", "interval=5", "timeout=1", "fail_threshold=1", "recheck_delay=3",
            "[log]", f"file={log}", "level=DEBUG", "",
        ]), encoding="utf-8")
        argv = [str(executable.resolve()), "--gui", "--config", str(config)]
        info = subprocess.STARTUPINFO()
        info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        info.wShowWindow = 0
        start = time.perf_counter()
        primary = subprocess.Popen(argv + (["--background"] if background else []),
                                   startupinfo=info, creationflags=subprocess.CREATE_NO_WINDOW)
        duplicates = []
        try:
            windows = wait_for(lambda: owned_windows(primary))
            created = time.perf_counter() - start
            wait_for(lambda: portal.logins == 1)
            def launch_duplicate(_number):
                child = subprocess.Popen(argv, startupinfo=info, creationflags=subprocess.CREATE_NO_WINDOW)
                duplicates.append(child)
                assert child.wait(timeout=25) == 0

            if background:
                assert not user32.IsWindowVisible(windows[0]), "Background mode unexpectedly shows a window"
                launch_duplicate(0)
                try:
                    wait_for(lambda: any(user32.IsWindowVisible(h) for h in owned_windows(primary)), timeout=3)
                except AssertionError:
                    print(json.dumps({'owned_windows':[(int(h),bool(user32.IsWindowVisible(h)))
                                                      for h in owned_windows(primary)],
                                      'activation_logged':log.exists() and '已唤起现有主窗口' in log.read_text(encoding='utf-8')}),flush=True)
                    raise
                windows = owned_windows(primary)
            user32.ShowWindow(windows[0], 6)
            assert user32.IsIconic(windows[0])

            with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
                list(pool.map(launch_duplicate, range(launches)))
            wait_for(lambda: not user32.IsIconic(windows[0]))
            assert primary.poll() is None
            assert len(owned_windows(primary)) == 1
            assert portal.logins == 1, "Duplicate launch or suspended retry submitted another password"
            wait_for(lambda: log.exists() and "已唤起现有主窗口" in log.read_text(encoding="utf-8"))
            assert "fictional-wrong-password" not in log.read_text(encoding="utf-8")
            previous_checks = portal.checks
            portal.online = True  # Simulates successful browser authentication.
            wait_for(lambda: portal.checks > previous_checks, timeout=8)
            assert portal.logins == 1
            result = dict(executable=executable.name, window_created_seconds=round(created, 3),
                          duplicate_launches=launches, remaining_windows=1, login_requests=portal.logins,
                          background_first_activation_visible=background,
                          checks_continue_after_password_error=True, existing_window_restored=True)
            print(json.dumps(result), flush=True)
        finally:
            for child in duplicates:
                if child.poll() is None:
                    child.terminate()
            try:
                children = psutil.Process(primary.pid).children(recursive=True)
            except psutil.Error:
                children = []
            for child in reversed(children):
                try:
                    child.terminate()
                except psutil.Error:
                    pass
            if not children and primary.poll() is None:
                primary.terminate()
            try:
                primary.wait(timeout=20)
            except subprocess.TimeoutExpired:
                primary.terminate()
                primary.wait(timeout=5)
            portal.shutdown()
            portal.server_close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("executable", type=Path)
    parser.add_argument("--launches", type=int, default=100)
    parser.add_argument("--background", action="store_true")
    args = parser.parse_args()
    check(args.executable, args.launches, args.background)
