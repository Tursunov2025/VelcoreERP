"""Attendance API. Reads ERP rows only; it does not open a connection to Hikvision."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from attendance.agent_token import accept_bearer, create_token, revoke_token, rotate_token, status_view
from attendance.device_admin import (
    DeviceSettingsError,
    agent_device,
    manage_device,
    probe_device,
    public_device,
    update_device,
)
from attendance.devices import ENTRY_DEVICE_ID, EXIT_DEVICE_ID
from attendance.calculations import day_rows, timesheet
from attendance.erp_store import (
    confirm_link,
    list_erp_users,
    reconcile_attendance_links,
    remember_event,
    remember_photo_meta,
    report_agent,
    upsert_profile,
)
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
from attendance.settings import AttendanceSettings
from auth.deps import get_current_user
from database import get_db
from models import User
from services.permissions import user_has_permission

router = APIRouter(prefix="/attendance", tags=["attendance"])
TASHKENT = ZoneInfo("Asia/Tashkent")


class LinkBody(BaseModel):
    user_id: int
    hikvision_employee_no: str


class ReconcileBody(BaseModel):
    create_missing: bool = False
    department: str = "Kesish"


class AgentReportBody(BaseModel):
    device_key: str
    host: str = ""
    role: str = ""
    status: str
    last_error: str = ""
    details: dict = {}


class DeviceUpdateBody(BaseModel):
    name: str = ""
    role: str
    ip: str
    port: int = 80
    protocol: str = "http"
    username: str = ""
    password: str = ""
    probe_path: str = "/ISAPI/System/deviceInfo"
    enabled: bool = True
    sync_interval_seconds: int = 60


class AgentIngestBody(BaseModel):
    device_key: str
    host: str
    role: str
    profiles: list[dict] = []
    events: list[dict] = []
    photos: list[dict] = []


def _view(db: Session, user: User) -> None:
    if user.role == "admin" or user_has_permission(db, user, "attendance_view"):
        return
    raise HTTPException(status_code=403, detail="Permission required: attendance_view")


def _manage(db: Session, user: User) -> None:
    if user.role == "admin" or user_has_permission(db, user, "attendance_manage"):
        return
    raise HTTPException(status_code=403, detail="Permission required: attendance_manage")


def _agent(
    token: str | None = Header(default=None, alias="X-Attendance-Agent-Token"),
    db: Session = Depends(get_db),
) -> None:
    if not accept_bearer(db, token or ""):
        raise HTTPException(status_code=401, detail="Agent token rejected")


def _today() -> str:
    return datetime.now(TASHKENT).strftime("%Y-%m-%d")


@router.get("/status")
def status(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _view(db, user)
    settings = AttendanceSettings.from_env().public_view()
    devices = [
        public_device(row)
        for row in db.query(AttendanceDevice).order_by(AttendanceDevice.device_key).all()
    ]
    return {"settings": settings, "devices": devices, "timezone": "Asia/Tashkent"}


@router.get("/employees")
def employees(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _view(db, user)
    profiles = db.query(AttendanceProfile).order_by(AttendanceProfile.name).all()
    links = {row.hikvision_employee_no: row for row in db.query(AttendanceEmployeeLink).all()}
    cards = db.query(AttendanceCard).all()
    by_employee: dict[str, list] = {}
    for card in cards:
        by_employee.setdefault(card.hikvision_employee_no, []).append(
            {
                "card_no": card.card_no,
                "card_type": card.card_type,
                "card_status": card.card_status,
                "device_key": card.device_key,
            }
        )
    return {
        "employees": [
            {
                "hikvision_employee_no": row.hikvision_employee_no,
                "name": row.name,
                "user_type": row.user_type,
                "valid": row.valid_json,
                "seen_device_keys": row.seen_device_keys,
                "name_conflict": row.name_conflict,
                "profile_photo_sha": row.profile_photo_sha,
                "profile_photo_stored": bool(row.profile_photo_stored),
                "link_status": links.get(row.hikvision_employee_no).status if links.get(row.hikvision_employee_no) else "needs_review",
                "user_id": links.get(row.hikvision_employee_no).user_id if links.get(row.hikvision_employee_no) else None,
                "review_reason": links.get(row.hikvision_employee_no).review_reason if links.get(row.hikvision_employee_no) else "",
                "cards": by_employee.get(row.hikvision_employee_no, []),
            }
            for row in profiles
        ]
    }


@router.get("/erp-users")
def erp_users(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _manage(db, user)
    return {"users": list_erp_users(db)}


@router.post("/links")
def create_link(body: LinkBody, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _manage(db, user)
    try:
        link = confirm_link(db, user.username, body.user_id, body.hikvision_employee_no.strip())
        db.commit()
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"hikvision_employee_no": link.hikvision_employee_no, "user_id": link.user_id, "status": link.status}


@router.post("/links/reconcile")
def reconcile_links(body: ReconcileBody, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Fill names from events, rematch ERP users, optionally create missing employees."""
    _manage(db, user)
    try:
        result = reconcile_attendance_links(
            db,
            user.username,
            create_missing=bool(body.create_missing),
            department=str(body.department or "Kesish"),
        )
        db.commit()
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return result


