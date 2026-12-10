"""DPAPI storage for device passwords. Values are never printed."""

from __future__ import annotations

import ctypes
import json
import os
import sys
from ctypes import wintypes
from pathlib import Path


class DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob_from(data: bytes) -> DATA_BLOB:
    buffer = ctypes.create_string_buffer(data)
    return DATA_BLOB(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), buffer


LOCAL_MACHINE = 0x4


def protect(data: bytes, *, machine: bool = False) -> bytes:
    if os.name != "nt":
        raise RuntimeError("dpapi_unavailable")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    incoming, _keep = _blob_from(data)
    outgoing = DATA_BLOB()
    flags = LOCAL_MACHINE if machine else 0
    if not crypt32.CryptProtectData(ctypes.byref(incoming), None, None, None, None, flags, ctypes.byref(outgoing)):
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


def save_credentials(path, payload: dict, *, machine: bool = True) -> None:
    """Machine scope is required. LocalSystem cannot open a current-user DPAPI blob."""
    raw = json.dumps(payload).encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(protect(raw, machine=True if machine else False))
    restrict_to_system_and_admins(path)


def load_credentials(path) -> dict:
    if not path.exists():
        return {}
    return json.loads(unprotect(path.read_bytes()).decode("utf-8"))


def _nonempty(payload: dict, key: str) -> bool:
    return bool(str(payload.get(key) or "").strip())


def save_split_secrets(directory, payload: dict) -> dict:
    """Store each device and the API token in its own machine-scope blob.

    Empty fields do not replace a secret that is already stored.
    The return value contains only boolean flags.
    """
    directory = directory if hasattr(directory, "mkdir") else __import__("pathlib").Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    restrict_to_system_and_admins(directory)
    specs = {
        "entry-201.bin": ("username", "password", "entry_username", "entry_password"),
        "exit-202.bin": ("username", "password", "exit_username", "exit_password"),
        "agent-token.bin": ("token", None, "agent_token", None),
    }
    saved = []
    for name, (first, second, source_first, source_second) in specs.items():
        body = {}
        if _nonempty(payload, source_first):
            body[first] = str(payload[source_first])
        if second and source_second and _nonempty(payload, source_second):
            body[second] = str(payload[source_second])
        if not body:
            continue
        path = directory / name
        current = load_credentials(path) if path.exists() else {}
        current.update(body)
        save_credentials(path, current, machine=True)
        saved.append(name)
    return presence(directory) | {"saved_files": saved}


def secret_file_status(directory) -> dict:
    """File presence only. The return value never includes secret bytes."""
    directory = directory if hasattr(directory, "joinpath") else __import__("pathlib").Path(directory)
    files = {}
    for name in ("entry-201.bin", "exit-202.bin", "agent-token.bin"):
        path = directory / name
        item = {"exists": path.is_file(), "readable": False, "bytes": None}
        if item["exists"]:
            try:
                item["bytes"] = path.stat().st_size
                with path.open("rb") as handle:
                    handle.read(0)
                item["readable"] = True
            except OSError:
                item = {"exists": True, "readable": False, "bytes": None}
        files[name] = item
    return {"files": files}


def presence(directory) -> dict:
    directory = directory if hasattr(directory, "joinpath") else __import__("pathlib").Path(directory)
    entry = load_credentials(directory / "entry-201.bin") if (directory / "entry-201.bin").exists() else {}
    exit_ = load_credentials(directory / "exit-202.bin") if (directory / "exit-202.bin").exists() else {}
    token = load_credentials(directory / "agent-token.bin") if (directory / "agent-token.bin").exists() else {}
    return {
        "entry_username_set": _nonempty(entry, "username"),
        "entry_password_set": _nonempty(entry, "password"),
        "exit_username_set": _nonempty(exit_, "username"),
        "exit_password_set": _nonempty(exit_, "password"),
        "agent_token_set": _nonempty(token, "token"),
    }


def restrict_to_system_and_admins(path) -> None:
    if os.name != "nt":
        return
    import subprocess

    target = str(path)
    ace = "(OI)(CI)F" if os.path.isdir(target) else "F"
    completed = subprocess.run(
        ["icacls", target, "/inheritance:r", "/grant:r", f"*S-1-5-18:{ace}", f"*S-1-5-32-544:{ace}"],
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        raise OSError("acl_update_failed")


def write_probe(directory) -> None:
    directory = directory if hasattr(directory, "mkdir") else __import__("pathlib").Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    marker = b'{"probe":"ok"}'
    (directory / "machine.bin").write_bytes(protect(marker, machine=True))
    (directory / "user.bin").write_bytes(protect(marker, machine=False))
    restrict_to_system_and_admins(directory)
    restrict_to_system_and_admins(directory / "machine.bin")
    restrict_to_system_and_admins(directory / "user.bin")


def main(argv: list[str]) -> None:
    command = argv[1] if len(argv) > 1 else ""
    if command == "save":
        payload = json.loads(sys.stdin.read() or "{}")
        flags = save_split_secrets(Path(argv[2]), payload)
        json.dump(flags, sys.stdout)
        return
    if command == "presence":
        json.dump(presence(Path(argv[2])), sys.stdout)
        return
    raise SystemExit("usage: credentials.py save|presence <directory>")


def read_probe(directory, result_path) -> None:
    directory = directory if hasattr(directory, "joinpath") else __import__("pathlib").Path(directory)
    result_path = result_path if hasattr(result_path, "write_text") else __import__("pathlib").Path(result_path)

    def readable(name: str) -> str:
        file_path = directory / name
        try:
            blob = file_path.read_bytes()
        except OSError:
            return "file_unreadable"
        try:
            return "ok" if unprotect(blob) == b'{"probe":"ok"}' else "mismatch"
        except Exception:
            return "decrypt_failed"

    result_path.write_text(
        json.dumps(
            {
                "account": os.environ.get("USERNAME") or "",
                "machine_scope": readable("machine.bin"),
                "current_user_scope": readable("user.bin"),
            }
        ),
        encoding="utf-8",
    )
    restrict_to_system_and_admins(result_path)
    import subprocess

    subprocess.run(
        ["icacls", str(result_path), "/grant", "*S-1-5-11:R"],
        check=False,
        capture_output=True,
        text=True,
    )


if __name__ == "__main__":
    main(sys.argv)
