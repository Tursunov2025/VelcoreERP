"""Asia/Tashkent windows for Hikvision AcsEvent. Empty times make the device return HTTP 400."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

TASHKENT = ZoneInfo("Asia/Tashkent")
OVERLAP = timedelta(minutes=2)
MAX_SPAN = timedelta(hours=24)
LOOKBACK = timedelta(hours=24)


def format_device_time(value: datetime) -> str:
    local = value.astimezone(TASHKENT).replace(microsecond=0)
    return local.strftime("%Y-%m-%dT%H:%M:%S+05:00")


def event_windows(now: datetime, last_event: datetime | None) -> list[tuple[str, str]]:
    """Cover from the last stored punch through now, in chunks the device accepts.

    A short overlap is included so a punch on the boundary is not skipped.
    Fingerprints stop that overlap from being stored twice. The device cursor
    is not moved here.
    """
    end = now.astimezone(TASHKENT).replace(microsecond=0)
    if last_event is None:
        start = end - LOOKBACK
    else:
        start = last_event.astimezone(TASHKENT).replace(microsecond=0) - OVERLAP
    if start >= end:
        start = end - OVERLAP
    windows: list[tuple[str, str]] = []
    cursor = start
    while cursor < end:
        chunk_end = min(cursor + MAX_SPAN, end)
        windows.append((format_device_time(cursor), format_device_time(chunk_end)))
        cursor = chunk_end
    return windows
