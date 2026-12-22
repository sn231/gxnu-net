"""gxnu-net 的 PySide6 + Fluent Widgets 界面。

包含三页 Fluent Design 主窗口、系统托盘与后台守护线程。
界面只负责展示与交互，检测/重连/限流仍复用 ``Watchdog`` 与 ``DrcomClient``。
"""

from __future__ import annotations

import os
import sys
import threading
import time
import webbrowser
from dataclasses import replace
from typing import Optional

from PySide6.QtCore import Qt, QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QLayout,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QSizePolicy,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from .qt_widgets import (
    BodyLabel,
    CaptionLabel,
    CheckBox,
    ComboBox,
    FluentIcon as FIF,
    FluentWindow,
    InfoBar,
    InfoBarPosition,
    LineEdit,
    NavigationItemPosition,
    PrimaryPushButton,
    PushButton,
    SimpleCardWidget,
    SmoothScrollArea,
    SpinBox,
    SubtitleLabel,
    Theme,
    TitleLabel,
    setTheme,
    setThemeColor,
    isDarkTheme,
    configure_application_font,
)

from .config import Settings, is_placeholder, load, save_config, user_config_path
from .drcom import ISP_CHOICES, DrcomClient
from .logging_setup import setup as setup_logging
from .watchdog import Watchdog

APP_TITLE = "gxnu-net · 校园网守护"


def apply_theme(theme: str) -> None:
    mapping = {"light": Theme.LIGHT, "dark": Theme.DARK, "auto": Theme.AUTO}
    try:
        setTheme(mapping.get(theme, Theme.AUTO))
        setThemeColor("#0078d4")
        configure_application_font()
    except Exception:
        pass


def _toast(parent, title: str, content: str, kind: str = "success") -> None:
    """显示 Fluent 通知条；失败时退化为普通对话框。"""
    try:
        fn = getattr(InfoBar, kind)
        fn(title, content, duration=3000, position=InfoBarPosition.TOP_RIGHT, parent=parent)
    except Exception:
        if kind == "error":
            QMessageBox.critical(parent, title, content)
        else:
            QMessageBox.information(parent, title, content)


def _section(title: str, parent=None) -> SimpleCardWidget:
    card = SimpleCardWidget(parent)
    card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    card._layout = QVBoxLayout(card)
    card._layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
    card._layout.setContentsMargins(22, 18, 22, 18)
    card._layout.setSpacing(12)
    card._layout.addWidget(SubtitleLabel(title, card))
    return card


def _scroll_page(page: QWidget) -> QVBoxLayout:
    """给页面套一层纵向滚动区域，返回内容布局。"""
    outer = QVBoxLayout(page)
    outer.setContentsMargins(0, 0, 0, 0)
    scroll = SmoothScrollArea(page)
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")
    content = QWidget()
    content.setObjectName(page.objectName() + "Content")
    content.setStyleSheet("background: transparent;")
    layout = QVBoxLayout(content)
    layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
    layout.setContentsMargins(30, 24, 30, 24)
    layout.setSpacing(14)
    scroll.setWidget(content)
    outer.addWidget(scroll)
    return layout


