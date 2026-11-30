"""Turn a raw access event into a direction without dropping the original status."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

TASHKENT = ZoneInfo("Asia/Tashkent")

_IN = {"checkin", "in", "entry", "come", "overtimein", "breakin"}
_OUT = {"checkout", "out", "exit", "go", "overtimeout", "breakout"}
_COMBINED_MARKERS = ("or",)


def _token(value: object) -> str:
    return str(value or "").strip().lower().replace("_", "").replace("-", "").replace(" ", "")


def verification_kind(raw: object) -> str:
    """Keep combined modes combined. cardOrFaceOrFp is not a face event."""
    token = _token(raw)
    if not token:
        return "raw"
    if any(marker in token for marker in _COMBINED_MARKERS):
        return "combined"
    if token in {"face", "faceonly"}:
        return "face"
    if token in {"card", "cardonly"}:
        return "card"
    if token in {"fp", "fingerprint", "finger", "fingeronly"}:
        return "fingerprint"
    return "raw"


def classify_direction(device_role: str, attendance_status: object) -> dict:
    raw = "" if attendance_status is None else str(attendance_status).strip()
    token = _token(raw)
    role_direction = {"entry": "in", "exit": "out"}.get(device_role, "unknown")
    if token in _IN:
        status_direction = "in"
    elif token in _OUT:
        status_direction = "out"
    else:
        status_direction = ""

    if not raw:
        return {
            "direction": role_direction,
            "direction_source": "device_role",
            "review_flag": "needs_shift_calculation",
            "shift_calculation_pending": True,
            "attendance_status_raw": raw,
        }
    if status_direction and status_direction != role_direction:
        return {
            "direction": role_direction,
            "direction_source": "device_role",
            "review_flag": "status_conflicts_with_device",
            "shift_calculation_pending": True,
            "attendance_status_raw": raw,
        }
    if status_direction:
        return {
            "direction": status_direction,
            "direction_source": "attendance_status",
            "review_flag": "",
            "shift_calculation_pending": False,
            "attendance_status_raw": raw,
        }
    return {
        "direction": role_direction,
        "direction_source": "device_role",
        "review_flag": "unrecognized_attendance_status",
        "shift_calculation_pending": True,
        "attendance_status_raw": raw,
    }


def parse_event_time(value: object) -> datetime:
    """Device clocks are Asia/Tashkent. A timestamp without a zone stays on that clock."""
    text = str(value or "").strip()
    if not text:
        raise ValueError("event time is empty")
    if text.endswith("Z"):
        parsed = datetime.fromisoformat(text[:-1] + "+00:00")
    else:
        parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=TASHKENT)
    return parsed.astimezone(TASHKENT)
