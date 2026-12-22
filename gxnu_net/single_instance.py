"""单实例保护：Windows 命名互斥量。

旧实现通过枚举同名进程 + 比较启动时间来猜测是否已有实例，代码复杂且存在竞态。
命名互斥量由内核维护：进程退出（包括崩溃）时自动释放，不存在残留锁文件。
使用 ``Local\\`` 前缀，只限制当前登录会话内的重复启动。
"""

from __future__ import annotations

import atexit
import sys
import time

__all__ = ["acquire", "release", "begin", "end", "request_activation", "pending_activation"]

_MUTEX_NAME = r"Local\GxnuNetTray"
_ERROR_ALREADY_EXISTS = 183
_EVENT_NAME = r"LocalGxnuNetActivate"
_app_handle = None
_activation_handle = None

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    _kernel32.CreateMutexW.restype = wintypes.HANDLE
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL
    _kernel32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    _kernel32.CreateEventW.restype = wintypes.HANDLE
    _kernel32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    _kernel32.OpenEventW.restype = wintypes.HANDLE
    _kernel32.SetEvent.argtypes = [wintypes.HANDLE]
    _kernel32.SetEvent.restype = wintypes.BOOL
    _kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    _kernel32.WaitForSingleObject.restype = wintypes.DWORD


def acquire(name: str = _MUTEX_NAME):
    """尝试获取单实例锁。

    返回一个句柄（需要传给 :func:`release`）；已有实例在运行时返回 ``None``。
    非 Windows 平台返回 ``True``（不提供单实例保护，托盘功能本身仅面向 Windows）。
    """
    if sys.platform != "win32":
        return True

    handle = _kernel32.CreateMutexW(None, False, name)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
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


def request_activation(timeout: float = 2.0) -> bool:
    """Signal the existing process, including while its window is loading."""
    if sys.platform != "win32":
        return False
    deadline = time.monotonic() + timeout
    while True:
        handle = _kernel32.OpenEventW(0x0002, False, _EVENT_NAME)
        if handle:
            try:
                return bool(_kernel32.SetEvent(handle))
            finally:
                _kernel32.CloseHandle(handle)
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.02)


def begin() -> bool:
    """Claim the GUI instance once, before importing Qt or starting a monitor."""
    global _app_handle, _activation_handle
    if _app_handle is not None:
        return True
    handle = acquire()
    if handle is None:
        request_activation()
        return False
    _app_handle = handle
    if sys.platform == "win32":
        _activation_handle = _kernel32.CreateEventW(None, False, False, _EVENT_NAME)
        if not _activation_handle:
            end()
            raise OSError("无法创建窗口唤起事件")
    return True


def pending_activation() -> bool:
    return bool(sys.platform == "win32" and _activation_handle
                and _kernel32.WaitForSingleObject(_activation_handle, 0) == 0)


def end() -> None:
    global _app_handle, _activation_handle
    if sys.platform == "win32" and _activation_handle:
        _kernel32.CloseHandle(_activation_handle)
    _activation_handle = None
    release(_app_handle)
    _app_handle = None


atexit.register(end)
