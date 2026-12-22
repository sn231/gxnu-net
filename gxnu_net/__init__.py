"""广西师范大学校园网自动登录工具。"""

__version__ = "1.2.2"


def __getattr__(name):
    # Duplicate launches should reach the instance guard before loading SSL/Qt.
    if name in ("DrcomClient", "LoginResult"):
        from . import drcom
        return getattr(drcom, name)
    raise AttributeError(name)

__all__ = ["DrcomClient", "LoginResult", "__version__"]