@router.get("/today")
def today(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _view(db, user)
    return day_rows(db, _today())


@router.get("/events")
def events(day: str = "", db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _view(db, user)
    query = db.query(AttendanceEvent).order_by(AttendanceEvent.event_time_tashkent.desc(), AttendanceEvent.id.desc())
    if day:
        query = query.filter(AttendanceEvent.event_date_tashkent == day)
    rows = query.limit(500).all()
    return {
        "events": [
            {
                "id": row.id,
                "time": row.event_time_tashkent,
                "hikvision_employee_no": row.hikvision_employee_no,
                "user_id": row.user_id,
                "direction": row.direction,
                "direction_source": row.direction_source,
                "source_device_id": row.source_device_id,
                "device_ip": row.device_ip,
                "device_role": row.device_role,
                "serial_no": row.serial_no,
                "attendance_status_raw": row.attendance_status_raw,
                "verification_kind": row.verification_kind,
                "verification_raw": row.verification_raw,
                "review_flag": row.review_flag,
                "picture_sha": row.picture_sha,
            }
            for row in rows
        ]
    }


@router.get("/exceptions")
def exceptions(day: str = "", db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _view(db, user)
    payload = day_rows(db, day or _today())
    return {"date": payload["date"], "late": payload["late"], "absent": payload["absent"], "timezone": payload["timezone"]}


@router.get("/timesheet")
def month_sheet(month: str = "", db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _view(db, user)
    chosen = month or datetime.now(TASHKENT).strftime("%Y-%m")
    if len(chosen) != 7 or chosen[4] != "-":
        raise HTTPException(status_code=400, detail="month must be YYYY-MM")
    return timesheet(db, chosen)


def _known_device(db: Session, device_key: str) -> AttendanceDevice:
    if device_key not in {ENTRY_DEVICE_ID, EXIT_DEVICE_ID}:
        raise HTTPException(status_code=404, detail="device_not_found")
    row = db.query(AttendanceDevice).filter(AttendanceDevice.device_key == device_key).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="device_not_found")
    return row


@router.get("/device-settings")
def device_settings(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _manage(db, user)
    rows = db.query(AttendanceDevice).order_by(AttendanceDevice.device_key).all()
    return {"devices": [manage_device(row) for row in rows]}


@router.put("/devices/{device_key}")
def device_update(device_key: str, body: DeviceUpdateBody, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _manage(db, user)
    row = _known_device(db, device_key)
    changes = body.model_dump() if hasattr(body, "model_dump") else body.dict()
    try:
        payload = update_device(db, user.username, row, changes)
    except DeviceSettingsError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.commit()
    return payload


@router.post("/devices/{device_key}/probe")
def device_probe(device_key: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _manage(db, user)
    row = _known_device(db, device_key)
    import httpx

    try:
        with httpx.Client(timeout=5.0, follow_redirects=False) as http:
            payload = probe_device(db, row, http)
    except DeviceSettingsError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.commit()
    return payload


@router.get("/agent/device-config")
def agent_device_config(db: Session = Depends(get_db), _: None = Depends(_agent)):
    rows = db.query(AttendanceDevice).order_by(AttendanceDevice.device_key).all()
    return {"devices": [agent_device(row) for row in rows]}


@router.get("/agent-token/status")
def agent_token_status(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _manage(db, user)
    return status_view(db)


@router.post("/agent-token")
def agent_token_create(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _manage(db, user)
    try:
        payload = create_token(db, user.username)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    db.commit()
    return payload


@router.post("/agent-token/rotate")
def agent_token_rotate(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _manage(db, user)
    payload = rotate_token(db, user.username)
    db.commit()
    return payload


@router.delete("/agent-token")
def agent_token_delete(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _manage(db, user)
    try:
        payload = revoke_token(db, user.username)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    db.commit()
    return payload


@router.get("/agent")
def agent_status(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _view(db, user)
    reports = db.query(AttendanceAgentReport).order_by(AttendanceAgentReport.device_key).all()
    return {
        "reports": [
            {
                "device_key": row.device_key,
                "host": row.host,
                "role": row.role,
                "status": row.status,
                "last_error": row.last_error,
                "reported_at": row.reported_at.isoformat() if row.reported_at else None,
                "details": _details(row.details_json),
            }
            for row in reports
        ]
    }


def _details(raw: str) -> dict:
    try:
        value = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


@router.get("/reviews")
def reviews(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _view(db, user)
    rows = db.query(AttendanceReview).order_by(AttendanceReview.id.desc()).limit(200).all()
    return {
        "reviews": [
            {
                "id": row.id,
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "actor": row.actor,
                "action": row.action,
                "entity_type": row.entity_type,
                "entity_key": row.entity_key,
                "details": row.details,
            }
            for row in rows
        ]
    }


@router.get("/photos/{sha256}")
def photo(sha256: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _view(db, user)
    row = db.query(AttendancePhoto).filter(AttendancePhoto.sha256 == sha256).one_or_none()
    if row is None or not row.stored:
        raise HTTPException(status_code=404, detail="photo_persist_disabled")
    from config.paths import UPLOAD_PATH

    folder = Path(UPLOAD_PATH) / "attendance"
    matches = list(folder.rglob(f"{sha256}.*")) if folder.exists() else []
    if not matches:
        raise HTTPException(status_code=404, detail="photo_missing")
    return FileResponse(matches[0], media_type=row.mime or "image/jpeg", filename=matches[0].name)


@router.post("/agent/heartbeat")
def agent_heartbeat(body: AgentReportBody, db: Session = Depends(get_db), _: None = Depends(_agent)):
    report_agent(
        db,
        device_key=body.device_key,
        host=body.host,
        role=body.role,
        status=body.status,
        last_error=body.last_error,
        details=body.details,
    )
    db.commit()
    return {"ok": True}


@router.post("/agent/ingest")
def agent_ingest(body: AgentIngestBody, db: Session = Depends(get_db), _: None = Depends(_agent)):
    created = 0
    for profile in body.profiles:
        upsert_profile(db, body.device_key, profile)
    for event in body.events:
        _row, inserted = remember_event(db, event, body.device_key, body.host, body.role)
        created += int(inserted)
    for photo_row in body.photos:
        remember_photo_meta(
            db,
            sha256=str(photo_row.get("sha256") or ""),
            kind=str(photo_row.get("kind") or "event"),
            event_fingerprint_value=str(photo_row.get("event_fingerprint") or ""),
            employee_no=str(photo_row.get("employee_no") or ""),
            mime=str(photo_row.get("mime") or ""),
            size=int(photo_row.get("size") or 0),
            stored=bool(photo_row.get("stored")),
            storage_reason=str(photo_row.get("storage_reason") or "photo_persist_disabled"),
        )
    report_agent(db, device_key=body.device_key, host=body.host, role=body.role, status="ingest_ok")
    db.commit()
    return {"events_created": created}
