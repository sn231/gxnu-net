"""Windows DPAPI 凭据保护。

用 Windows 自带的 DPAPI（CryptProtectData）加密校园网密码，密文只能由
当前 Windows 用户在本机解密。配置文件中只保存 base64 密文，不保存明文。

非 Windows 平台没有 DPAPI，调用 :func:`protect_text` 会抛出
:class:`SecureStoreError`，由调用方决定是否退回明文并给出提示。
"""

from __future__ import annotations

import base64
import binascii
import ctypes
import sys

__all__ = ["SecureStoreError", "available", "protect_text", "unprotect_text"]

APP_ENTROPY = b"gxnu-net/credential/v1"
_CRYPTPROTECT_UI_FORBIDDEN = 0x1


class SecureStoreError(RuntimeError):
    """DPAPI 加密/解密失败。"""


def available() -> bool:
    """当前平台是否可以使用 Windows DPAPI。"""
    return sys.platform == "win32"


if sys.platform == "win32":
    from ctypes import wintypes

    class _DATA_BLOB(ctypes.Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_byte)),
        ]

    _crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    _crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),  # pDataIn
        wintypes.LPCWSTR,            # szDataDescr
        ctypes.POINTER(_DATA_BLOB),  # pOptionalEntropy
        ctypes.c_void_p,             # pvReserved
        ctypes.c_void_p,             # pPromptStruct
        wintypes.DWORD,              # dwFlags
        ctypes.POINTER(_DATA_BLOB),  # pDataOut
    ]
    _crypt32.CryptProtectData.restype = wintypes.BOOL
    _crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),  # pDataIn
        ctypes.c_void_p,             # ppszDataDescr
        ctypes.POINTER(_DATA_BLOB),  # pOptionalEntropy
        ctypes.c_void_p,             # pvReserved
        ctypes.c_void_p,             # pPromptStruct
        wintypes.DWORD,              # dwFlags
        ctypes.POINTER(_DATA_BLOB),  # pDataOut
    ]
    _crypt32.CryptUnprotectData.restype = wintypes.BOOL
    _kernel32.LocalFree.argtypes = [wintypes.HLOCAL]
    _kernel32.LocalFree.restype = wintypes.HLOCAL

    def _make_blob(data: bytes) -> tuple[_DATA_BLOB, ctypes.Array]:
        # create_string_buffer 会额外补一个 NUL，cbData 只统计有效字节数。
        buf = ctypes.create_string_buffer(data or b"", max(1, len(data)))
        blob = _DATA_BLOB(
            len(data),
            ctypes.cast(buf, ctypes.POINTER(ctypes.c_byte)),
        )
        return blob, buf

    def _take_output(out: _DATA_BLOB) -> bytes:
        try:
            return ctypes.string_at(out.pbData, out.cbData)
        finally:
            if out.pbData:
                _kernel32.LocalFree(ctypes.cast(out.pbData, wintypes.HLOCAL))

    def _raise_last_error(action: str) -> None:
        code = ctypes.get_last_error()
        try:
            detail = ctypes.FormatError(code)
        except Exception:
            detail = ""
        raise SecureStoreError(f"{action}失败（Windows 错误 {code}：{detail}）")


def protect_text(text: str) -> str:
    """把字符串用 DPAPI 加密，返回 base64 密文。"""
    if not available():
        raise SecureStoreError("Windows DPAPI 仅在 Windows 上可用")
    if not isinstance(text, str) or text == "":
        raise SecureStoreError("没有可加密的内容")

    raw = text.encode("utf-8")
    in_blob, _in_buf = _make_blob(raw)
    entropy_blob, _entropy_buf = _make_blob(APP_ENTROPY)
    out = _DATA_BLOB()
    ok = _crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "gxnu-net 校园网凭据",
        ctypes.byref(entropy_blob),
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out),
    )
    if not ok:
        _raise_last_error("DPAPI 加密")
    try:
        encrypted = _take_output(out)
    except Exception as exc:  # pragma: no cover - 仅极端内存错误
        raise SecureStoreError(f"读取加密结果失败：{exc}") from exc
    return base64.b64encode(encrypted).decode("ascii")


def unprotect_text(token: str) -> str:
    """解密 :func:`protect_text` 生成的 base64 密文。"""
    if not available():
        raise SecureStoreError("Windows DPAPI 仅在 Windows 上可用")
    try:
        raw = base64.b64decode(token.strip(), validate=True)
    except (ValueError, binascii.Error) as exc:
        raise SecureStoreError("凭据密文格式无效") from exc
    if not raw:
        raise SecureStoreError("凭据密文为空")

    in_blob, _in_buf = _make_blob(raw)
    entropy_blob, _entropy_buf = _make_blob(APP_ENTROPY)
    out = _DATA_BLOB()
    ok = _crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        ctypes.byref(entropy_blob),
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out),
    )
    if not ok:
        _raise_last_error("DPAPI 解密（可能换过 Windows 用户或电脑）")
    try:
        plain = _take_output(out)
    except Exception as exc:  # pragma: no cover
        raise SecureStoreError(f"读取解密结果失败：{exc}") from exc
    try:
        return plain.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SecureStoreError("解密结果不是有效的 UTF-8 文本") from exc
