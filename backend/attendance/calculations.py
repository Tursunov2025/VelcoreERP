"""Shift totals are calculated from stored events. They do not rewrite those events."""

from __future__ import annotations

from collections import defaultdict

from sqlalchemy.orm import Session

from attendance.models import AttendanceEmployeeLink, AttendanceEvent, AttendanceShiftRule


def active_shift(db: Session) -> AttendanceShiftRule | None:
    return (
        db.query(AttendanceShiftRule)
        .filter(AttendanceShiftRule.active.is_(True))
        .order_by(AttendanceShiftRule.id)
        .first()
    )


def _minutes(hhmm: str) -> int:
    hour, minute = hhmm.split(":")
    return int(hour) * 60 + int(minute)


def day_rows(db: Session, day: str) -> dict:
    shift = active_shift(db)
    start = _minutes(shift.start_hhmm) if shift else 9 * 60
    events = (
        db.query(AttendanceEvent)
        .filter(AttendanceEvent.event_date_tashkent == day)
        .order_by(AttendanceEvent.event_time_tashkent, AttendanceEvent.id)
        .all()
    )
    grouped: dict[str, list[AttendanceEvent]] = defaultdict(list)
    for event in events:
        grouped[event.hikvision_employee_no].append(event)
    people = []
    late = []
    absent = []
    links = {link.hikvision_employee_no: link for link in db.query(AttendanceEmployeeLink).all()}
    seen = set(grouped)
    for employee_no, rows in grouped.items():
        punches = [_punch(row) for row in rows]
        first_in = next((row for row in rows if row.direction == "in"), None)
        person = {
            "hikvision_employee_no": employee_no,
            "user_id": links.get(employee_no).user_id if links.get(employee_no) else None,
            "punches": punches,
        }
        people.append(person)
        if first_in:
            clock = _minutes(first_in.event_time_tashkent[11:16])
            if clock > start:
                late.append({**person, "late_minutes": clock - start, "first_in": first_in.event_time_tashkent})
        elif any(row.direction == "out" for row in rows):
            person["review_flag"] = "exit_without_entry"
        else:
            absent.append(person)
    for employee_no, link in links.items():
        if employee_no in seen or link.status != "linked":
            continue
        item = {"hikvision_employee_no": employee_no, "user_id": link.user_id, "punches": []}
        absent.append(item)
        people.append(item)
    return {"date": day, "timezone": "Asia/Tashkent", "shift_start": shift.start_hhmm if shift else "09:00", "people": people, "late": late, "absent": absent}


def timesheet(db: Session, month: str) -> dict:
    year, month_number = (int(part) for part in month.split("-", 1))
    start = f"{year:04d}-{month_number:02d}-01"
    if month_number == 12:
        end = f"{year + 1:04d}-01-01"
    else:
        end = f"{year:04d}-{month_number + 1:02d}-01"
    events = (
        db.query(AttendanceEvent)
        .filter(
            AttendanceEvent.event_date_tashkent >= start,
            AttendanceEvent.event_date_tashkent < end,
        )
        .order_by(AttendanceEvent.event_time_tashkent, AttendanceEvent.id)
        .all()
    )
    sheet: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for event in events:
        sheet[event.hikvision_employee_no][event.event_date_tashkent].append(_punch(event))
    return {
        "month": month,
        "timezone": "Asia/Tashkent",
        "employees": [
            {"hikvision_employee_no": employee_no, "days": days}
            for employee_no, days in sorted(sheet.items())
        ],
    }


def _punch(event: AttendanceEvent) -> dict:
    return {
        "id": event.id,
        "time": event.event_time_tashkent,
        "direction": event.direction,
        "direction_source": event.direction_source,
        "source_device_id": event.source_device_id,
        "device_ip": event.device_ip,
        "device_role": event.device_role,
        "serial_no": event.serial_no,
        "attendance_status_raw": event.attendance_status_raw,
        "verification_kind": event.verification_kind,
        "verification_raw": event.verification_raw,
        "review_flag": event.review_flag,
        "picture_sha": event.picture_sha,
        "picture_stored": False,
    }
