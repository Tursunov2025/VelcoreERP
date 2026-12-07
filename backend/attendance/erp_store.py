"""Persist read results onto the existing ERP users. This module never calls a device."""

from __future__ import annotations

import json
from datetime import datetime

from sqlalchemy.orm import Session

from attendance.classify import classify_direction, parse_event_time, verification_kind
from attendance.dedup import event_fingerprint
from attendance.isapi_client import strip_sensitive
from attendance.models import (
    AttendanceAgentReport,
    AttendanceCard,
    AttendanceDevice,
    AttendanceEmployeeLink,
    AttendanceEvent,
    AttendancePhoto,
    AttendanceProfile,
    AttendanceReview,
)
from models import User, UserIdentityProfile
from services.audit import log_action


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def record_review(db: Session, actor: str, action: str, entity_type: str, entity_key: str, details: str) -> None:
    db.add(
        AttendanceReview(
            actor=actor,
            action=action,
            entity_type=entity_type,
            entity_key=entity_key,
            details=details[:1000],
        )
    )


def match_employee(db: Session, employee_no: str) -> AttendanceEmployeeLink:
    existing = (
        db.query(AttendanceEmployeeLink)
        .filter(AttendanceEmployeeLink.hikvision_employee_no == employee_no)
        .one_or_none()
    )
    if existing and existing.status == "linked" and existing.user_id:
        return existing
    matches = (
        db.query(UserIdentityProfile)
        .filter(UserIdentityProfile.employee_id == employee_no)
        .all()
    )
    if len(matches) == 1:
        link = existing or AttendanceEmployeeLink(hikvision_employee_no=employee_no)
        link.user_id = matches[0].user_id
        link.link_source = "auto_employee_id"
        link.status = "linked"
        link.review_reason = ""
        db.add(link)
        return link
    link = existing or AttendanceEmployeeLink(hikvision_employee_no=employee_no)
    link.status = "needs_review"
    link.link_source = ""
    link.review_reason = "ambiguous_employee_id" if len(matches) > 1 else "no_exact_employee_id"
    if len(matches) != 1:
        link.user_id = None
    db.add(link)
    return link


def confirm_link(db: Session, actor: str, user_id: int, employee_no: str) -> AttendanceEmployeeLink:
    user = db.query(User).filter(User.id == user_id).one_or_none()
    if user is None:
        raise ValueError("erp_user_missing")
    other = (
        db.query(AttendanceEmployeeLink)
        .filter(AttendanceEmployeeLink.hikvision_employee_no == employee_no)
        .one_or_none()
    )
    link = other or AttendanceEmployeeLink(hikvision_employee_no=employee_no)
    previous = link.user_id
    link.user_id = user.id
    link.status = "linked"
    link.link_source = "hr_confirmed"
    link.review_reason = ""
    link.confirmed_by = actor
    link.confirmed_at = datetime.utcnow()
    db.add(link)
    db.flush()
    record_review(db, actor, "link_confirmed", "employee", employee_no, f"user_id={user.id}")
    log_action(
        db,
        actor,
        "attendance.link_confirmed",
        "attendance_employee_link",
        link.id,
        _json({"employee_no": employee_no, "user_id": user.id, "previous_user_id": previous}),
    )
    return link


def upsert_profile(db: Session, device_key: str, profile: dict) -> AttendanceProfile:
    clean = strip_sensitive(profile)
    employee_no = str(clean.get("employeeNo") or "")
    if not employee_no:
        raise ValueError("employee_no_missing")
    row = (
        db.query(AttendanceProfile)
        .filter(AttendanceProfile.hikvision_employee_no == employee_no)
        .one_or_none()
    )
    if row is None:
        row = AttendanceProfile(hikvision_employee_no=employee_no)
        db.add(row)
    name = str(clean.get("name") or "")
    if row.name and name and row.name != name:
        row.name_conflict = True
        record_review(
            db,
            "agent",
            "profile_name_conflict",
            "profile",
            employee_no,
            "names differ between devices",
        )
    elif name:
        row.name = name
    if clean.get("userType"):
        row.user_type = str(clean.get("userType"))
    if "Valid" in clean:
        row.valid_json = _json(clean.get("Valid"))
    extra = {
        key: value
        for key, value in clean.items()
        if key not in {"employeeNo", "name", "userType", "Valid", "cards", "profile_picture_url"}
    }
    row.extra_json = _json(extra)
    seen = {item for item in (row.seen_device_keys or "").split(",") if item}
    seen.add(device_key)
    row.seen_device_keys = ",".join(sorted(seen))
    picture = str(clean.get("profile_picture_url") or "")
    if picture and not row.profile_photo_sha:
        row.profile_photo_sha = ""
    for card in clean.get("cards") or []:
        card_no = str(card.get("cardNo") or "")
        if not card_no:
            continue
        existing = (
            db.query(AttendanceCard)
            .filter(
                AttendanceCard.hikvision_employee_no == employee_no,
                AttendanceCard.card_no == card_no,
                AttendanceCard.device_key == device_key,
            )
            .one_or_none()
        )
        if existing is None:
            existing = AttendanceCard(
                hikvision_employee_no=employee_no,
                card_no=card_no,
                device_key=device_key,
            )
            db.add(existing)
        existing.card_type = str(card.get("cardType") or "")
        existing.card_status = str(card.get("cardStatus") or card.get("status") or "")
    match_employee(db, employee_no)
    return row


