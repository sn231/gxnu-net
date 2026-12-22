"""v1.1.0 升级项回归测试（全部离线，不访问校园网）。"""

from __future__ import annotations

import configparser
import os
import ssl
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gxnu_net import autostart, single_instance
from gxnu_net.config import Settings, find_config, load, save_config, user_config_path
from gxnu_net.drcom import DrcomClient, LoginResult
from gxnu_net.ratelimit import RateLimiter
from gxnu_net.secure_store import SecureStoreError, available, protect_text, unprotect_text
from gxnu_net.watchdog import Watchdog


class SecureStoreTests(unittest.TestCase):
    @unittest.skipUnless(available(), "需要 Windows DPAPI")
    def test_dpapi_roundtrip_and_tamper(self):
        secret = "p@ss word! 校园网%."
        token = protect_text(secret)
        self.assertNotIn(secret, token)
        self.assertEqual(unprotect_text(token), secret)
        with self.assertRaises(SecureStoreError):
            unprotect_text("not-base64!!")
        with self.assertRaises(SecureStoreError):
            unprotect_text(token[:-4] + "AAAA")


class ConfigTests(unittest.TestCase):
    def test_save_encrypts_and_roundtrips(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "config.ini")
            st = Settings(
                username="2099000001",
                password="p@ss;word#%.",
                isp="2",
                host="yc.gxnu.edu.cn",
                tls_verify=False,
                probe_urls=["https://www.baidu.com", "https://www.qq.com"],
                interval=45,
                recheck_delay=12,
                fail_threshold=3,
            )
            encrypted = save_config(path, st)
            raw = Path(path).read_text(encoding="utf-8")
            self.assertEqual(encrypted, sys.platform == "win32")
            if encrypted:
                self.assertNotIn("p@ss;word#%.", raw)
                self.assertIn("password_dpapi", raw)
            loaded = load(path)
            self.assertEqual(loaded.password, st.password)
            self.assertEqual(loaded.username, st.username)
            self.assertEqual(loaded.isp, "2")
            self.assertFalse(loaded.tls_verify)
            self.assertEqual(loaded.probe_urls, st.probe_urls)
            self.assertEqual(loaded.interval, 45)
            self.assertEqual(loaded.recheck_delay, 12)
            self.assertEqual(loaded.fail_threshold, 3)
            self.assertTrue(loaded.config_path.endswith("config.ini"))
            self.assertTrue(loaded.state_path.endswith(".gxnu-net.state"))

    def test_old_plaintext_config_still_loads(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "config.ini")
            Path(path).write_text(
                "[account]\nusername = 2099000001\npassword = oldpass\nisp = 1\n"
                "[network]\nhost = yc.gxnu.edu.cn\nhttps = true\n"
                "probe_urls = https://www.baidu.com\n",
                encoding="utf-8",
            )
            st = load(path)
            self.assertEqual(st.password, "oldpass")
            self.assertEqual(st.isp, "1")
            # 旧配置没有 tls_verify 字段时默认开启证书校验。
            self.assertTrue(st.tls_verify)
            self.assertEqual(st.credential_error, "")

    def test_utf8_bom_config_loads(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "config.ini")
            Path(path).write_text(
                "[account]\nusername = 2099000001\npassword = oldpass\nisp = 0\n",
                encoding="utf-8-sig",
            )
            st = load(path)
            self.assertEqual(st.username, "2099000001")
            self.assertEqual(st.password, "oldpass")

    def test_clearing_password_removes_old_dpapi_token(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "config.ini")
            st = Settings(username="u", password="secret")
            save_config(path, st)
            st.password = ""
            save_config(path, st)
            self.assertEqual(load(path).password, "")
            cp = configparser.ConfigParser(interpolation=None)
            cp.read(path, encoding="utf-8")
            self.assertEqual(cp.get("account", "password_dpapi", fallback="").strip(), "")
            self.assertEqual(cp.get("account", "password", fallback="").strip(), "")


