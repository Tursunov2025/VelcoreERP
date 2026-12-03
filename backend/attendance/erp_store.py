"""Persist read results onto the existing ERP users. This module never calls a device."""

from __future__ import annotations

import json
import re
import secrets
from datetime import datetime

from sqlalchemy.exc import IntegrityError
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
from auth.security import hash_password
from models import User, UserIdentityProfile
from services.audit import log_action


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _norm_name(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip().casefold())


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


def _get_or_create_link(db: Session, employee_no: str) -> AttendanceEmployeeLink:
    """Load the link row; on race UniqueViolation re-read instead of crashing."""
    existing = (
        db.query(AttendanceEmployeeLink)
        .filter(AttendanceEmployeeLink.hikvision_employee_no == employee_no)
        .one_or_none()
    )
    if existing is not None:
        return existing
    try:
        with db.begin_nested():
            link = AttendanceEmployeeLink(hikvision_employee_no=employee_no)
            db.add(link)
            db.flush()
            return link
    except IntegrityError:
        existing = (
            db.query(AttendanceEmployeeLink)
            .filter(AttendanceEmployeeLink.hikvision_employee_no == employee_no)
            .one_or_none()
        )
        if existing is None:
            raise
        return existing


def _name_matches(db: Session, employee_no: str, name: str) -> list[UserIdentityProfile]:
    needle = _norm_name(name)
    if not needle:
        return []
    rows = db.query(UserIdentityProfile).all()
    matches = []
    for profile in rows:
        if _norm_name(profile.full_name) != needle:
            continue
        profile_employee = str(profile.employee_id or "").strip()
        if profile_employee and profile_employee != employee_no:
            continue
        matches.append(profile)
    return matches


def match_employee(db: Session, employee_no: str, preferred_name: str = "") -> AttendanceEmployeeLink:
    employee_no = str(employee_no or "").strip()
    if not employee_no:
        raise ValueError("employee_no_missing")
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
    link_source = "auto_employee_id"
    review_reason = "ambiguous_employee_id" if len(matches) > 1 else "no_exact_employee_id"
    if len(matches) != 1:
        name = preferred_name
        if not name:
            profile = (
                db.query(AttendanceProfile)
                .filter(AttendanceProfile.hikvision_employee_no == employee_no)
                .one_or_none()
            )
            name = profile.name if profile else ""
        name_hits = _name_matches(db, employee_no, name)
        if len(name_hits) == 1:
            matches = name_hits
            link_source = "auto_full_name"
            review_reason = ""
        elif len(name_hits) > 1:
            review_reason = "ambiguous_full_name"
        elif name and review_reason == "no_exact_employee_id":
            review_reason = "named_but_unlinked"
    if len(matches) == 1:
        link = existing or _get_or_create_link(db, employee_no)
        link.user_id = matches[0].user_id
        link.link_source = link_source
        link.status = "linked"
        link.review_reason = ""
        if not str(matches[0].employee_id or "").strip():
            matches[0].employee_id = employee_no
        db.add(link)
        return link
    link = existing or _get_or_create_link(db, employee_no)
    link.status = "needs_review"
    link.link_source = ""
    link.review_reason = review_reason
    link.user_id = None
    db.add(link)
    return link


def confirm_link(db: Session, actor: str, user_id: int, employee_no: str) -> AttendanceEmployeeLink:
    user = db.query(User).filter(User.id == user_id).one_or_none()
    if user is None:
        raise ValueError("erp_user_missing")
    employee_no = str(employee_no or "").strip()
    if not employee_no:
        raise ValueError("employee_no_missing")
    link = _get_or_create_link(db, employee_no)
    previous = link.user_id
    link.user_id = user.id
    link.status = "linked"
    link.link_source = "hr_confirmed"
    link.review_reason = ""
    link.confirmed_by = actor
    link.confirmed_at = datetime.utcnow()
    db.add(link)
    db.flush()
    profile = (
        db.query(UserIdentityProfile)
        .filter(UserIdentityProfile.user_id == user.id)
        .one_or_none()
    )
    if profile is not None and not str(profile.employee_id or "").strip():
        profile.employee_id = employee_no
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
        try:
            with db.begin_nested():
                row = AttendanceProfile(hikvision_employee_no=employee_no)
                db.add(row)
                db.flush()
        except IntegrityError:
            row = (
                db.query(AttendanceProfile)
                .filter(AttendanceProfile.hikvision_employee_no == employee_no)
                .one()
            )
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
    if device_key:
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
    match_employee(db, employee_no, preferred_name=row.name or name)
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
    event_name = str(stamped.get("name") or "").strip()
    if employee_no and event_name:
        upsert_profile(
            db,
            device_key,
            {"employeeNo": employee_no, "name": event_name, "userType": stamped.get("userType") or ""},
        )
    link = match_employee(db, employee_no, preferred_name=event_name) if employee_no else None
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
    return row, True


