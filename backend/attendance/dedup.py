"""Event identity. The same serialNo on two terminals is two events."""

from __future__ import annotations

import hashlib
import json


def event_fingerprint(event: dict) -> str:
    canonical = {
        "device": event.get("source_device_id") or event.get("device_ip") or "",
        "serial": event.get("serialNo"),
        "time": event.get("time"),
        "employee": event.get("employeeNoString") or event.get("employeeNo"),
        "card": event.get("cardNo") or "",
        "minor": event.get("minor"),
        "major": event.get("major"),
    }
    raw = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def photo_fingerprint(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()
