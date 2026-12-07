"""Shift arithmetic for Asia/Tashkent attendance. Events themselves are never rewritten."""

from __future__ import annotations

from datetime import date, datetime, timedelta


def parse_hhmm(value: str) -> int:
    hour, minute = str(value).split(":")
    return int(hour) * 60 + int(minute)


def shift_end_offset(start_hhmm: str, end_hhmm: str) -> tuple[int, int, bool]:
    start = parse_hhmm(start_hhmm)
    end = parse_hhmm(end_hhmm)
    crosses = end <= start
    return start, end + (24 * 60 if crosses else 0), crosses


def punch_offset(shift_day: str, punch_day: str, punch_hhmm: str) -> int | None:
    delta = (date.fromisoformat(punch_day) - date.fromisoformat(shift_day)).days
    if delta not in (0, 1):
        return None
    return delta * 24 * 60 + parse_hhmm(punch_hhmm)


def pair_sessions(punches: list[dict]) -> tuple[list[tuple[int, int]], bool]:
    ordered = sorted(punches, key=lambda item: item["offset"])
    sessions: list[tuple[int, int]] = []
    open_in: int | None = None
    for punch in ordered:
        direction = punch.get("direction") or "unknown"
        if direction == "out" and open_in is not None:
            sessions.append((open_in, punch["offset"]))
            open_in = None
            continue
        if direction == "in" or direction == "unknown":
            if open_in is not None and direction == "unknown":
                sessions.append((open_in, punch["offset"]))
                open_in = None
                continue
            open_in = punch["offset"]
    return sessions, open_in is not None


def summarize_punches(punches: list[dict], shift: dict, *, excused: str = "") -> dict:
    """punches are {day, hhmm, direction}. shift uses start_hhmm, end_hhmm and grace fields."""
    start, end, crosses = shift_end_offset(shift["start_hhmm"], shift["end_hhmm"])
    kept = []
    for punch in punches:
        offset = punch_offset(shift["work_date"], punch["day"], punch["hhmm"])
        if offset is None or offset < start - 60 or offset > end + 60:
            continue
        kept.append({**punch, "offset": offset})
    offsets = [item["offset"] for item in kept]
    sessions, missing_checkout = pair_sessions(kept)
    worked = sum(max(0, stop - begin) for begin, stop in sessions)
    worked = max(0, worked - int(shift.get("break_minutes") or 0))
    first = min(offsets) if offsets else None
    last = max(offsets) if offsets else None
    grace = int(shift.get("grace_minutes") or 0)
    early_grace = int(shift.get("early_leave_grace_minutes") or 0)
    late = first is not None and first > start + grace
    early = last is not None and last < end - early_grace and not missing_checkout
    if excused in {"VACATION", "SICK", "TRIP", "REST"}:
        status = excused
    elif not offsets:
        status = "ABSENT"
    elif missing_checkout and not late:
        status = "MISSING_CHECKOUT"
    elif late and early:
        status = "LATE"
    elif late:
        status = "LATE"
    elif early:
        status = "EARLY_LEAVE"
    elif missing_checkout:
        status = "MISSING_CHECKOUT"
    else:
        status = "PRESENT"
    return {
        "status": status,
        "worked_minutes": worked,
        "late": late,
        "early_leave": early,
        "missing_checkout": missing_checkout,
        "sessions": len(sessions),
        "crosses_midnight": crosses,
        "excused": bool(excused),
        "counts_as_expected": excused not in {"VACATION", "SICK", "TRIP", "REST"},
        "counts_as_present": status in {"PRESENT", "LATE", "EARLY_LEAVE", "MISSING_CHECKOUT"},
    }


def iso_weekdays(value: str) -> set[int]:
    return {int(part) for part in str(value or "").split(",") if part.strip().isdigit()}


def is_workday(day: str, weekdays: str) -> bool:
    return date.fromisoformat(day).isoweekday() in iso_weekdays(weekdays)


def add_days(day: str, amount: int) -> str:
    return (date.fromisoformat(day) + timedelta(days=amount)).isoformat()


def parse_stamp(value: str) -> tuple[str, str]:
    """Accept YYYY-MM-DDTHH:MM with an optional offset and return Tashkent calendar parts."""
    text = value.replace("Z", "+00:00")
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(__import__("datetime").timezone(timedelta(hours=5)))
    return parsed.date().isoformat(), parsed.strftime("%H:%M")