def ensure_erp_employee(
    db: Session,
    actor: str,
    *,
    employee_no: str,
    full_name: str,
    department: str = "Kesish",
    role: str = "operator",
) -> tuple[User, bool]:
    """Create or reuse an ERP user via the existing users + identity profile models."""
    employee_no = str(employee_no or "").strip()
    full_name = str(full_name or "").strip()
    if not employee_no:
        raise ValueError("employee_no_missing")
    if not full_name:
        raise ValueError("full_name_missing")
    by_employee = (
        db.query(UserIdentityProfile)
        .filter(UserIdentityProfile.employee_id == employee_no)
        .all()
    )
    if len(by_employee) == 1:
        user = db.query(User).filter(User.id == by_employee[0].user_id).one()
        if not str(by_employee[0].full_name or "").strip():
            by_employee[0].full_name = full_name
        return user, False
    if len(by_employee) > 1:
        raise ValueError("ambiguous_employee_id")
    name_hits = _name_matches(db, employee_no, full_name)
    if len(name_hits) == 1:
        profile = name_hits[0]
        profile.employee_id = employee_no
        if not str(profile.full_name or "").strip():
            profile.full_name = full_name
        user = db.query(User).filter(User.id == profile.user_id).one()
        return user, False
    if len(name_hits) > 1:
        raise ValueError("ambiguous_full_name")
    username = f"hv{employee_no}"
    if db.query(User).filter(User.username == username).one_or_none():
        username = f"hv{employee_no}_{secrets.token_hex(2)}"
    user = User(
        username=username,
        password_hash=hash_password(secrets.token_urlsafe(18)),
        role=role,
        department=department or "Kesish",
        is_active=True,
    )
    db.add(user)
    db.flush()
    profile = UserIdentityProfile(user_id=user.id, full_name=full_name, employee_id=employee_no)
    db.add(profile)
    record_review(db, actor, "erp_user_created", "employee", employee_no, f"user_id={user.id}")
    log_action(
        db,
        actor,
        "attendance.erp_user_created",
        "user",
        user.id,
        _json({"employee_no": employee_no, "username": username, "full_name": full_name}),
    )
    return user, True


def reconcile_attendance_links(
    db: Session,
    actor: str = "reconcile",
    *,
    create_missing: bool = False,
    department: str = "Kesish",
) -> dict:
    """Fill missing profile names from events, rematch links, optionally create ERP users."""
    named_from_events = 0
    events = (
        db.query(AttendanceEvent)
        .filter(AttendanceEvent.hikvision_employee_no != "")
        .order_by(AttendanceEvent.id.desc())
        .all()
    )
    seen_employees: set[str] = set()
    for event in events:
        employee_no = str(event.hikvision_employee_no or "").strip()
        if not employee_no or employee_no in seen_employees:
            continue
        seen_employees.add(employee_no)
        try:
            payload = json.loads(event.raw_json or "{}")
        except json.JSONDecodeError:
            payload = {}
        name = str(payload.get("name") or "").strip()
        if not name:
            continue
        profile = (
            db.query(AttendanceProfile)
            .filter(AttendanceProfile.hikvision_employee_no == employee_no)
            .one_or_none()
        )
        if profile is None or not str(profile.name or "").strip():
            upsert_profile(db, event.source_device_id or "", {"employeeNo": employee_no, "name": name})
            named_from_events += 1

    before = {
        "linked": db.query(AttendanceEmployeeLink).filter(AttendanceEmployeeLink.status == "linked").count(),
        "needs_review": db.query(AttendanceEmployeeLink).filter(AttendanceEmployeeLink.status == "needs_review").count(),
    }
    rematched = 0
    created_users = 0
    still_manual: list[dict] = []
    for profile in db.query(AttendanceProfile).order_by(AttendanceProfile.hikvision_employee_no).all():
        employee_no = profile.hikvision_employee_no
        before_link = (
            db.query(AttendanceEmployeeLink)
            .filter(AttendanceEmployeeLink.hikvision_employee_no == employee_no)
            .one_or_none()
        )
        before_status = before_link.status if before_link else ""
        link = match_employee(db, employee_no, preferred_name=profile.name or "")
        if create_missing and link.status != "linked" and str(profile.name or "").strip():
            try:
                user, created = ensure_erp_employee(
                    db,
                    actor,
                    employee_no=employee_no,
                    full_name=profile.name,
                    department=department,
                )
                created_users += int(created)
                link = confirm_link(db, actor, user.id, employee_no)
            except ValueError as exc:
                still_manual.append(
                    {
                        "hikvision_employee_no": employee_no,
                        "name": profile.name or "",
                        "review_reason": str(exc),
                    }
                )
                continue
        if before_status != "linked" and link.status == "linked":
            rematched += 1
        if link.status != "linked":
            still_manual.append(
                {
                    "hikvision_employee_no": employee_no,
                    "name": profile.name or "",
                    "review_reason": link.review_reason or "",
                }
            )

    # Employees seen only in events without profiles
    for employee_no in sorted(seen_employees):
        if db.query(AttendanceProfile).filter(AttendanceProfile.hikvision_employee_no == employee_no).one_or_none():
            continue
        link = match_employee(db, employee_no)
        if link.status != "linked":
            still_manual.append(
                {
                    "hikvision_employee_no": employee_no,
                    "name": "",
                    "review_reason": link.review_reason or "profile_not_found",
                }
            )

    after = {
        "linked": db.query(AttendanceEmployeeLink).filter(AttendanceEmployeeLink.status == "linked").count(),
        "needs_review": db.query(AttendanceEmployeeLink).filter(AttendanceEmployeeLink.status == "needs_review").count(),
    }
    # de-dupe manual list by employee_no keeping first reason
    unique_manual = {}
    for row in still_manual:
        unique_manual.setdefault(row["hikvision_employee_no"], row)
    return {
        "named_from_events": named_from_events,
        "rematched": rematched,
        "created_users": created_users,
        "before": before,
        "after": after,
        "manual_remaining": list(unique_manual.values()),
        "manual_count": len(unique_manual),
    }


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
