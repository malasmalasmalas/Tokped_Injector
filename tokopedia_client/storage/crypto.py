"""DPAPI secret protection, DB paths, and proxy hashing."""

from __future__ import annotations

import base64
import ctypes
import hashlib
import os
from pathlib import Path
from typing import Optional

from cryptography.fernet import Fernet

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent.parent / "tokopedia_sessions.db"
DEFAULT_DEVICE_DIR = Path(__file__).resolve().parent.parent.parent / "device_db"
_SECRET_PREFIX = "dpapi:v1:" if os.name == "nt" else "fernet:v1:"
_SENSITIVE_SETTINGS = {"default_password", "default_proxy"}


def _linux_fernet() -> Fernet:
    key_path = DEFAULT_DB_PATH.parent / ".tkpd_secret.key"
    if not key_path.exists():
        key = Fernet.generate_key()
        key_path.write_bytes(key)
        os.chmod(key_path, 0o600)
    return Fernet(key_path.read_bytes().strip())


if os.name == "nt":
    from ctypes import wintypes

    class _DataBlob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]


def _protect_secret(value: str) -> str:
    if not value or value.startswith(_SECRET_PREFIX):
        return value
    if os.name != "nt":
        token = _linux_fernet().encrypt(value.encode("utf-8")).decode("ascii")
        return _SECRET_PREFIX + token
    raw = value.encode("utf-8")
    buf = ctypes.create_string_buffer(raw)
    source = _DataBlob(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_byte)))
    protected = _DataBlob()
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DataBlob), wintypes.LPCWSTR, ctypes.c_void_p,
        ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_DataBlob),
    ]
    crypt32.CryptProtectData.restype = wintypes.BOOL
    if not crypt32.CryptProtectData(ctypes.byref(source), "Tokopedia Client", None, None, None, 1, ctypes.byref(protected)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        encrypted = ctypes.string_at(protected.pbData, protected.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(protected.pbData)
    return _SECRET_PREFIX + base64.b64encode(encrypted).decode("ascii")


def _unprotect_secret(value: Optional[str]) -> str:
    if not value:
        return ""
    if not value.startswith(_SECRET_PREFIX):
        raise RuntimeError("Rahasia database belum terenkripsi; buka ulang database untuk migrasi.")
    if os.name != "nt":
        return _linux_fernet().decrypt(value[len(_SECRET_PREFIX):].encode("ascii")).decode("utf-8")
    try:
        raw = base64.b64decode(value[len(_SECRET_PREFIX):], validate=True)
    except ValueError as exc:
        raise RuntimeError("Envelope rahasia database rusak.") from exc
    buf = ctypes.create_string_buffer(raw)
    source = _DataBlob(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_byte)))
    plaintext = _DataBlob()
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DataBlob), ctypes.c_void_p, ctypes.c_void_p,
        ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_DataBlob),
    ]
    crypt32.CryptUnprotectData.restype = wintypes.BOOL
    if not crypt32.CryptUnprotectData(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(plaintext)):
        raise RuntimeError("Rahasia database tidak dapat dibuka oleh akun Windows ini.") from ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(plaintext.pbData, plaintext.cbData).decode("utf-8")
    finally:
        ctypes.windll.kernel32.LocalFree(plaintext.pbData)


def _proxy_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()



