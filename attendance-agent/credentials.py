"""DPAPI storage for device passwords. Values are never printed."""

from __future__ import annotations

import ctypes
import json
import os
from ctypes import wintypes


class DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob_from(data: bytes) -> DATA_BLOB:
    buffer = ctypes.create_string_buffer(data)
    return DATA_BLOB(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), buffer


def protect(data: bytes) -> bytes:
    if os.name != "nt":
        raise RuntimeError("dpapi_unavailable")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    incoming, _keep = _blob_from(data)
    outgoing = DATA_BLOB()
    if not crypt32.CryptProtectData(ctypes.byref(incoming), None, None, None, None, 0, ctypes.byref(outgoing)):
        raise OSError("CryptProtectData failed")
    try:
        return ctypes.string_at(outgoing.pbData, outgoing.cbData)
    finally:
        kernel32.LocalFree(outgoing.pbData)


def unprotect(data: bytes) -> bytes:
    if os.name != "nt":
        raise RuntimeError("dpapi_unavailable")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    incoming, _keep = _blob_from(data)
    outgoing = DATA_BLOB()
    if not crypt32.CryptUnprotectData(ctypes.byref(incoming), None, None, None, None, 0, ctypes.byref(outgoing)):
        raise OSError("CryptUnprotectData failed")
    try:
        return ctypes.string_at(outgoing.pbData, outgoing.cbData)
    finally:
        kernel32.LocalFree(outgoing.pbData)


def save_credentials(path, payload: dict) -> None:
    raw = json.dumps(payload).encode("utf-8")
    path.write_bytes(protect(raw))


def load_credentials(path) -> dict:
    if not path.exists():
        return {}
    return json.loads(unprotect(path.read_bytes()).decode("utf-8"))
