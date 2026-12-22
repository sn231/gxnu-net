"""Fluent Design components matching the user's selected PySide6 template."""
from qfluentwidgets import (
    BodyLabel, CaptionLabel, CheckBox, ComboBox, FluentIcon, FluentWindow, InfoBar,
    InfoBarPosition, LineEdit, NavigationItemPosition, PrimaryPushButton, PushButton,
    SimpleCardWidget, SmoothScrollArea, SpinBox, SubtitleLabel, Theme, TitleLabel,
    isDarkTheme, setTheme, setThemeColor,
)


def configure_application_font():
    import os
    from PySide6.QtGui import QFont, QFontDatabase
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    if app is None:
        return
    if app.platformName() == "offscreen" and not app.property("gxnuFontsLoaded"):
        # The headless Qt backend cannot enumerate Windows' Chinese font fallback.
        path = os.path.join(os.environ.get("WINDIR", "C:/Windows"), "Fonts", "msyh.ttc")
        if os.path.isfile(path):
            QFontDatabase.addApplicationFont(path)
        app.setProperty("gxnuFontsLoaded", True)
    app.setFont(QFont("Microsoft YaHei UI", 10))
