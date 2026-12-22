"""配置文件读写（configparser，兼容 Python 3.8+）。"""

from __future__ import annotations

import configparser
import os
import sys
import tempfile
from dataclasses import dataclass, field
from typing import List

from .secure_store import SecureStoreError, protect_text, unprotect_text

# 新版本使用 gxnu-net.ini，避免与用户目录里其他程序的 config.ini 冲突；
# 旧版 config.ini 仍兼容读取（仅当它确实包含 [account] 段时）。
DEFAULT_CONFIG_NAMES = ("gxnu-net.ini", "config.ini", "config.ini.example")

_HEADER = """; gxnu-net 配置 —— 由程序保存
; 本文件可能包含学号，请勿分享或提交到 Git。
; 密码默认使用 Windows DPAPI 加密保存（password_dpapi），明文 password 留空。
"""


@dataclass
class Settings:
    """运行配置。"""

    username: str = ""
    password: str = ""
    isp: str = "0"
    host: str = "yc.gxnu.edu.cn"
    https: bool = True
    tls_verify: bool = True
    ca_file: str = ""
    probe_urls: List[str] = field(default_factory=list)
    interval: int = 30
    timeout: float = 8.0
    fail_threshold: int = 2
    recheck_delay: int = 10
    log_file: str = "gxnu-net.log"
    log_level: str = "INFO"
    max_bytes: int = 1024 * 1024
    backup_count: int = 3
    theme: str = "auto"
    config_path: str = ""
    credential_error: str = ""

    @property
    def base_url(self) -> str:
        return f"{'https' if self.https else 'http'}://{self.host}"

    @property
    def state_path(self) -> str:
        """限流状态文件路径（与配置文件同目录，不含任何凭据）。"""
        if not self.config_path:
            return ""
        return os.path.join(os.path.dirname(os.path.abspath(self.config_path)), ".gxnu-net.state")


def _looks_like_config(path: str) -> bool:
    """快速判断一个 .ini 是否像 gxnu-net 的配置。

    不能只看文件名：exe 被放在任意目录时，同目录可能恰好有别的程序的
    config.ini（例如带 [FirewallTrust] 的文件）。缺少 [account] 段就跳过。
    """
    try:
        with open(path, "r", encoding="utf-8-sig", errors="replace") as fh:
            text = fh.read(65536)
    except OSError:
        return False
    return any(line.strip() == "[account]" for line in text.splitlines())


def find_config(explicit: str | None = None, search_dirs: List[str] | None = None) -> str | None:
    """定位配置文件。优先显式路径，其次脚本目录 / 上级目录 / 可执行文件旁。"""
    if explicit:
        return explicit if os.path.isfile(explicit) else None

    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    dirs = list(search_dirs) if search_dirs is not None else [os.getcwd(), here, os.path.dirname(here)]

    # PyInstaller 打包后：优先读 exe 所在目录（用户会把 config.ini 放旁边）
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(sys.executable)
        dirs.insert(0, exe_dir)
        # Embedded templates are defaults, never a persistent configuration.
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            temporary = os.path.normcase(os.path.abspath(meipass))
            dirs = [d for d in dirs if not os.path.normcase(os.path.abspath(d)).startswith(temporary + os.sep)
                    and os.path.normcase(os.path.abspath(d)) != temporary]

    for d in dirs:
        for name in DEFAULT_CONFIG_NAMES:
            path = os.path.join(d, name)
            if os.path.isfile(path) and _looks_like_config(path):
                return path
    return None


def user_config_path() -> str:
    """返回"应该写入"的配置文件路径。

    打包后必须放在 exe 旁边，否则用户找不到，且每次重启可能会丢。
    """
    if getattr(sys, "frozen", False):
        return os.path.join(os.path.dirname(sys.executable), "gxnu-net.ini")
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(here, "gxnu-net.ini")