class Controller(QObject):
    """界面与后台网络逻辑之间的桥。"""

    statusChanged = Signal(str, str)  # state, message
    busyChanged = Signal(bool)
    pausedChanged = Signal(bool)
    configChanged = Signal()

    def __init__(self, config_path: Optional[str] = None) -> None:
        super().__init__()
        self.config_path = config_path
        self.settings = load(config_path)
        self.session_started_at = time.strftime("%H:%M:%S")
        self.session_log_path = os.path.abspath(self.settings.log_file or "gxnu-net.log")
        try:
            self.session_log_offset = os.path.getsize(self.session_log_path)
        except OSError:
            self.session_log_offset = 0
        self.log = setup_logging(
            level=self.settings.log_level,
            log_file=self.settings.log_file,
            max_bytes=self.settings.max_bytes,
            backup_count=self.settings.backup_count,
            quiet=True,
        )
        from . import __version__
        self.log.info("本次运行开始 · gxnu-net %s", __version__)
        self._client: Optional[DrcomClient] = None
        self._watchdog: Optional[Watchdog] = None
        self._runtime_error = ""
        self._thread: Optional[threading.Thread] = None
        self._stop_event: Optional[threading.Event] = None
        self._net_lock = threading.Lock()
        self._generation = 0
        self._busy = False
        self.paused = False
        self.state = "unknown"
        self.message = "正在启动…"
        self._build_runtime()
        if self.settings.credential_error:
            self._runtime_error = self.settings.credential_error

    # ------------------------------------------------------------------ #
    def _build_runtime(self) -> None:
        try:
            client, watchdog = self._make_runtime(self.settings)
        except Exception as exc:
            self._runtime_error = str(exc)
            self.log.error("初始化认证客户端失败：%s", exc)
            return
        self._client = client
        self._watchdog = watchdog
        self._runtime_error = ""

    def _make_runtime(self, st: Settings):
        client = DrcomClient(
            host=st.host,
            use_https=st.https,
            timeout=st.timeout,
            tls_verify=st.tls_verify,
            ca_file=st.ca_file,
        )
        watchdog = Watchdog(
            client=client,
            username=st.username,
            password=st.password,
            isp=st.isp,
            interval=st.interval,
            fail_threshold=st.fail_threshold,
            recheck_delay=st.recheck_delay,
            probe_urls=st.probe_urls,
            logger=self.log,
            state_path=st.state_path,
        )
        return client, watchdog

    @property
    def configured(self) -> bool:
        return (
            not is_placeholder(self.settings)
            and bool(self.settings.username and self.settings.password)
            and self._watchdog is not None
            and self._client is not None
        )

    @property
    def log_path(self) -> str:
        return os.path.abspath(self.settings.log_file or "gxnu-net.log")

    @property
    def config_target(self) -> str:
        path = self.settings.config_path or self.config_path or ""
        if not path:
            path = user_config_path()
        if path.lower().endswith(".example"):
            path = user_config_path()
        return path

    # ------------------------------------------------------------------ #
    def _emit(self, state: str, message: str) -> None:
        if state != self.state and state == "online":
            self.log.info("连接状态确认在线：%s", message)
        self.state = state
        self.message = message
        self.statusChanged.emit(state, message)

    def _emit_outcome(self, outcome) -> None:
        if outcome.online is None:
            self._emit("unknown", outcome.reason)
            return
        if outcome.online:
            if outcome.login_attempted:
                self._emit("unknown", "认证请求成功，等待下一次连接状态确认")
            else:
                self._emit("online", f"已连接 · {time.strftime('%H:%M:%S')}")
        elif outcome.login_attempted and outcome.result is not None:
            res = outcome.result
            if res.status == "rate_limited":
                self._emit("offline", f"尚未连接 · {res.msg}")
            else:
                self._emit("offline", f"重连失败：{res.msg}")
        else:
            threshold = self._watchdog.fail_threshold if self._watchdog else 2
            self._emit(
                "offline",
                f"已断开（{outcome.miss_count}/{threshold}）：{outcome.reason}",
            )

    def start(self) -> None:
        if not self.configured:
            if self._runtime_error:
                self._emit("error", f"配置无效：{self._runtime_error}")
            else:
                self._emit("unconfigured", "请先在「账号」页填写校园网账号")
            return
        self.paused = False
        self.pausedChanged.emit(False)
        self._emit("unknown", "正在检测网络状态…")
        self._start_monitor()

    def _start_monitor(self) -> None:
        self.stop_monitor()
        if not self.configured:
            return
        stop = threading.Event()
        self._stop_event = stop
        gen = self._generation
        watchdog = self._watchdog
        assert watchdog is not None

        def loop() -> None:
            while not stop.is_set():
                try:
                    with self._net_lock:
                        outcome = watchdog.check_and_recover()
                except Exception as exc:
                    if stop.is_set() or gen != self._generation:
                        break
                    self.log.exception("后台检测异常")
                    self._emit("unknown", f"检测异常：{exc}")
                else:
                    if stop.is_set() or gen != self._generation:
                        break
                    self._emit_outcome(outcome)
                stop.wait(watchdog.next_delay())

        self._thread = threading.Thread(target=loop, name="gxnu-net-monitor", daemon=True)
        self._thread.start()

    def stop_monitor(self) -> None:
        event = self._stop_event
        if event is not None:
            event.set()
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=1.0)

    def pause(self) -> None:
        if self.paused:
            return
        self.paused = True
        self._generation += 1
        self.stop_monitor()
        self.pausedChanged.emit(True)
        self._emit("paused", "自动守护已暂停，可手动检测或重连")

    def resume(self) -> None:
        if not self.configured:
            self._emit("unconfigured", "请先在「账号」页填写校园网账号")
            return
        self.paused = False
        self.pausedChanged.emit(False)
        self._emit("unknown", "正在检测网络状态…")
        self._start_monitor()

    def toggle_pause(self) -> None:
        if self.paused:
            self.resume()
        else:
            self.pause()

    def _run_manual(self, fn, label: str) -> None:
        if self._busy:
            return
        if not self.configured:
            self._emit("unconfigured", "请先在「账号」页填写校园网账号")
            return
        self._busy = True
        self.busyChanged.emit(True)

        def work() -> None:
            try:
                fn()
            except Exception as exc:
                self.log.exception("%s失败", label)
                self._emit("unknown", f"{label}失败：{exc}")
            finally:
                self._busy = False
                self.busyChanged.emit(False)

        threading.Thread(target=work, name="gxnu-net-manual", daemon=True).start()

    def refresh(self) -> None:
        def fn() -> None:
            with self._net_lock:
                watchdog = self._watchdog
                assert watchdog is not None
                online = watchdog.is_online()
                reason = watchdog.last_reason
            if online is None:
                self._emit("unknown", reason)
            elif online:
                self._emit("online", f"已连接 · {time.strftime('%H:%M:%S')} · {reason}")
            else:
                self._emit("offline", f"已断开 · {time.strftime('%H:%M:%S')} · {reason}")

        self._run_manual(fn, "检测")

    def reconnect(self) -> None:
        def fn() -> None:
            with self._net_lock:
                watchdog = self._watchdog
                assert watchdog is not None
                online = watchdog.is_online()
                if online is True:
                    self._emit("online", "当前已连接，无需重复提交登录")
                    return
                res = watchdog.try_login(manual=True)
            if res.ok:
                self._emit("unknown", "认证请求成功，正在确认连接状态…")
                with self._net_lock:
                    confirmed = watchdog.is_online()
                    reason = watchdog.last_reason
                self._emit("online" if confirmed is True else "offline" if confirmed is False else "unknown", reason)
            else:
                self._emit("offline" if online is False else "unknown", res.msg)

        self._run_manual(fn, "重连")

    def logout(self) -> None:
        def fn() -> None:
            with self._net_lock:
                client = self._client
                assert client is not None
                res = client.logout(self.settings.username)
            if res.ok:
                self.pause()
                self._emit("offline", "已注销，自动守护已暂停")
            else:
                self._emit("offline", f"注销失败：{res.msg}")

        self._run_manual(fn, "注销")

    def save_settings(self, new_settings: Settings) -> bool:
        target = self.config_target
        new_settings.config_path = target
        # 先验证 TLS/CA 等配置，避免保存后界面无法启动。
        try:
            new_client, new_watchdog = self._make_runtime(new_settings)
        except Exception as exc:
            raise ValueError(str(exc)) from exc

        encrypted = save_config(target, new_settings)
        changed = any(getattr(self.settings, key) != getattr(new_settings, key)
                      for key in ("username", "password", "host", "isp"))
        self._generation += 1
        self.stop_monitor()
        with self._net_lock:
            # Reload after the old request finishes so a server cooldown cannot be lost.
            new_client, new_watchdog = self._make_runtime(new_settings)
            if changed:
                new_watchdog.limiter.reset_local()
        self.config_path = target
        self.settings = load(target)
        self._client = new_client
        self._watchdog = new_watchdog
        self._runtime_error = ""
        self.configChanged.emit()
        if not self.paused:
            self._emit("unknown", "配置已更新，正在检测网络状态…")
            self._start_monitor()
        else:
            self._emit("paused", "配置已更新，自动守护保持暂停")
        return encrypted

    def shutdown(self) -> None:
        self.stop_monitor()
        self._generation += 1
        for handler in list(self.log.handlers):
            handler.close()
            self.log.removeHandler(handler)


