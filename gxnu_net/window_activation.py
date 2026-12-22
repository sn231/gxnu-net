"""Make the native window visible after a Windows SW_HIDE launcher."""
import sys


def show_native_window(hwnd: int) -> bool:
    if sys.platform != "win32":
        return True
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.IsIconic.restype = wintypes.BOOL
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    # Windows may replace the first ShowWindow command with the launcher's SW_HIDE.
    # Qt can then think the QWidget is visible while the HWND remains hidden.
    user32.ShowWindow(hwnd, 9 if user32.IsIconic(hwnd) else 5)
    if not user32.IsWindowVisible(hwnd):
        user32.ShowWindow(hwnd, 5)
    user32.SetForegroundWindow(hwnd)
    return bool(user32.IsWindowVisible(hwnd))
