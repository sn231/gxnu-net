"""单实例保护：Windows 命名互斥量。

旧实现通过枚举同名进程 + 比较启动时间来猜测是否已有实例，代码复杂且存在竞态。
命名互斥量由内核维护：进程退出（包括崩溃）时自动释放，不存在残留锁文件。
使用 ``Local\\`` 前缀，只限制当前登录会话内的重复启动。
"""

from __future__ import annotations

import sys

__all__ = ["acquire", "release"]

_MUTEX_NAME = r"Local\GxnuNetTray"
_ERROR_ALREADY_EXISTS = 183

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    _kernel32.CreateMutexW.restype = wintypes.HANDLE
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL


def acquire(name: str = _MUTEX_NAME):
    """尝试获取单实例锁。

    返回一个句柄（需要传给 :func:`release`）；已有实例在运行时返回 ``None``。
    非 Windows 平台返回 ``True``（不提供单实例保护，托盘功能本身仅面向 Windows）。
    """
    if sys.platform != "win32":
        return True

    handle = _kernel32.CreateMutexW(None, False, name)
    if not handle:
        return None
    if ctypes.get_last_error() == _ERROR_ALREADY_EXISTS:
        _kernel32.CloseHandle(handle)
        return None
    return handle


def release(handle) -> None:
    """释放 :func:`acquire` 返回的句柄。重复调用是安全的。"""
    if sys.platform == "win32" and handle not in (None, True, False):
        try:
            _kernel32.CloseHandle(handle)
        except Exception:
            pass