class HomePage(QWidget):
    account_requested = Signal()
    settings_requested = Signal()

    def __init__(self, controller: Controller, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller
        self.setObjectName("homePage")
        layout = _scroll_page(self)

        layout.addWidget(TitleLabel("校园网守护", self))
        layout.addWidget(CaptionLabel("广西师范大学 · Dr.COM 自动认证与掉线重连", self))

        status_card = SimpleCardWidget(self)
        status_layout = QHBoxLayout(status_card)
        status_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        status_layout.setContentsMargins(24, 20, 24, 20)
        status_layout.setSpacing(18)
        self.status_dot = QLabel("", status_card)
        self.status_dot.setFixedSize(28, 28)
        self.status_dot.setStyleSheet("background-color: #95a5a6; border-radius: 14px;")
        status_layout.addWidget(self.status_dot, 0, Qt.AlignmentFlag.AlignVCenter)
        status_text = QVBoxLayout()
        self.status_title = SubtitleLabel("检测中…", status_card)
        self.status_message = CaptionLabel("", status_card)
        self.status_account = BodyLabel("", status_card)
        self.status_message.setWordWrap(True)
        self.status_account.setWordWrap(True)
        status_text.addWidget(self.status_title)
        status_text.addWidget(self.status_message)
        status_text.addWidget(self.status_account)
        status_layout.addLayout(status_text, 1)
        layout.addWidget(status_card)

        actions = QHBoxLayout()
        actions.setSpacing(10)
        self.refresh_btn = PrimaryPushButton(FIF.SYNC, "立即检测", self)
        self.reconnect_btn = PushButton(FIF.WIFI, "重新连接", self)
        self.logout_btn = PushButton(FIF.POWER_BUTTON, "注销", self)
        self.pause_btn = PushButton(FIF.PAUSE, "暂停守护", self)
        self.log_btn = PushButton(FIF.DOCUMENT, "打开日志", self)
        for btn in (self.refresh_btn, self.reconnect_btn, self.logout_btn, self.pause_btn):
            actions.addWidget(btn)
        actions.addStretch(1)
        actions.addWidget(self.log_btn)
        layout.addLayout(actions)

        self.refresh_btn.clicked.connect(self.controller.refresh)
        self.reconnect_btn.clicked.connect(self.controller.reconnect)
        self.logout_btn.clicked.connect(self._on_logout)
        self.pause_btn.clicked.connect(self.controller.toggle_pause)
        self.log_btn.clicked.connect(self._open_log)

        info_card = _section("连接信息", self)
        grid = QGridLayout()
        grid.setHorizontalSpacing(28)
        grid.setVerticalSpacing(8)
        self.info_labels = {}
        fields = [
            ("配置账号", "account"), ("运营商", "isp"), ("认证网关", "host"), ("TLS 校验", "tls"),
            ("检测间隔", "interval"), ("连续离线确认", "threshold"), ("登录保护", "limit"),
        ]
        for idx, (title, key) in enumerate(fields):
            row, col = divmod(idx, 3)
            field = QWidget(info_card)
            field.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
            box = QVBoxLayout(field)
            box.setContentsMargins(0, 0, 0, 0)
            box.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
            box.setSpacing(2)
            box.addWidget(CaptionLabel(title, info_card))
            value = BodyLabel("-", info_card)
            value.setWordWrap(True)
            self.info_labels[key] = value
            box.addWidget(value)
            grid.addWidget(field, row, col, 1, 3 if key == "limit" else 1)
        info_card._layout.addLayout(grid)
        layout.addWidget(info_card)

        log_card = _section("本次运行日志", self)
        self.log_session_label = CaptionLabel(
            f"本次启动 {controller.session_started_at} · 历史记录请点击「打开日志」", log_card)
        log_card._layout.addWidget(self.log_session_label)
        self.log_view = QPlainTextEdit(log_card)
        self.log_view.setReadOnly(True)
        self.log_view.setFixedHeight(140)
        self.log_view.setPlaceholderText("本次运行暂无日志。历史记录不会显示为本次故障。")
        log_card._layout.addWidget(self.log_view)
        layout.addWidget(log_card)
        layout.addStretch(1)

        self.update_settings(self.controller.settings)

    def _open_log(self) -> None:
        path = self.controller.log_path
        if os.path.isfile(path):
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        else:
            self._toast("日志文件不存在", path, "warning")

    def _on_logout(self) -> None:
        ans = QMessageBox.question(
            self,
            "确认注销",
            "注销会断开当前校园网会话并暂停自动守护，确定继续吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            self.controller.logout()

    def _toast(self, title: str, content: str, kind: str = "info") -> None:
        _toast(self, title, content, kind)

    def update_settings(self, st: Settings) -> None:
        isp_name = ISP_CHOICES.get(st.isp, st.isp)
        self.info_labels["account"].setText(st.username or "未填写")
        self.info_labels["isp"].setText(f"{st.isp} · {isp_name}")
        self.info_labels["host"].setText(st.host)
        self.info_labels["tls"].setText("校验证书与主机名" if st.tls_verify else "仅加密（不校验证书）")
        self.info_labels["interval"].setText(f"{st.interval} 秒")
        self.info_labels["threshold"].setText(f"{st.fail_threshold} 次")
        self.info_labels["limit"].setText("本软件：30 秒间隔 / 5 分钟 3 次")
        self.status_account.setText(f"配置账号：{st.username or '未填写'} · {isp_name} · {st.host}")
        self.refresh_log()

    def refresh_log(self) -> None:
        path = self.controller.log_path
        try:
            if os.path.isfile(path):
                with open(path, "rb") as fh:
                    fh.seek(0, os.SEEK_END)
                    size = fh.tell()
                    offset = self.controller.session_log_offset if path == self.controller.session_log_path else 0
                    if size < offset:
                        offset = 0  # The rotating handler has started a new file.
                    fh.seek(max(offset, size - 4096))
                    text = fh.read().decode("utf-8", errors="replace")
                self.log_view.setPlainText(text)
                self.log_view.verticalScrollBar().setValue(self.log_view.verticalScrollBar().maximum())
        except OSError:
            pass

    def on_status(self, state: str, message: str) -> None:
        titles = {
            "online": ("认证在线", "#2ecc71"),
            "offline": ("认证离线", "#e74c3c"),
            "unknown": ("状态待确认", "#95a5a6"),
            "paused": ("已暂停", "#f39c12"),
            "unconfigured": ("未配置", "#95a5a6"),
            "error": ("配置错误", "#e74c3c"),
        }
        title, color = titles.get(state, ("未知", "#95a5a6"))
        self.status_title.setText(title)
        self.status_message.setText(message)
        self.status_dot.setStyleSheet(f"background-color: {color}; border-radius: 14px;")
        self.refresh_log()

    def on_paused(self, paused: bool) -> None:
        self.pause_btn.setText("恢复守护" if paused else "暂停守护")
        self.pause_btn.setIcon(FIF.PLAY if paused else FIF.PAUSE)

    def set_busy(self, busy: bool) -> None:
        self.refresh_btn.setEnabled(not busy)
        self.reconnect_btn.setEnabled(not busy)
        self.logout_btn.setEnabled(not busy)


class AccountPage(QWidget):
    def __init__(self, controller: Controller, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller
        self.setObjectName("accountPage")
        layout = _scroll_page(self)
        layout.addWidget(TitleLabel("账号与认证", self))
        layout.addWidget(CaptionLabel("账号保存在本机，密码加密保存。", self))

        card = _section("校园网账号", self)
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(10)
        grid.addWidget(CaptionLabel("学号", card), 0, 0)
        self.username_edit = LineEdit(card)
        self.username_edit.setPlaceholderText("校园网上网账号 / 学号")
        grid.addWidget(self.username_edit, 0, 1)
        grid.addWidget(CaptionLabel("密码", card), 1, 0)
        self.password_edit = LineEdit(card)
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_edit.setPlaceholderText("校园网密码")
        grid.addWidget(self.password_edit, 1, 1)
        self.show_password = CheckBox("显示密码", card)
        self.show_password.toggled.connect(
            lambda checked: self.password_edit.setEchoMode(
                QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
            )
        )
        grid.addWidget(self.show_password, 2, 1)
        grid.addWidget(CaptionLabel("运营商 / 出口", card), 3, 0)
        self.isp_combo = ComboBox(card)
        for key, name in ISP_CHOICES.items():
            self.isp_combo.addItem(f"{key} - {name}")
        grid.addWidget(self.isp_combo, 3, 1)
        card._layout.addLayout(grid)
        layout.addWidget(card)

        net_card = _section("认证网关", self)
        grid2 = QGridLayout()
        grid2.setHorizontalSpacing(18)
        grid2.setVerticalSpacing(10)
        grid2.addWidget(CaptionLabel("网关域名", net_card), 0, 0)
        self.host_edit = LineEdit(net_card)
        self.host_edit.setPlaceholderText("yc.gxnu.edu.cn")
        grid2.addWidget(self.host_edit, 0, 1)
        self.https_check = CheckBox("使用 HTTPS", net_card)
        grid2.addWidget(self.https_check, 1, 1)
        self.tls_check = CheckBox("校验 HTTPS 证书与主机名（推荐）", net_card)
        grid2.addWidget(self.tls_check, 2, 1)
        grid2.addWidget(CaptionLabel("额外 CA 文件", net_card), 3, 0)
        self.ca_edit = LineEdit(net_card)
        self.ca_edit.setPlaceholderText("可留空，使用系统 CA；仅自签证书时填写 PEM 路径")
        grid2.addWidget(self.ca_edit, 3, 1)
        net_card._layout.addLayout(grid2)
        layout.addWidget(net_card)

        buttons = QHBoxLayout()
        self.save_btn = PrimaryPushButton(FIF.ACCEPT, "保存账号", self)
        self.save_btn.clicked.connect(self._on_save)
        buttons.addWidget(self.save_btn)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        layout.addStretch(1)
        self.refresh_from_settings()

    def refresh_from_settings(self) -> None:
        st = self.controller.settings
        self.username_edit.setText(st.username)
        self.password_edit.setText(st.password)
        self.isp_combo.setCurrentIndex(max(0, list(ISP_CHOICES).index(st.isp) if st.isp in ISP_CHOICES else 0))
        self.host_edit.setText(st.host)
        self.https_check.setChecked(st.https)
        self.tls_check.setChecked(st.tls_verify)
        self.ca_edit.setText(st.ca_file)

    def _on_save(self) -> None:
        st = self.controller.settings
        username = self.username_edit.text().strip()
        password = self.password_edit.text()
        if not username:
            _toast(self, "缺少学号", "请填写校园网上网账号。", "warning")
            return
        if not password:
            _toast(self, "缺少密码", "请填写校园网密码。", "warning")
            return
        keys = list(ISP_CHOICES)
        isp = keys[self.isp_combo.currentIndex()] if 0 <= self.isp_combo.currentIndex() < len(keys) else "0"
        new_st = replace(
            st,
            username=username,
            password=password,
            isp=str(isp),
            host=self.host_edit.text().strip() or st.host,
            https=self.https_check.isChecked(),
            tls_verify=self.tls_check.isChecked(),
            ca_file=self.ca_edit.text().strip(),
        )
        try:
            encrypted = self.controller.save_settings(new_st)
        except Exception as exc:
            _toast(self, "保存失败", str(exc), "error")
            return
        self.refresh_from_settings()
        if encrypted:
            _toast(self, "已保存", "账号已更新，密码已使用 Windows DPAPI 加密保存。")
        else:
            _toast(self, "已保存（未加密）", "当前系统无法使用 DPAPI，密码以明文写入配置文件。", "warning")


class SettingsPage(QWidget):
    def __init__(self, controller: Controller, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller
        self.setObjectName("settingsPage")
        layout = _scroll_page(self)
        layout.addWidget(TitleLabel("设置", self))
        layout.addWidget(CaptionLabel("守护策略、日志与外观；修改后点击「保存设置」。", self))

        card = _section("守护策略", self)
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(10)
        self.interval_spin = SpinBox(card)
        self.interval_spin.setRange(5, 3600)
        self.interval_spin.setSuffix(" 秒")
        self.timeout_spin = SpinBox(card)
        self.timeout_spin.setRange(1, 60)
        self.timeout_spin.setSuffix(" 秒")
        self.threshold_spin = SpinBox(card)
        self.threshold_spin.setRange(1, 10)
        self.threshold_spin.setSuffix(" 次")
        self.recheck_spin = SpinBox(card)
        self.recheck_spin.setRange(3, 3600)
        self.recheck_spin.setSuffix(" 秒")
        rows = [
            ("检测间隔", self.interval_spin), ("单次请求超时", self.timeout_spin),
            ("连续离线确认次数", self.threshold_spin), ("离线快速复查间隔", self.recheck_spin),
        ]
        for i, (label, widget) in enumerate(rows):
            grid.addWidget(CaptionLabel(label, card), i, 0)
            grid.addWidget(widget, i, 1)
        grid.addWidget(CaptionLabel("外网探测地址", card), len(rows), 0)
        self.probe_edit = LineEdit(card)
        self.probe_edit.setPlaceholderText("逗号分隔；留空则只依赖门户状态")
        grid.addWidget(self.probe_edit, len(rows), 1)
        card._layout.addLayout(grid)
        layout.addWidget(card)

        card2 = _section("日志与外观", self)
        grid2 = QGridLayout()
        grid2.setHorizontalSpacing(18)
        grid2.setVerticalSpacing(10)
        grid2.addWidget(CaptionLabel("日志级别", card2), 0, 0)
        self.log_level_combo = ComboBox(card2)
        self.log_level_combo.addItems(["DEBUG", "INFO", "WARNING", "ERROR"])
        grid2.addWidget(self.log_level_combo, 0, 1)
        grid2.addWidget(CaptionLabel("界面主题", card2), 1, 0)
        self.theme_combo = ComboBox(card2)
        self.theme_combo.addItems(["跟随系统", "浅色", "深色"])
        grid2.addWidget(self.theme_combo, 1, 1)
        self.autostart_check = CheckBox("开机自动启动（当前用户）", card2)
        self.autostart_check.toggled.connect(self._on_autostart_toggled)
        grid2.addWidget(self.autostart_check, 2, 1)
        card2._layout.addLayout(grid2)
        layout.addWidget(card2)

        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        self.save_btn = PrimaryPushButton(FIF.ACCEPT, "保存设置", self)
        self.save_btn.clicked.connect(self._on_save)
        self.log_btn = PushButton(FIF.DOCUMENT, "打开日志", self)
        self.log_btn.clicked.connect(self._open_log)
        self.config_btn = PushButton(FIF.FOLDER, "打开配置目录", self)
        self.config_btn.clicked.connect(self._open_config_dir)
        self.quit_btn = PushButton(FIF.POWER_BUTTON, "退出程序", self)
        self.quit_btn.clicked.connect(self._quit)
        for b in (self.save_btn, self.log_btn, self.config_btn):
            buttons.addWidget(b)
        buttons.addStretch(1)
        buttons.addWidget(self.quit_btn)
        layout.addLayout(buttons)
        layout.addStretch(1)
        self.refresh_from_settings()

    def refresh_from_settings(self) -> None:
        st = self.controller.settings
        self.interval_spin.setValue(st.interval)
        self.timeout_spin.setValue(int(round(st.timeout)))
        self.threshold_spin.setValue(st.fail_threshold)
        self.recheck_spin.setValue(st.recheck_delay)
        self.probe_edit.setText(",".join(st.probe_urls))
        self.log_level_combo.setCurrentText(st.log_level)
        self.theme_combo.setCurrentIndex({"auto": 0, "light": 1, "dark": 2}.get(st.theme, 0))
        try:
            from .autostart import is_enabled

            enabled = is_enabled()
        except Exception:
            enabled = False
        self.autostart_check.blockSignals(True)
        self.autostart_check.setChecked(enabled)
        self.autostart_check.blockSignals(False)

    def _on_autostart_toggled(self, checked: bool) -> None:
        try:
            from .autostart import disable, enable

            ok = enable() if checked else disable()
        except Exception:
            ok = False
        if not ok:
            self.autostart_check.blockSignals(True)
            self.autostart_check.setChecked(not checked)
            self.autostart_check.blockSignals(False)
            _toast(self, "自启设置失败", "无法修改当前用户的开机启动项。", "error")

    def _on_save(self) -> None:
        st = self.controller.settings
        probes = [u.strip() for u in self.probe_edit.text().split(",") if u.strip()]
        theme = ("auto", "light", "dark")[max(0, min(2, self.theme_combo.currentIndex()))]
        new_st = replace(
            st,
            interval=self.interval_spin.value(),
            timeout=float(self.timeout_spin.value()),
            fail_threshold=self.threshold_spin.value(),
            recheck_delay=self.recheck_spin.value(),
            probe_urls=probes,
            log_level=self.log_level_combo.currentText(),
            theme=theme,
        )
        try:
            self.controller.save_settings(new_st)
        except Exception as exc:
            _toast(self, "保存失败", str(exc), "error")
            return
        apply_theme(theme)
        self.refresh_from_settings()
        _toast(self, "已保存", "守护设置已更新并立即生效。")

    def _open_log(self) -> None:
        path = self.controller.log_path
        if os.path.isfile(path):
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        else:
            _toast(self, "日志文件不存在", path, "warning")

    def _open_config_dir(self) -> None:
        path = self.controller.config_target
        directory = os.path.dirname(os.path.abspath(path))
        if os.path.isdir(directory):
            QDesktopServices.openUrl(QUrl.fromLocalFile(directory))
        else:
            _toast(self, "目录不存在", directory, "warning")

    def _quit(self) -> None:
        app = QApplication.instance()
        if app is not None:
            app.quit()


class LazyPage(QWidget):
    """Instantiate secondary pages when selected, as in the reference template."""
    def __init__(self, name, factory, parent):
        super().__init__(parent)
        self.setObjectName(name)
        self.factory = factory
        self.page = None
        self.content_layout = QVBoxLayout(self)
        self.content_layout.setContentsMargins(0, 0, 0, 0)

    def ensure(self):
        if self.page is None:
            self.page = self.factory()
            self.content_layout.addWidget(self.page)
        return self.page

    def showEvent(self, event):
        self.ensure()
        super().showEvent(event)


class MainWindow(FluentWindow):
    hiddenToTray = Signal()

    def __init__(self, controller: Controller) -> None:
        super().__init__()
        self.controller = controller
        self._tray: Optional[QSystemTrayIcon] = None
        self.pause_action = None
        self.setWindowTitle(APP_TITLE)
        self.setWindowIcon(make_tray_icon("unconfigured"))
        self.resize(1000, 740)
        self.setMinimumSize(880, 640)
        try:
            self.setMicaEffectEnabled(True)
        except Exception:
            pass

        self.home_page = HomePage(controller, self)
        self._account_host = LazyPage("accountPage", lambda: AccountPage(controller, self), self)
        self._settings_host = LazyPage("settingsPage", lambda: SettingsPage(controller, self), self)
        self.addSubInterface(self.home_page, FIF.HOME, "首页")
        self.addSubInterface(self._account_host, FIF.PEOPLE, "账号")
        self.addSubInterface(self._settings_host, FIF.SETTING, "设置", NavigationItemPosition.BOTTOM)
        self.switchTo(self.home_page)
        self._apply_template_surface()
        try:
            self.navigationInterface.setCollapsible(True)
            self.navigationInterface.setExpandWidth(170)
            self.navigationInterface.expand(useAni=False)
        except Exception:
            pass

        self.controller.statusChanged.connect(self._on_status_slot)
        self.controller.busyChanged.connect(self.home_page.set_busy)
        self.controller.pausedChanged.connect(self._on_paused_slot)
        self.controller.configChanged.connect(self._on_config_changed)

    def set_tray(self, tray: Optional[QSystemTrayIcon]) -> None:
        self._tray = tray

    @property
    def account_page(self):
        return self._account_host.ensure()

    @property
    def settings_page(self):
        return self._settings_host.ensure()

    def switchTo(self, page):
        for host in (self._account_host, self._settings_host):
            if page is host.page:
                page = host
                break
        super().switchTo(page)

    def _on_status_slot(self, state: str, message: str) -> None:
        self.home_page.on_status(state, message)
        icon = make_tray_icon(state)
        self.setWindowIcon(icon)
        app = QApplication.instance()
        if app is not None:
            app.setWindowIcon(icon)
        if self._tray is not None:
            self._tray.setIcon(icon)
            self._tray.setToolTip(f"gxnu-net · {_tray_state_text(state)}")

    def _on_paused_slot(self, paused: bool) -> None:
        self.home_page.on_paused(paused)
        if self.pause_action is not None:
            self.pause_action.setText("恢复守护" if paused else "暂停守护")

    def _on_config_changed(self) -> None:
        st = self.controller.settings
        apply_theme(st.theme)
        self._apply_template_surface()
        self.home_page.update_settings(st)
        if self._account_host.page is not None:
            self._account_host.page.refresh_from_settings()
        if self._settings_host.page is not None:
            self._settings_host.page.refresh_from_settings()

    @Slot()
    def show_and_raise(self) -> None:
        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        self._show_native_window()
        # Run again after the tray's context menu has closed and released focus.
        QTimer.singleShot(0, self._show_native_window)

    def _show_native_window(self) -> None:
        from .window_activation import show_native_window
        visible = show_native_window(int(self.winId()))
        self.raise_()
        self.activateWindow()
        if visible:
            self.controller.log.debug("已唤起现有主窗口")
        else:
            self.controller.log.error("主窗口未能显示：Qt 与 Windows 可见状态不一致")

    def _apply_template_surface(self) -> None:
        dark = isDarkTheme()
        surface = "#202020" if dark else "#f3f3f3"
        content = "#272727" if dark else "#f9f9f9"
        border = "#353535" if dark else "#e5e5e5"
        self.setStyleSheet(
            f"MainWindow {{ background-color: {surface}; }}"
            f"#stackedWidget > QWidget {{ background-color: {content}; border: 1px solid {border};"
            "border-right: none; border-bottom: none; border-top-left-radius: 10px; }"
            f"QPlainTextEdit {{ background-color: {content}; border: 1px solid {border};"
            f"border-radius: 5px; color: {'#eeeeee' if dark else '#333333'}; }}"
        )

    def closeEvent(self, event) -> None:  # noqa: N802
        tray = self._tray
        if tray is not None and tray.isVisible():
            event.ignore()
            self.hide()
            self.hiddenToTray.emit()
            return
        app = QApplication.instance()
        if app is not None:
            app.quit()
        event.accept()


def make_tray_icon(state: str) -> QIcon:
    colors = {
        "online": "#2ecc71",
        "offline": "#e74c3c",
        "unknown": "#95a5a6",
        "paused": "#f39c12",
        "unconfigured": "#95a5a6",
        "error": "#e74c3c",
    }
    color = QColor(colors.get(state, "#95a5a6"))
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    painter.drawEllipse(4, 4, 56, 56)
    painter.setBrush(QColor("white"))
    painter.drawEllipse(23, 23, 18, 18)
    painter.end()
    return QIcon(pixmap)


def _tray_state_text(state: str) -> str:
    return {
        "online": "校园网已连接",
        "offline": "校园网未连接",
        "unknown": "正在检测",
        "paused": "自动守护已暂停",
        "unconfigured": "未配置账号",
        "error": "配置错误",
    }.get(state, "未知")


def main(argv: Optional[list] = None, config_path: Optional[str] = None) -> int:
    from .single_instance import begin, end, pending_activation
    if not begin():
        return 0
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--chdir" in argv:
        idx = argv.index("--chdir")
        if idx + 1 < len(argv):
            os.chdir(argv[idx + 1])
            del argv[idx : idx + 2]

    app = QApplication.instance()
    if app is None:
        app = QApplication([sys.argv[0]] + argv)
    app.setApplicationName("gxnu-net")
    app.setOrganizationName("gxnu-net")
    app.setApplicationDisplayName(APP_TITLE)
    app.setQuitOnLastWindowClosed(False)

    st = load(config_path)
    apply_theme(st.theme)
    controller = Controller(config_path=config_path)
    window = MainWindow(controller)

    tray = QSystemTrayIcon(make_tray_icon("unknown"), app)
    tray.setToolTip(f"gxnu-net · {_tray_state_text('unknown')}")
    menu = QMenu()
    act_show = menu.addAction("显示主窗口")
    act_show.triggered.connect(window.show_and_raise)
    menu.addSeparator()
    act_refresh = menu.addAction("立即检测")
    act_refresh.triggered.connect(controller.refresh)
    act_reconnect = menu.addAction("重新连接")
    act_reconnect.triggered.connect(controller.reconnect)
    act_pause = menu.addAction("暂停守护")
    act_pause.triggered.connect(controller.toggle_pause)
    menu.addSeparator()
    act_quit = menu.addAction("退出")
    act_quit.triggered.connect(app.quit)
    tray.setContextMenu(menu)

    def on_activated(reason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            window.show_and_raise()

    tray.activated.connect(on_activated)
    window.pause_action = act_pause
    window.hiddenToTray.connect(
        lambda: tray.showMessage(
            "gxnu-net",
            "已最小化到系统托盘，自动守护仍在后台运行。",
            QSystemTrayIcon.MessageIcon.Information,
            2500,
        )
    )
    tray.show()
    if not QSystemTrayIcon.isSystemTrayAvailable():
        window.set_tray(None)
    else:
        window.set_tray(tray)

    app.aboutToQuit.connect(controller.shutdown)
    app.aboutToQuit.connect(tray.hide)
    activation_timer = QTimer(app)
    activation_timer.setInterval(100)
    activation_timer.timeout.connect(lambda: window.show_and_raise() if pending_activation() else None)
    activation_timer.start()
    if "--background" not in argv or not controller.configured:
        window.show()
    QTimer.singleShot(0, controller.start)
    if not controller.configured:
        window.switchTo(window.account_page)

    try:
        return app.exec()
    finally:
        activation_timer.stop()
        controller.shutdown()
        tray.hide()
        end()


if __name__ == "__main__":
    sys.exit(main())
