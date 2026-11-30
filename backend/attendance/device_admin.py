"""Editable device settings. Passwords stay encrypted and off public responses."""

from __future__ import annotations

import ipaddress
import os
import re
from datetime import datetime
from urllib.parse import urlparse

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy.orm import Session

from attendance.isapi_client import assert_read_only
from attendance.isapi_contract import ENTRY_PROBE_GET
from attendance.models import AttendanceDevice
from services.audit import log_action

PRIVATE_NETWORKS = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
)
_MODEL_XML = re.compile(r"<model>([^<]{1,64})</model>", re.IGNORECASE)
_FIRMWARE_XML = re.compile(r"<firmwareVersion>([^<]{1,64})</firmwareVersion>", re.IGNORECASE)


class DeviceSettingsError(ValueError):
    pass


def validate_endpoint(ip: str, port: int, protocol: str, probe_path: str) -> None:
    candidate = (ip or "").strip()
    if "://" in candidate or "/" in candidate or "@" in candidate or candidate != candidate.strip():
        raise DeviceSettingsError("device_address_rejected")
    try:
        address = ipaddress.ip_address(candidate)
    except ValueError as exc:
        raise DeviceSettingsError("device_address_rejected") from exc
    if address.version != 4 or not any(address in network for network in PRIVATE_NETWORKS):
        raise DeviceSettingsError("device_address_rejected")
    if not isinstance(port, int) or not 1 <= port <= 65535:
        raise DeviceSettingsError("device_port_rejected")
    if protocol not in {"http", "https"}:
        raise DeviceSettingsError("device_protocol_rejected")
    path = urlparse(probe_path or "").path
    if path != (probe_path or "") or path != ENTRY_PROBE_GET:
        raise DeviceSettingsError("device_probe_rejected")
    assert_read_only("GET", path)


def _fernet() -> Fernet:
    key = os.getenv("ATTENDANCE_DEVICE_CREDENTIAL_KEY") or ""
    if not key:
        raise DeviceSettingsError("credential_key_missing")
    try:
        return Fernet(key.encode("utf-8"))
    except (ValueError, TypeError) as exc:
        raise DeviceSettingsError("credential_key_missing") from exc


def encrypt_secret(value: str) -> str:
    if not value:
        return ""
    return _fernet().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt_secret(value: str) -> str:
    if not value:
        return ""
    try:
        return _fernet().decrypt(value.encode("ascii")).decode("utf-8")
    except (InvalidToken, DeviceSettingsError, ValueError):
        return ""


def public_device(row: AttendanceDevice) -> dict:
    return {
        "device_key": row.device_key,
        "name": row.name or "",
        "role": row.role,
        "ip": row.ip,
        "port": row.port or 80,
        "protocol": row.protocol or "http",
        "probe_path": row.probe_path or ENTRY_PROBE_GET,
        "enabled": bool(row.enabled),
        "sync_interval_seconds": row.sync_interval_seconds or 60,
        "model": row.model or "",
        "firmware": row.firmware or "",
        "auth_state": row.auth_state or "",
        "connection_status": row.connection_status or "never",
        "sync_status": row.last_status or "never",
        "last_error": row.last_error or "",
        "last_sync_at": row.last_sync_at.isoformat() if row.last_sync_at else None,
        "last_contact_at": row.last_contact_at.isoformat() if row.last_contact_at else None,
        "username_configured": bool(row.username_encrypted),
        "password_configured": bool(row.password_encrypted),
    }


def manage_device(row: AttendanceDevice) -> dict:
    payload = public_device(row)
    payload["username"] = decrypt_secret(row.username_encrypted or "")
    return payload


def agent_device(row: AttendanceDevice) -> dict:
    payload = public_device(row)
    payload["username"] = decrypt_secret(row.username_encrypted or "")
    payload["password"] = decrypt_secret(row.password_encrypted or "")
    return payload


def update_device(db: Session, username: str, row: AttendanceDevice, changes: dict) -> dict:
    role = changes.get("role") or row.role
    if role not in {"entry", "exit"}:
        raise DeviceSettingsError("device_role_rejected")
    interval = int(changes.get("sync_interval_seconds") or row.sync_interval_seconds or 60)
    if interval < 15 or interval > 3600:
        raise DeviceSettingsError("device_interval_rejected")
    ip = str(changes.get("ip") or row.ip).strip()
    port = int(changes.get("port") or row.port or 80)
    protocol = str(changes.get("protocol") or row.protocol or "http")
    probe_path = str(changes.get("probe_path") or row.probe_path or ENTRY_PROBE_GET)
    validate_endpoint(ip, port, protocol, probe_path)
    next_username = changes.get("username")
    next_password = changes.get("password") or ""
    if next_username is not None or next_password:
        if next_username is not None:
            row.username_encrypted = encrypt_secret(str(next_username))
        if next_password:
            row.password_encrypted = encrypt_secret(str(next_password))
    row.name = str(changes.get("name") or "")[:120]
    row.role = role
    row.ip = ip
    row.port = port
    row.protocol = protocol
    row.probe_path = probe_path
    row.enabled = bool(changes.get("enabled", True))
    row.sync_interval_seconds = interval
    log_action(
        db,
        username,
        "attendance.device_updated",
        "attendance_device",
        row.id,
        f'{{"device_key":"{row.device_key}","ip":"{row.ip}","port":{row.port},"protocol":"{row.protocol}","role":"{row.role}","enabled":{str(bool(row.enabled)).lower()}}}',
    )
    return public_device(row)


def origin_for(row: AttendanceDevice) -> str:
    validate_endpoint(row.ip, int(row.port or 80), row.protocol or "http", row.probe_path or ENTRY_PROBE_GET)
    port = int(row.port or 80)
    protocol = row.protocol or "http"
    if (protocol == "https" and port == 443) or (protocol == "http" and port == 80):
        return f"{protocol}://{row.ip}"
    return f"{protocol}://{row.ip}:{port}"


def probe_device(db: Session, row: AttendanceDevice, http) -> dict:
    if not row.enabled:
        row.connection_status = "disabled"
        row.last_error = "device_disabled"
        return public_device(row)
    url = f"{origin_for(row)}{row.probe_path or ENTRY_PROBE_GET}?format=json"
    response = http.request("GET", url)
    status = getattr(response, "status_code", 0)
    row.last_contact_at = datetime.utcnow()
    if status >= 400:
        row.connection_status = "error"
        row.last_error = f"http_{status}"
        return public_device(row)
    content = getattr(response, "content", b"") or b""
    payload = {}
    if hasattr(response, "json"):
        try:
            parsed = response.json()
            payload = parsed if isinstance(parsed, dict) else {}
        except Exception:
            payload = {}
    model, firmware = _identity(content, payload)
    if model:
        row.model = model
    if firmware:
        row.firmware = firmware
    row.connection_status = "online"
    row.last_error = ""
    return public_device(row)


def _identity(content: bytes, payload: dict) -> tuple[str, str]:
    if isinstance(payload, dict) and payload:
        model = str(payload.get("model") or payload.get("deviceName") or "")[:64]
        firmware = str(payload.get("firmwareVersion") or payload.get("firmware") or "")[:64]
        if model or firmware:
            return model, firmware
    text_body = content.decode("utf-8", errors="ignore")
    model_match = _MODEL_XML.search(text_body)
    firmware_match = _FIRMWARE_XML.search(text_body)
    return (
        model_match.group(1)[:64] if model_match else "",
        firmware_match.group(1)[:64] if firmware_match else "",
    )
