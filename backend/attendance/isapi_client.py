"""Digest ISAPI reader. Write and biometric requests are rejected before any network call."""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urlparse

log = logging.getLogger("attendance.isapi")

from attendance.isapi_contract import (
    BIOMETRIC_FIELDS,
    READ_GET_PREFIXES,
    READ_POST_PATHS,
    SECRET_FIELDS,
    WRITE_OR_BIOMETRIC_MARKERS,
)
from attendance.settings import AttendanceSettings


class IsapiRejected(RuntimeError):
    pass


def assert_read_only(method: str, path: str) -> str:
    method = method.upper()
    parsed = urlparse(path)
    clean = parsed.path or path
    lowered = clean.lower()
    if any(marker in lowered for marker in WRITE_OR_BIOMETRIC_MARKERS):
        raise IsapiRejected(f"blocked ISAPI path: {method} {clean}")
    if method == "POST" and clean in READ_POST_PATHS:
        return clean
    if method == "GET" and any(clean.startswith(prefix) for prefix in READ_GET_PREFIXES):
        return clean
    raise IsapiRejected(f"ISAPI path is not on the read allowlist: {method} {clean}")


def strip_sensitive(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: strip_sensitive(item)
            for key, item in value.items()
            if key not in BIOMETRIC_FIELDS and key not in SECRET_FIELDS
        }
    if isinstance(value, list):
        return [strip_sensitive(item) for item in value]
    return value


class HikvisionReader:
    """Small wrapper around an httpx-like client. Tests pass a fake."""

    def __init__(self, settings: AttendanceSettings, http: Any, device: Any = None):
        self.settings = settings
        self.http = http
        self.device = device

    def probe_device_info(self) -> dict:
        """GET-only identity check. Not used by sync, and not called in this session."""
        from attendance.isapi_contract import ENTRY_PROBE_GET

        return self.request_json("GET", ENTRY_PROBE_GET)

    def request_json(self, method: str, path: str, body: dict | None = None) -> dict:
        clean = assert_read_only(method, path)
        response = self.http.request(method.upper(), self._url(clean), json=body)
        self._raise_for_status(response, clean)
        payload = response.json() if response.content else {}
        if not isinstance(payload, dict):
            raise IsapiRejected("ISAPI JSON object expected")
        return strip_sensitive(payload)

    def request_bytes(self, path: str) -> tuple[bytes, str]:
        clean = assert_read_only("GET", path if path.startswith("/") else urlparse(path).path)
        response = self.http.request("GET", self._absolute(path, clean))
        self._raise_for_status(response, clean)
        content_type = (response.headers.get("content-type") or "application/octet-stream").split(";")[0].strip()
        if not content_type.startswith("image/"):
            raise IsapiRejected(f"picture response is not an image: {content_type}")
        return response.content, content_type

    def _host(self) -> str:
        device = self.device
        if device is not None and getattr(device, "host", ""):
            return device.host
        return self.settings.host

    def _origin(self) -> str:
        device = self.device
        protocol = getattr(device, "protocol", None) or "http"
        port = int(getattr(device, "port", None) or 80)
        if protocol not in {"http", "https"}:
            raise IsapiRejected("device protocol is not allowed")
        default_port = 443 if protocol == "https" else 80
        if port == default_port:
            return f"{protocol}://{self._host()}"
        return f"{protocol}://{self._host()}:{port}"

    def _url(self, path: str) -> str:
        return f"{self._origin()}{path}?format=json"

    def _absolute(self, original: str, clean_path: str) -> str:
        if original.startswith("http://") or original.startswith("https://"):
            parsed = urlparse(original)
            if parsed.hostname != self._host():
                raise IsapiRejected("picture URL points at a different host")
            return original
        return f"{self._origin()}{clean_path}"

    def _raise_for_status(self, response: Any, path: str) -> None:
        """Raise on the final HTTP status only.

        httpx DigestAuth consumes the challenge 401 and retries. The response
        object here is the second, authenticated result. A leftover 401 means
        authentication failed. An intermediate challenge is not an error.
        """
        status = int(getattr(response, "status_code", 0) or 0)
        device_id = getattr(getattr(self, "device", None), "device_id", "") or "-"
        detail = _safe_status_detail(response)
        log.info("isapi final device=%s path=%s status=%s", device_id, path, status)
        if status >= 400:
            extra = f" {detail}" if detail else ""
            raise IsapiRejected(f"ISAPI {path} returned {status} device={device_id}{extra}")


def _safe_status_detail(response: Any) -> str:
    """Hikvision status fields only. Never the body, headers, or credentials."""
    try:
        payload = response.json() if getattr(response, "content", None) else None
    except Exception:
        return ""
    if not isinstance(payload, dict):
        return ""
    parts = []
    for key in ("statusString", "subStatusCode"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            parts.append(f"{key}={value.strip()[:80]}")
    return " ".join(parts)
