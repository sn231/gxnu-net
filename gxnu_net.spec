# -*- mode: python ; coding: utf-8 -*-
"""Build a fast portable application; runtime files are extracted only once."""
from pathlib import PurePath

a = Analysis(
    ["gxnu_net_app.py"], pathex=["."],
    binaries=[], datas=[("config.ini.example", ".")],
    hiddenimports=["gxnu_net.gui", "gxnu_net.qt_widgets", "gxnu_net.single_instance",
                   "qfluentwidgets", "qframelesswindow", "winreg"],
    excludes=[
        "gxnu_net.tray", "gxnu_net.setup_gui", "PIL", "tkinter",
        "PyQt5", "PyQt6", "PySide2",
        "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtOpenGL",
        "PySide6.QtPdf", "PySide6.QtNetwork",
        "pytest", "scipy", "numpy", "pandas", "matplotlib", "IPython",
    ], hookspath=[], hooksconfig={}, runtime_hooks=[], noarchive=False, optimize=1,
)
# QWidget painting uses the raster backend; no software OpenGL/QML/PDF is used.
a.binaries = [entry for entry in a.binaries
              if PurePath(entry[0].replace(chr(92), "/")).name.lower() != "opengl32sw.dll"]
a.datas = [entry for entry in a.datas if "/translations/" not in entry[0].replace(chr(92), "/")]
pyz = PYZ(a.pure)
options = dict(debug=False, strip=False, upx=False, console=False,
               disable_windowed_traceback=False, icon=None, version="tools/windows_version_info.txt")
portable_exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="gxnu-net",
                   contents_directory="gxnu-net-runtime", **options)
portable = COLLECT(portable_exe, a.binaries, a.datas, name="gxnu-net", strip=False, upx=False)
