"""首次运行的图形化配置窗口（PySide6 + Fluent Widgets）。"""

from __future__ import annotations

import sys
from typing import Optional

from PySide6.QtWidgets import QApplication, QDialog, QFormLayout, QHBoxLayout, QLineEdit, QVBoxLayout

from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    CheckBox,
    ComboBox,
    LineEdit,
    PrimaryPushButton,
    PushButton,
    TitleLabel,
)

from .config import Settings, save_config
from .drcom import ISP_CHOICES


class ConfigDialog(QDialog):
    """账号配置对话框。``saved`` 为 True 表示用户已保存配置。"""

    def __init__(self, settings: Settings, config_path: str) -> None:
        super().__init__()
        self.st = settings
        self.path = config_path
        self.saved = False
        self.setWindowTitle("gxnu-net 校园网自动登录 — 首次配置")
        self.setMinimumWidth(480)
        self.setStyleSheet("QDialog { background-color: #f5f5f5; }")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)
        layout.addWidget(TitleLabel("gxnu-net 首次配置", self))
        layout.addWidget(CaptionLabel("填写校园网账号。密码会用 Windows DPAPI 加密保存。", self))

        form = QFormLayout()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(10)
        self.user_edit = LineEdit(self)
        self.user_edit.setPlaceholderText("学号 / 上网账号")
        form.addRow(BodyLabel("学号", self), self.user_edit)

        self.pwd_edit = LineEdit(self)
        self.pwd_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.pwd_edit.setPlaceholderText("校园网密码")
        form.addRow(BodyLabel("密码", self), self.pwd_edit)

        self.isp_combo = ComboBox(self)
        for key, name in ISP_CHOICES.items():
            self.isp_combo.addItem(f"{key} - {name}")
        form.addRow(BodyLabel("运营商", self), self.isp_combo)
        layout.addLayout(form)

        self.show_pwd = CheckBox("显示密码", self)
        self.show_pwd.toggled.connect(
            lambda checked: self.pwd_edit.setEchoMode(
                QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
            )
        )
        layout.addWidget(self.show_pwd)
        layout.addWidget(CaptionLabel("提示：密码结尾的点号等特殊字符请原样输入。", self))

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        save_btn = PrimaryPushButton("保存并启动", self)
        save_btn.clicked.connect(self._on_save)
        cancel_btn = PushButton("取消", self)
        cancel_btn.clicked.connect(self.reject)
        buttons.addWidget(save_btn)
        buttons.addWidget(cancel_btn)
        layout.addLayout(buttons)

        self._load_values()

    def _load_values(self) -> None:
        self.user_edit.setText(self.st.username)
        self.pwd_edit.setText(self.st.password)
        keys = list(ISP_CHOICES)
        self.isp_combo.setCurrentIndex(keys.index(self.st.isp) if self.st.isp in keys else 0)

    def _on_save(self) -> None:
        user = self.user_edit.text().strip()
        pwd = self.pwd_edit.text()
        keys = list(ISP_CHOICES)
        isp = keys[self.isp_combo.currentIndex()] if 0 <= self.isp_combo.currentIndex() < len(keys) else "0"
        if not user:
            self._warn("缺少学号", "请填写学号")
            return
        if not pwd:
            self._warn("缺少密码", "请填写密码")
            return
        self.st.username = user
        self.st.password = pwd
        self.st.isp = isp
        try:
            save_config(self.path, self.st)
        except Exception as exc:
            self._warn("保存失败", f"无法写入配置文件：{exc}")
            return
        self.saved = True
        self.accept()

    def _warn(self, title: str, message: str) -> None:
        from PySide6.QtWidgets import QMessageBox

        QMessageBox.warning(self, title, message)


def show_config_dialog(settings: Settings, config_path: str) -> bool:
    """弹出配置窗口。无 GUI 环境时返回 False。"""
    try:
        app = QApplication.instance()
        created = app is None
        if app is None:
            app = QApplication([sys.argv[0]])
        try:
            from .gui import apply_theme

            apply_theme(settings.theme)
        except Exception:
            pass
        dialog = ConfigDialog(settings, config_path)
        result = dialog.exec()
        if created:
            app.quit()
        return bool(result)
    except Exception:
        return False