def load(path: str | None = None) -> Settings:
    """加载配置。文件缺失时返回默认配置（仍能用于 --check 这类只读操作）。"""
    resolved = find_config(path)
    st = Settings()

    if not resolved:
        st.log_file = os.path.join(os.path.dirname(user_config_path()), st.log_file)
        return st

    cp = configparser.ConfigParser(interpolation=None)
    # 保留键名大小写（DDDDD/upass 这类字段需要，虽然本脚本不直接用）
    cp.optionxform = str  # type: ignore[assignment]
    try:
        # utf-8-sig 同时兼容无 BOM 的 UTF-8 与 Windows 记事本/PowerShell 写出的 BOM。
        cp.read(resolved, encoding="utf-8-sig")
    except configparser.Error as exc:
        raise ValueError(f"配置文件 {resolved} 解析失败：{exc}") from exc

    def get(section: str, key: str, fallback: str = "") -> str:
        return cp.get(section, key, fallback=fallback).strip()

    if cp.has_section("account"):
        st.username = get("account", "username")
        st.password = get("account", "password")
        st.isp = get("account", "isp", "0") or "0"
        token = get("account", "password_dpapi")
        if not st.password and token:
            try:
                st.password = unprotect_text(token)
            except SecureStoreError as exc:
                st.credential_error = str(exc)

    if cp.has_section("network"):
        st.host = get("network", "host", st.host) or st.host
        st.https = get("network", "https", "true").lower() in ("1", "true", "yes", "on")
        st.tls_verify = get("network", "tls_verify", "true").lower() in ("1", "true", "yes", "on")
        st.ca_file = get("network", "ca_file")
        if st.ca_file and not os.path.isabs(st.ca_file):
            st.ca_file = os.path.join(os.path.dirname(os.path.abspath(resolved)), st.ca_file)
        raw = get("network", "probe_urls")
        st.probe_urls = [u.strip() for u in raw.split(",") if u.strip()]

    if cp.has_section("daemon"):
        st.interval = _as_int(get("daemon", "interval"), st.interval, minimum=5)
        st.timeout = _as_float(get("daemon", "timeout"), st.timeout, minimum=1.0)
        st.fail_threshold = _as_int(get("daemon", "fail_threshold"), st.fail_threshold, minimum=1)
        st.recheck_delay = _as_int(get("daemon", "recheck_delay"), st.recheck_delay, minimum=3)

    if cp.has_section("log"):
        st.log_file = get("log", "file", st.log_file)
        st.log_level = get("log", "level", st.log_level).upper()
        st.max_bytes = _as_int(get("log", "max_bytes"), st.max_bytes, minimum=1024)
        st.backup_count = _as_int(get("log", "backup_count"), st.backup_count, minimum=0)

    if cp.has_section("ui"):
        theme = get("ui", "theme", st.theme).lower()
        if theme in ("auto", "light", "dark"):
            st.theme = theme

    st.config_path = resolved if not resolved.lower().endswith(".example") else ""
    # Keep logs next to the persistent config rather than the launcher's cwd.
    if st.log_file and not os.path.isabs(st.log_file):
        directory = os.path.dirname(os.path.abspath(st.config_path or user_config_path()))
        st.log_file = os.path.join(directory, st.log_file)
    return st


def save_config(path: str, st: Settings, protect_password: bool = True) -> bool:
    """把设置写回配置文件（原子替换）。

    返回 True 表示密码已用 Windows DPAPI 加密保存；False 表示只能明文保存
    （非 Windows 平台，或 DPAPI 不可用）。明文密码不会写入日志。
    """
    cp = configparser.ConfigParser(interpolation=None)
    cp.optionxform = str  # type: ignore[assignment]
    cp["account"] = {}
    cp["network"] = {}
    cp["daemon"] = {}
    cp["log"] = {}

    encrypted = False
    token = ""
    if protect_password and st.password:
        try:
            token = protect_text(st.password)
            encrypted = True
        except SecureStoreError:
            token = ""

    cp["account"]["username"] = st.username
    cp["account"]["password"] = "" if encrypted else st.password
    if encrypted:
        cp["account"]["password_dpapi"] = token
    else:
        # 不要把旧的密文留在配置里，否则清空密码后会解密出旧密码。
        cp["account"]["password_dpapi"] = ""
    cp["account"]["isp"] = st.isp

    cp["network"]["host"] = st.host
    cp["network"]["https"] = "true" if st.https else "false"
    cp["network"]["tls_verify"] = "true" if st.tls_verify else "false"
    cp["network"]["ca_file"] = st.ca_file
    cp["network"]["probe_urls"] = ",".join(st.probe_urls)

    cp["daemon"]["interval"] = str(st.interval)
    cp["daemon"]["timeout"] = str(st.timeout)
    cp["daemon"]["fail_threshold"] = str(st.fail_threshold)
    cp["daemon"]["recheck_delay"] = str(st.recheck_delay)

    cp["log"]["file"] = st.log_file
    cp["log"]["level"] = st.log_level
    cp["log"]["max_bytes"] = str(st.max_bytes)
    cp["log"]["backup_count"] = str(st.backup_count)

    cp["ui"] = {"theme": st.theme if st.theme in ("auto", "light", "dark") else "auto"}

    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".gxnu-config-", suffix=".tmp", dir=directory, text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(_HEADER)
            cp.write(fh)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise

    st.config_path = os.path.abspath(path)
    return encrypted


def _as_int(raw: str, fallback: int, minimum: int = 0) -> int:
    try:
        val = int(str(raw).strip())
    except (TypeError, ValueError):
        return fallback
    return max(val, minimum)


def _as_float(raw: str, fallback: float, minimum: float = 0.0) -> float:
    try:
        val = float(str(raw).strip())
    except (TypeError, ValueError):
        return fallback
    return max(val, minimum)


def is_placeholder(st: Settings) -> bool:
    """判断配置是否仍是未填写的模板。"""
    return (not st.username) or st.username in ("你的学号", "your_id") or (
        (not st.password) or st.password in ("你的密码", "your_password")
    )