class RateLimiterTests(unittest.TestCase):
    def test_penalize_is_exact_cooldown_not_added_to_min_interval(self):
        rl = RateLimiter(min_interval=30, max_attempts=3, window=300)
        rl.acquire()
        rl.penalize(60)
        remaining = rl.wait_time()
        self.assertGreater(remaining, 58)
        self.assertLessEqual(remaining, 60.5)

    def test_persistence_keeps_cooldown_across_instances(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = os.path.join(tmp, ".state")
            rl = RateLimiter(min_interval=30, state_path=state)
            rl.acquire()
            rl.penalize(120)
            restarted = RateLimiter(min_interval=30, state_path=state)
            self.assertGreater(restarted.wait_time(), 100)
            self.assertGreater(restarted.cooldown_remaining(), 100)

    def test_window_limit_and_state_file_has_no_secret(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = os.path.join(tmp, ".state")
            rl = RateLimiter(min_interval=0, max_attempts=2, window=60, state_path=state)
            self.assertTrue(rl.acquire())
            self.assertTrue(rl.acquire())
            self.assertFalse(rl.acquire())
            self.assertGreater(rl.wait_time(), 0)
            text = Path(state).read_text(encoding="utf-8")
            self.assertNotIn("password", text)
            self.assertIn("history", text)


class ConfigCollisionTests(unittest.TestCase):
    def test_unrelated_config_ini_is_skipped(self):
        """exe 同目录若恰好有别的程序的 config.ini，不应读取或覆盖它。"""
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "config.ini").write_text(
                "[FirewallTrust]\n18=first\n18=duplicate\n",
                encoding="utf-8",
            )
            self.assertIsNone(find_config(search_dirs=[tmp]))

    def test_legacy_valid_config_still_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            legacy = Path(tmp, "config.ini")
            legacy.write_text("[account]\nusername = 2099000001\npassword = oldpass\n", encoding="utf-8")
            self.assertEqual(find_config(search_dirs=[tmp]), str(legacy))

    def test_new_config_name_has_priority(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "config.ini").write_text("[account]\nusername = old\n", encoding="utf-8")
            new = Path(tmp, "gxnu-net.ini")
            new.write_text("[account]\nusername = new\n", encoding="utf-8")
            self.assertEqual(find_config(search_dirs=[tmp]), str(new))

    def test_default_save_name_is_unique(self):
        self.assertTrue(user_config_path().endswith("gxnu-net.ini"))


class FakeClient:
    timeout = 1.0

    def __init__(self, online=False, login_ok=True):
        self.online = online
        self.login_ok = login_ok
        self.logins = 0

    def is_online(self, username=""):
        return self.online

    def login(self, username, password, isp="0"):
        self.logins += 1
        return LoginResult(self.login_ok, "ok" if self.login_ok else "fail", "ok" if self.login_ok else "bad")


class WatchdogTests(unittest.TestCase):
    def test_threshold_then_login_is_shared_by_tray_and_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = FakeClient(online=False, login_ok=True)
            wd = Watchdog(
                client=client, username="u", password="p",
                fail_threshold=2, state_path=os.path.join(tmp, ".state"),
            )
            first = wd.check_and_recover()
            self.assertFalse(first.online)
            self.assertFalse(first.login_attempted)
            self.assertEqual(first.miss_count, 1)
            second = wd.check_and_recover()
            self.assertTrue(second.online)
            self.assertTrue(second.login_attempted)
            self.assertEqual(second.miss_count, 0)
            self.assertEqual(client.logins, 1)

    def test_rate_limit_result_is_surfaced(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = FakeClient(online=False, login_ok=False)
            wd = Watchdog(
                client=client, username="u", password="p",
                fail_threshold=1, state_path=os.path.join(tmp, ".state"),
            )
            first = wd.check_and_recover()
            self.assertTrue(first.login_attempted)
            self.assertEqual(first.result.status, "fail")
            second = wd.check_and_recover()
            self.assertEqual(second.result.status, "rate_limited")
            self.assertEqual(client.logins, 1)


class DrcomTests(unittest.TestCase):
    def test_tls_verify_is_on_by_default(self):
        client = DrcomClient()
        self.assertTrue(client.tls_verify)
        self.assertEqual(client._ssl_ctx.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(client._ssl_ctx.check_hostname)

    def test_tls_can_be_explicitly_disabled(self):
        client = DrcomClient(tls_verify=False)
        self.assertFalse(client.tls_verify)
        self.assertEqual(client._ssl_ctx.verify_mode, ssl.CERT_NONE)

    def test_bad_ca_file_is_reported(self):
        with self.assertRaises(ValueError):
            DrcomClient(ca_file="definitely-not-a-real-ca-file.pem")

    def test_redact_removes_plain_and_encoded_password(self):
        text = "failed upass=p%40ss%21&DDDDD=2099 url=https://x/drcom/login?upass=p%40ss%21"
        cleaned = DrcomClient._redact(text, "p@ss!")
        self.assertNotIn("p%40ss%21", cleaned)
        self.assertNotIn("p@ss!", cleaned)
        self.assertIn("upass=***", cleaned)
        self.assertIn("DDDDD=2099", cleaned)


class SingleInstanceTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows named mutex")
    def test_named_mutex_is_released(self):
        name = "Local\\GxnuNetTest_" + uuid.uuid4().hex
        first = single_instance.acquire(name)
        self.assertIsNotNone(first)
        try:
            self.assertIsNone(single_instance.acquire(name))
        finally:
            single_instance.release(first)
        again = single_instance.acquire(name)
        self.assertIsNotNone(again)
        single_instance.release(again)


class AutostartTests(unittest.TestCase):
    def test_frozen_exe_uses_executable_path(self):
        with patch.object(autostart.sys, "frozen", True, create=True), patch.object(
            autostart.sys, "executable", r"C:\Apps\gxnu-net.exe"
        ):
            self.assertEqual(autostart._command(), r'"C:\Apps\gxnu-net.exe" --gui --background')

    def test_source_mode_uses_pythonw_and_script(self):
        with tempfile.TemporaryDirectory() as tmp:
            pythonw = os.path.join(tmp, "pythonw.exe")
            Path(pythonw).write_bytes(b"")
            with patch.object(autostart.sys, "executable", os.path.join(tmp, "python.exe")), patch.object(
                autostart, "__file__", os.path.join(tmp, "gxnu_net", "autostart.py")
            ), patch.object(autostart.sys, "frozen", False, create=True):
                # __file__ 的目录结构是 tmp/gxnu_net/autostart.py -> 项目根是 tmp
                Path(tmp, "tray.pyw").write_text("", encoding="utf-8")
                self.assertEqual(autostart._command(), f'"{pythonw}" "{os.path.join(tmp, "tray.pyw")}"')


if __name__ == "__main__":
    unittest.main()