def remember_event(db: Session, event: dict, device_key: str, device_ip: str, device_role: str) -> tuple[AttendanceEvent | None, bool]:
    stamped = dict(strip_sensitive(event))
    stamped["source_device_id"] = device_key
    stamped["device_ip"] = device_ip
    stamped["device_role"] = device_role
    direction = classify_direction(device_role, stamped.get("attendanceStatus") or stamped.get("attendance_status_raw"))
    if "direction" not in event:
        stamped.update(direction)
    else:
        stamped.setdefault("attendance_status_raw", direction["attendance_status_raw"])
    verify = stamped.get("verification_raw") or stamped.get("currentVerifyMode") or stamped.get("verifyMode")
    stamped["verification_raw"] = "" if verify is None else str(verify)
    stamped["verification_kind"] = stamped.get("verification_kind") or verification_kind(verify)
    fingerprint = event_fingerprint(stamped)
    existing = db.query(AttendanceEvent).filter(AttendanceEvent.fingerprint == fingerprint).one_or_none()
    if existing:
        return existing, False
    serial = stamped.get("serialNo")
    if serial is not None:
        same_serial = (
            db.query(AttendanceEvent)
            .filter(AttendanceEvent.source_device_id == device_key, AttendanceEvent.serial_no == int(serial))
            .one_or_none()
        )
        if same_serial:
            return same_serial, False
    local = parse_event_time(stamped.get("time") or stamped.get("event_time_tashkent"))
    employee_no = str(stamped.get("employeeNoString") or stamped.get("employeeNo") or "")
    link = match_employee(db, employee_no) if employee_no else None
    row = AttendanceEvent(
        fingerprint=fingerprint,
        source_device_id=device_key,
        device_ip=device_ip,
        device_role=device_role,
        serial_no=int(serial) if serial is not None else None,
        hikvision_employee_no=employee_no,
        user_id=link.user_id if link and link.status == "linked" else None,
        event_time_tashkent=local.strftime("%Y-%m-%d %H:%M:%S"),
        event_date_tashkent=local.strftime("%Y-%m-%d"),
        major=stamped.get("major"),
        minor=stamped.get("minor"),
        verification_raw=stamped["verification_raw"][:80],
        verification_kind=stamped["verification_kind"],
        attendance_status_raw=str(stamped.get("attendance_status_raw") or "")[:80],
        direction=stamped.get("direction") or direction["direction"],
        direction_source=stamped.get("direction_source") or direction["direction_source"],
        review_flag=str(stamped.get("review_flag") or direction["review_flag"])[:80],
        shift_calculation_pending=bool(stamped.get("shift_calculation_pending", direction["shift_calculation_pending"])),
        raw_json=_json(stamped),
    )
    db.add(row)
    if row.review_flag:
        record_review(db, "agent", row.review_flag, "event", fingerprint[:16], f"{device_key} serial={serial}")
    seen_name = str(stamped.get("name") or stamped.get("employeeName") or "")
    from hr.service import note_attendance_event
    note_attendance_event(db, row, seen_name)
    return row, True


def remember_photo_meta(
    db: Session,
    *,
    sha256: str,
    kind: str,
    event_fingerprint_value: str = "",
    employee_no: str = "",
    mime: str = "",
    size: int = 0,
    stored: bool = False,
    storage_reason: str = "photo_persist_disabled",
) -> tuple[AttendancePhoto, bool]:
    existing = db.query(AttendancePhoto).filter(AttendancePhoto.sha256 == sha256).one_or_none()
    if existing:
        if event_fingerprint_value and not existing.event_fingerprint:
            existing.event_fingerprint = event_fingerprint_value
        return existing, False
    row = AttendancePhoto(
        sha256=sha256,
        kind=kind,
        event_fingerprint=event_fingerprint_value,
        hikvision_employee_no=employee_no,
        mime=mime,
        size=size,
        stored=stored,
        storage_reason=storage_reason,
    )
    db.add(row)
    if kind == "event" and event_fingerprint_value:
        event = db.query(AttendanceEvent).filter(AttendanceEvent.fingerprint == event_fingerprint_value).one_or_none()
        if event and not event.picture_sha:
            event.picture_sha = sha256
    if kind == "profile" and employee_no:
        profile = (
            db.query(AttendanceProfile)
            .filter(AttendanceProfile.hikvision_employee_no == employee_no)
            .one_or_none()
        )
        if profile:
            profile.profile_photo_sha = sha256
            profile.profile_photo_stored = stored
    return row, True


def report_agent(
    db: Session,
    *,
    device_key: str,
    host: str,
    role: str,
    status: str,
    last_error: str = "",
    details: dict | None = None,
) -> None:
    row = db.query(AttendanceAgentReport).filter(AttendanceAgentReport.device_key == device_key).one_or_none()
    if row is None:
        row = AttendanceAgentReport(device_key=device_key)
        db.add(row)
    row.host = host
    row.role = role
    row.status = status
    row.last_error = last_error[:500]
    row.reported_at = datetime.utcnow()
    row.details_json = _json(details or {})
    device = db.query(AttendanceDevice).filter(AttendanceDevice.device_key == device_key).one_or_none()
    if device:
        device.last_status = status
        device.last_error = last_error[:500]
        device.last_sync_at = datetime.utcnow()
        device.ip = host or device.ip
        device.role = role or device.role
    if last_error:
        record_review(db, "agent", "sync_error", "device", device_key, last_error[:500])


def list_erp_users(db: Session) -> list[dict]:
    rows = (
        db.query(User, UserIdentityProfile)
        .outerjoin(UserIdentityProfile, UserIdentityProfile.user_id == User.id)
        .filter(User.is_active.is_(True))
        .order_by(User.username)
        .all()
    )
    return [
        {
            "id": user.id,
            "username": user.username,
            "full_name": profile.full_name if profile else "",
            "employee_id": profile.employee_id if profile else "",
        }
        for user, profile in rows
    ]
