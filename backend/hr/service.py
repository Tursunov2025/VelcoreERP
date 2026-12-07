"""HR registry, Face ID linking, attendance adjustments, and profession KPI.

Biometric templates stay on the Hikvision device. This module stores only
identifiers, attendance facts, and sync status. It never creates a login.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from attendance.models import AttendanceEvent, AttendanceShiftRule
from hr.models import (
    HrAssignment,
    HrAttendanceCorrection,
    HrAudit,
    HrDayMark,
    HrDepartment,
    HrDeviceIdentity,
    HrEmployee,
    HrKpiDefinition,
    HrKpiSnapshot,
    HrPendingProfile,
    HrPendingSighting,
    HrPosition,
)
from hr.roster import load_roster, parse_roster_markdown
from hr.shifts import add_days, is_workday, summarize_punches
from models import MesTerminalBrigade, User

TASHKENT = timezone(timedelta(hours=5))
ROSTER_PATH = Path(__file__).resolve().parents[2] / "docs" / "hr" / "employee_roster_source.md"

ORGS = (
    ("AUP", "АУП", "DEPARTMENT"),
    ("AHP", "АХП", "DEPARTMENT"),
    ("BRIGADE_1", "Бригада-1", "BRIGADE"),
    ("BRIGADE_2", "Бригада-2", "BRIGADE"),
    ("BRIGADE_3", "Бригада-3 (день)", "BRIGADE"),
    ("BRIGADE_4", "Бригада-4 (ночь)", "BRIGADE"),
    ("ITR", "ИТР", "DEPARTMENT"),
    ("OTK", "ОТК", "DEPARTMENT"),
    ("ASSEMBLY", "Сборка корпуса", "DEPARTMENT"),
    ("SALES", "Сбыт", "DEPARTMENT"),
    ("SUPPLY", "Снабжение", "DEPARTMENT"),
    ("INSTALL", "Установка", "DEPARTMENT"),
)

ALIASES = {
    "сварщик": "welder",
    "сварщик (контакт)": "welder",
    "сварщик (обварщик)": "welder",
    "сварщик (сборщик)": "welder",
    "svarshik": "welder",
    "шлифовщик": "grinder",
    "shlifovshik": "grinder",
    "оператор чпу": "cnc",
    "оператор чпу (лазер)": "cnc",
    "оператор чпу (пробивка)": "cnc",
    "оператор чпу (гибка)": "cnc",
    "упаковщик": "packer",
    "upakovshik": "packer",
    "кладовщик": "warehouse",
    "водитель": "driver",
    "резчик": "cutter",
}

KPI_TEMPLATES = {
    "welder": [("Bajarilgan topshiriq", 40), ("Sifat va brak", 25), ("Davomat", 15), ("Muddat", 10), ("Xavfsizlik", 10)],
    "grinder": [("Ishlov berilgan detallar", 40), ("Sifat", 25), ("Qayta ishlash", 15), ("Muddat", 10), ("Xavfsizlik", 10)],
    "cnc": [("Ishlov berilgan detallar", 40), ("Reja", 25), ("Uskuna to'xtashi", 15), ("Sifat", 10), ("Davomat", 10)],
    "packer": [("Qadoqlangan mahsulot", 45), ("Qadoqlash xatosi", 25), ("Muddat", 15), ("Davomat", 15)],
    "warehouse": [("Qabul aniqligi", 40), ("Inventarizatsiya tafovuti", 30), ("Hujjat aniqligi", 20), ("Davomat", 10)],
    "driver": [("Reyslar", 40), ("Yetkazish muddati", 25), ("Transport intizomi", 20), ("Dalillar", 15)],
    "generic": [("Ishlab chiqarish rejasi", 40), ("Sifat va brak", 25), ("Davomat va intizom", 15), ("Muddat", 10), ("Mehnat xavfsizligi", 10)],
}


class HrError(Exception):
    def __init__(self, code: str, status_code: int = 400):
        super().__init__(code)
        self.code = code
        self.status_code = status_code


def now_tashkent() -> datetime:
    return datetime.now(TASHKENT)


def today_tashkent() -> str:
    return now_tashkent().date().isoformat()


def norm_name(value: str) -> str:
    return " ".join(str(value or "").casefold().split())


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def audit(db: Session, action: str, username: str, employee_id: int | None, old, new) -> None:
    db.add(HrAudit(
        employee_id=employee_id,
        action=action,
        username=username or "",
        old_json=_json(old or {}),
        new_json=_json(new or {}),
    ))


def ensure_catalogs(db: Session) -> None:
    for code, name, kind in ORGS:
        row = db.query(HrDepartment).filter(HrDepartment.code == code).one_or_none()
        if row is None:
            db.add(HrDepartment(code=code, name_source=name, kind=kind, is_active=True))
    for profession, metrics in KPI_TEMPLATES.items():
        if db.query(HrKpiDefinition).filter(HrKpiDefinition.profession_key == profession).first():
            continue
        for name, weight in metrics:
            db.add(HrKpiDefinition(
                profession_key=profession,
                name=name,
                weight=weight,
                formula_note=f"{name}: haqiqiy MES/ERP qiymati × {weight}%",
                min_samples=1,
                period="MONTH",
                source="MES",
                is_active=True,
            ))
    db.commit()


def department_by_name(db: Session, name: str) -> HrDepartment | None:
    token = norm_name(name)
    for row in db.query(HrDepartment).all():
        if norm_name(row.name_source) == token:
            return row
    return None


def position_for_source(db: Session, name: str) -> HrPosition:
    token = norm_name(name)
    existing = next((row for row in db.query(HrPosition).all() if norm_name(row.name_source) == token), None)
    if existing:
        return existing
    key = ALIASES.get(token, "generic")
    code = token.replace(" ", "_")[:60] or "position"
    suffix = 1
    candidate = code
    while db.query(HrPosition).filter(HrPosition.code == candidate).first():
        suffix += 1
        candidate = f"{code}_{suffix}"
    row = HrPosition(code=candidate, name_source=name.strip(), normalized_key=key, is_active=True)
    db.add(row)
    db.flush()
    return row


def _employee_public(db: Session, row: HrEmployee) -> dict:
    department = db.get(HrDepartment, row.department_id) if row.department_id else None
    position = db.get(HrPosition, row.position_id) if row.position_id else None
    shift = db.get(AttendanceShiftRule, row.shift_rule_id) if row.shift_rule_id else None
    identities = db.query(HrDeviceIdentity).filter(HrDeviceIdentity.employee_id == row.id).all()
    user = db.get(User, row.user_id) if row.user_id else None
    return {
        "id": row.id,
        "employee_code": row.employee_code,
        "full_name": row.full_name,
        "phone": row.phone,
        "address": row.address,
        "document_note": row.document_note,
        "photo_url": row.photo_url,
        "department": department.name_source if department else "",
        "department_id": row.department_id,
        "brigade_kind": department.kind if department else "",
        "position": position.name_source if position else "",
        "position_id": row.position_id,
        "profession_key": position.normalized_key if position else "",
        "job_title": row.job_title,
        "qualification": row.qualification,
        "mes_brigade_id": row.mes_brigade_id,
        "shift": shift.name if shift else "",
        "shift_rule_id": row.shift_rule_id,
        "hired_on": row.hired_on,
        "left_on": row.left_on,
        "status": row.status,
        "user_id": row.user_id,
        "login_role": user.role if user else "",
        "has_login": bool(user),
        "face_linked": bool(identities),
        "devices": [
            {
                "device_key": item.device_key,
                "hikvision_employee_no": item.hikvision_employee_no,
                "sync_status": item.sync_status,
                "last_seen_at": item.last_seen_at,
                "enrolled": item.enrolled,
            }
            for item in identities
        ],
        "source": row.source,
    }


def visible_employee_ids(db: Session, actor: User | None) -> set[int] | None:
    """None means every employee. A set is the brigadier or worker scope."""
    if actor is None or actor.role in {"admin", "super_admin"}:
        return None
    from services.permissions import user_has_permission
    if user_has_permission(db, actor, "hr_view") or user_has_permission(db, actor, "hr_manage"):
        return None
    brigade_ids = [
        row.id for row in db.query(MesTerminalBrigade).filter(MesTerminalBrigade.brigadier_user_id == actor.id).all()
    ]
    if brigade_ids:
        rows = db.query(HrEmployee.id).filter(HrEmployee.mes_brigade_id.in_(brigade_ids)).all()
        return {row.id for row in rows}
    own = db.query(HrEmployee.id).filter(HrEmployee.user_id == actor.id).all()
    return {row.id for row in own}


def assert_visible(db: Session, actor: User | None, employee_id: int) -> None:
    allowed = visible_employee_ids(db, actor)
    if allowed is not None and employee_id not in allowed:
        raise HrError("hr_scope_denied", 403)


def list_employees(db: Session, actor: User | None) -> list[dict]:
    allowed = visible_employee_ids(db, actor)
    query = db.query(HrEmployee).order_by(HrEmployee.employee_code)
    if allowed is not None:
        if not allowed:
            return []
        query = query.filter(HrEmployee.id.in_(allowed))
    return [_employee_public(db, row) for row in query.all()]


def get_employee(db: Session, actor: User | None, employee_id: int) -> dict:
    row = db.get(HrEmployee, employee_id)
    if row is None:
        raise HrError("employee_not_found", 404)
    assert_visible(db, actor, employee_id)
    card = _employee_public(db, row)
    card["assignments"] = [
        {
            "id": item.id,
            "department_id": item.department_id,
            "position_id": item.position_id,
            "job_title": item.job_title,
            "mes_brigade_id": item.mes_brigade_id,
            "shift_rule_id": item.shift_rule_id,
            "valid_from": item.valid_from,
            "valid_to": item.valid_to,
            "changed_by": item.changed_by,
        }
        for item in db.query(HrAssignment).filter(HrAssignment.employee_id == row.id).order_by(HrAssignment.valid_from).all()
    ]
    card["audits"] = [
        {
            "action": item.action,
            "username": item.username,
            "created_at": item.created_at.isoformat() if item.created_at else "",
            "old": json.loads(item.old_json or "{}"),
            "new": json.loads(item.new_json or "{}"),
        }
        for item in db.query(HrAudit).filter(HrAudit.employee_id == row.id).order_by(HrAudit.id.desc()).limit(50).all()
    ]
    return card


def update_employee(db: Session, actor: User, employee_id: int, fields: dict) -> dict:
    row = db.get(HrEmployee, employee_id)
    if row is None:
        raise HrError("employee_not_found", 404)
    assert_visible(db, actor, employee_id)
    old = _employee_public(db, row)
    allowed = ("phone", "address", "document_note", "photo_url", "job_title", "qualification", "hired_on", "left_on", "status")
    for key in allowed:
        if key in fields and fields[key] is not None:
            setattr(row, key, str(fields[key]))
    if fields.get("user_id"):
        row.user_id = int(fields["user_id"])
    audit(db, "employee_update", actor.username, row.id, old, fields)
    db.commit()
    return get_employee(db, actor, row.id)


def assign_employee(db: Session, actor: User, employee_id: int, fields: dict) -> dict:
    row = db.get(HrEmployee, employee_id)
    if row is None:
        raise HrError("employee_not_found", 404)
    valid_from = str(fields.get("valid_from") or "")
    if len(valid_from) != 10:
        raise HrError("valid_from_required")
    previous = (
        db.query(HrAssignment)
        .filter(HrAssignment.employee_id == row.id, HrAssignment.valid_to == "")
        .order_by(HrAssignment.valid_from.desc())
        .first()
    )
    if previous and previous.valid_from < valid_from:
        previous.valid_to = add_days(valid_from, -1)
    department_id = fields.get("department_id", row.department_id)
    position_id = fields.get("position_id", row.position_id)
    job_title = fields.get("job_title", row.job_title)
    mes_brigade_id = fields.get("mes_brigade_id", row.mes_brigade_id)
    shift_rule_id = fields.get("shift_rule_id", row.shift_rule_id)
    db.add(HrAssignment(
        employee_id=row.id,
        department_id=department_id,
        position_id=position_id,
        job_title=job_title or "",
        mes_brigade_id=mes_brigade_id,
        shift_rule_id=shift_rule_id,
        valid_from=valid_from,
        valid_to="",
        changed_by=actor.username,
    ))
    row.department_id = department_id
    row.position_id = position_id
    row.job_title = job_title or ""
    row.mes_brigade_id = mes_brigade_id
    row.shift_rule_id = shift_rule_id
    audit(db, "assignment", actor.username, row.id, {"valid_to": previous.valid_to if previous else ""}, fields)
    db.commit()
    return get_employee(db, actor, row.id)


def assignment_on(db: Session, employee_id: int, day: str) -> HrAssignment | None:
    rows = (
        db.query(HrAssignment)
        .filter(HrAssignment.employee_id == employee_id, HrAssignment.valid_from <= day)
        .order_by(HrAssignment.valid_from.desc())
        .all()
    )
    for row in rows:
        if not row.valid_to or row.valid_to >= day:
            return row
    return None


def preview_roster(db: Session, text: str | None = None, path: Path | None = None) -> dict:
    ensure_catalogs(db)
    if text is None:
        source = path or ROSTER_PATH
        if not source.is_file():
            raise HrError("roster_missing", 404)
        rows = load_roster(source)
    else:
        rows = parse_roster_markdown(text)
    existing = {row.employee_code: row for row in db.query(HrEmployee).all()}
    names: dict[str, list[HrEmployee]] = {}
    for row in existing.values():
        names.setdefault(norm_name(row.full_name), []).append(row)
    devices = {row.hikvision_employee_no for row in db.query(HrDeviceIdentity).all()}
    preview = []
    for item in rows:
        code = item["employee_code"]
        found = existing.get(code)
        same_name = [row for row in names.get(norm_name(item["full_name"]), []) if row.employee_code != code]
        status = "NEW"
        differences = []
        if item["source_duplicate"]:
            status = "DUPLICATE"
        elif found is not None:
            department = db.get(HrDepartment, found.department_id) if found.department_id else None
            position = db.get(HrPosition, found.position_id) if found.position_id else None
            if department and norm_name(department.name_source) != norm_name(item["department_name"]):
                differences.append("department")
            if position and norm_name(position.name_source) != norm_name(item["position_name"]):
                differences.append("position")
            if norm_name(found.full_name) != norm_name(item["full_name"]):
                differences.append("full_name")
            status = "DIFFERENT" if differences else "MATCHED"
        elif same_name:
            status = "SUSPECT_NAME"
        preview.append({
            **item,
            "status": status,
            "differences": differences,
            "erp_employee_id": found.id if found else None,
            "hikvision_known": code in devices,
            "hired_on": "",
            "phone": "",
            "shift": "",
        })
    counts = {key: sum(1 for row in preview if row["status"] == key) for key in ("NEW", "MATCHED", "DIFFERENT", "DUPLICATE", "SUSPECT_NAME")}
    return {"total": len(preview), "counts": counts, "rows": preview}


def apply_roster(db: Session, actor: User, decisions: list[dict], text: str | None = None) -> dict:
    preview = preview_roster(db, text=text)
    by_code = {}
    for row in preview["rows"]:
        by_code.setdefault(row["employee_code"], []).append(row)
    created = 0
    for decision in decisions:
        code = str(decision.get("employee_code") or "")
        action = decision.get("action")
        matches = [row for row in by_code.get(code, []) if not row["source_duplicate"]]
        if not matches:
            continue
        row = matches[0]
        allowed = action == "create" and row["status"] == "NEW"
        allowed = allowed or (action == "create_reviewed" and row["status"] == "SUSPECT_NAME")
        allowed = allowed or (action == "apply_org" and row["status"] == "DIFFERENT" and row["erp_employee_id"])
        if not allowed:
            continue
        if action == "apply_org":
            employee = db.get(HrEmployee, row["erp_employee_id"])
            department = department_by_name(db, row["department_name"])
            position = position_for_source(db, row["position_name"])
            assign_employee(db, actor, employee.id, {
                "valid_from": today_tashkent(),
                "department_id": department.id if department else employee.department_id,
                "position_id": position.id,
                "job_title": employee.job_title,
                "mes_brigade_id": employee.mes_brigade_id,
                "shift_rule_id": employee.shift_rule_id,
            })
            continue
        department = department_by_name(db, row["department_name"])
        position = position_for_source(db, row["position_name"])
        employee = HrEmployee(
            employee_code=code,
            full_name=row["full_name"],
            department_id=department.id if department else None,
            position_id=position.id,
            status="DRAFT",
            source="ROSTER",
            phone="",
            hired_on="",
            left_on="",
        )
        db.add(employee)
        db.flush()
        db.add(HrAssignment(
            employee_id=employee.id,
            department_id=employee.department_id,
            position_id=employee.position_id,
            job_title="",
            valid_from=today_tashkent(),
            valid_to="",
            changed_by=actor.username,
        ))
        audit(db, "roster_create", actor.username, employee.id, {}, {"employee_code": code, "status": "DRAFT"})
        created += 1
    db.commit()
    return {"created": created}


def attach_identity(db: Session, employee: HrEmployee, device_key: str, employee_no: str, seen_at: str) -> HrDeviceIdentity:
    row = (
        db.query(HrDeviceIdentity)
        .filter(HrDeviceIdentity.device_key == device_key, HrDeviceIdentity.hikvision_employee_no == employee_no)
        .one_or_none()
    )
    if row and row.employee_id and row.employee_id != employee.id:
        raise HrError("device_identity_taken", 409)
    if row is None:
        row = HrDeviceIdentity(device_key=device_key, hikvision_employee_no=employee_no)
        db.add(row)
    row.employee_id = employee.id
    row.last_seen_at = seen_at
    row.sync_status = "LINKED"
    row.enrolled = True
    return row


def observe_person(
    db: Session,
    *,
    device_key: str,
    device_name: str,
    employee_no: str,
    seen_name: str,
    seen_at: str,
    fingerprint: str,
) -> dict:
    if not employee_no or not fingerprint:
        raise HrError("person_key_required")
    if db.query(HrPendingSighting).filter(HrPendingSighting.fingerprint == fingerprint).first():
        return {"duplicate": True, "employee_no": employee_no}
    identity = (
        db.query(HrDeviceIdentity)
        .filter(HrDeviceIdentity.device_key == device_key, HrDeviceIdentity.hikvision_employee_no == employee_no)
        .one_or_none()
    )
    employee = db.get(HrEmployee, identity.employee_id) if identity and identity.employee_id else None
    if employee is None:
        employee = db.query(HrEmployee).filter(HrEmployee.employee_code == employee_no).one_or_none()
    if employee is not None:
        attach_identity(db, employee, device_key, employee_no, seen_at)
        db.add(HrPendingSighting(fingerprint=fingerprint, pending_id=_pending_shell(db, device_key, device_name, employee_no, seen_name, seen_at, "ACTIVE", employee.id).id))
        db.flush()
        return {"linked": True, "employee_id": employee.id, "duplicate": False}
    same_name = []
    if seen_name.strip():
        same_name = [row for row in db.query(HrEmployee).all() if norm_name(row.full_name) == norm_name(seen_name)]
    status = "MATCH_REVIEW" if same_name else "NEW"
    pending = _pending_shell(db, device_key, device_name, employee_no, seen_name, seen_at, status, None)
    pending.event_count += 1
    pending.last_seen_at = seen_at
    if pending.status in {"NEW", "MATCH_REVIEW"}:
        pending.status = status
    db.add(HrPendingSighting(fingerprint=fingerprint, pending_id=pending.id))
    db.flush()
    return {"pending_id": pending.id, "status": pending.status, "duplicate": False, "linked": False}


def _pending_shell(db, device_key, device_name, employee_no, seen_name, seen_at, status, employee_id):
    row = (
        db.query(HrPendingProfile)
        .filter(HrPendingProfile.device_key == device_key, HrPendingProfile.hikvision_employee_no == employee_no)
        .one_or_none()
    )
    if row is None:
        row = HrPendingProfile(
            device_key=device_key,
            device_name=device_name,
            hikvision_employee_no=employee_no,
            seen_name=seen_name,
            first_seen_at=seen_at,
            last_seen_at=seen_at,
            event_count=0,
            status=status,
            employee_id=employee_id,
        )
        db.add(row)
        db.flush()
    return row


def note_attendance_event(db: Session, event: AttendanceEvent, seen_name: str = "") -> None:
    if not event.hikvision_employee_no or not event.fingerprint:
        return
    nested = db.begin_nested()
    try:
        observe_person(
            db,
            device_key=event.source_device_id,
            device_name="",
            employee_no=event.hikvision_employee_no,
            seen_name=seen_name,
            seen_at=event.event_time_tashkent,
            fingerprint=event.fingerprint,
        )
        nested.commit()
    except Exception:
        nested.rollback()


def list_pending(db: Session) -> list[dict]:
    rows = db.query(HrPendingProfile).order_by(HrPendingProfile.id.desc()).all()
    return [
        {
            "id": row.id,
            "device_key": row.device_key,
            "device_name": row.device_name,
            "hikvision_employee_no": row.hikvision_employee_no,
            "seen_name": row.seen_name,
            "first_seen_at": row.first_seen_at,
            "last_seen_at": row.last_seen_at,
            "event_count": row.event_count,
            "status": row.status,
            "employee_id": row.employee_id,
            "assignee": row.assignee,
            "in_erp": bool(row.employee_id),
        }
        for row in rows
    ]


def complete_pending(db: Session, actor: User, pending_id: int, fields: dict) -> dict:
    row = db.get(HrPendingProfile, pending_id)
    if row is None:
        raise HrError("pending_not_found", 404)
    if row.status in {"ACTIVE", "REJECTED", "DUPLICATE"}:
        raise HrError("pending_closed", 409)
    target = fields.get("status") or "FILLING"
    if target not in {"FILLING", "IN_REVIEW", "ACTIVE", "REJECTED", "DUPLICATE", "MATCH_REVIEW"}:
        raise HrError("pending_status")
    employee = db.get(HrEmployee, row.employee_id) if row.employee_id else None
    if target == "ACTIVE":
        if employee is None:
            if not str(fields.get("full_name") or row.seen_name).strip():
                raise HrError("full_name_required")
            employee = HrEmployee(
                employee_code=row.hikvision_employee_no,
                full_name=str(fields.get("full_name") or row.seen_name),
                status="ACTIVE",
                source="FACE",
                phone=str(fields.get("phone") or ""),
                hired_on=str(fields.get("hired_on") or ""),
                job_title=str(fields.get("job_title") or ""),
                department_id=fields.get("department_id"),
                position_id=fields.get("position_id"),
                shift_rule_id=fields.get("shift_rule_id"),
                mes_brigade_id=fields.get("mes_brigade_id"),
            )
            db.add(employee)
            db.flush()
            row.employee_id = employee.id
        employee.status = "ACTIVE"
        for key in ("phone", "job_title", "hired_on", "department_id", "position_id", "shift_rule_id", "mes_brigade_id"):
            if fields.get(key) not in (None, ""):
                setattr(employee, key, fields[key])
        attach_identity(db, employee, row.device_key, row.hikvision_employee_no, row.last_seen_at)
        audit(db, "pending_activate", actor.username, employee.id, {"pending": row.id}, {"status": "ACTIVE"})
    row.status = target
    row.assignee = actor.username
    db.commit()
    return {"id": row.id, "status": row.status, "employee_id": row.employee_id}


def _shift_dict(rule: AttendanceShiftRule | None, day: str) -> dict | None:
    if rule is None:
        return None
    return {
        "work_date": day,
        "start_hhmm": rule.start_hhmm,
        "end_hhmm": rule.end_hhmm,
        "break_minutes": rule.break_minutes or 0,
        "grace_minutes": rule.grace_minutes or 0,
        "early_leave_grace_minutes": rule.early_leave_grace_minutes or 0,
        "night_shift": bool(rule.night_shift),
        "weekdays": rule.weekdays or "1,2,3,4,5",
    }


def _punches_for(db: Session, employee: HrEmployee, day: str, night: bool) -> list[dict]:
    numbers = {employee.employee_code}
    numbers.update(
        row.hikvision_employee_no
        for row in db.query(HrDeviceIdentity).filter(HrDeviceIdentity.employee_id == employee.id).all()
    )
    days = {day, add_days(day, 1)} if night else {day}
    events = (
        db.query(AttendanceEvent)
        .filter(AttendanceEvent.hikvision_employee_no.in_(numbers), AttendanceEvent.event_date_tashkent.in_(days))
        .all()
    )
    punches = []
    for event in events:
        clock = event.event_time_tashkent[-8:-3] if " " in event.event_time_tashkent else event.event_time_tashkent[11:16]
        punches.append({"day": event.event_date_tashkent, "hhmm": clock, "direction": event.direction or "unknown"})
    return punches


def daily_attendance(db: Session, actor: User | None, day: str, filters: dict | None = None) -> dict:
    filters = filters or {}
    allowed = visible_employee_ids(db, actor)
    employees = db.query(HrEmployee).filter(HrEmployee.status == "ACTIVE").all()
    rows = []
    for employee in employees:
        if allowed is not None and employee.id not in allowed:
            continue
        assignment = assignment_on(db, employee.id, day) or employee
        department_id = getattr(assignment, "department_id", None)
        position_id = getattr(assignment, "position_id", None)
        shift_id = getattr(assignment, "shift_rule_id", None)
        brigade_id = getattr(assignment, "mes_brigade_id", None)
        if filters.get("department_id") and department_id != int(filters["department_id"]):
            continue
        if filters.get("position_id") and position_id != int(filters["position_id"]):
            continue
        if filters.get("mes_brigade_id") and brigade_id != int(filters["mes_brigade_id"]):
            continue
        rule = db.get(AttendanceShiftRule, shift_id) if shift_id else None
        shift = _shift_dict(rule, day)
        mark = (
            db.query(HrDayMark)
            .filter(HrDayMark.employee_id == employee.id, HrDayMark.work_date == day)
            .one_or_none()
        )
        if shift is None:
            summary = {"status": "UNSCHEDULED", "counts_as_expected": False, "counts_as_present": False, "worked_minutes": 0, "late": False}
        else:
            summary = summarize_punches(
                _punches_for(db, employee, day, bool(rule.night_shift) or shift["end_hhmm"] <= shift["start_hhmm"]),
                shift,
                excused=(mark.status if mark else "") or ("" if is_workday(day, shift["weekdays"]) else "REST"),
            )
        if filters.get("status") and summary["status"] != filters["status"]:
            continue
        department = db.get(HrDepartment, department_id) if department_id else None
        position = db.get(HrPosition, position_id) if position_id else None
        rows.append({
            "employee_id": employee.id,
            "employee_code": employee.employee_code,
            "full_name": employee.full_name,
            "department": department.name_source if department else "",
            "position": position.name_source if position else "",
            "profession_key": position.normalized_key if position else "",
            "brigade_id": brigade_id,
            "shift": rule.name if rule else "",
            **summary,
        })
    expected = [row for row in rows if row["counts_as_expected"]]
    present = [row for row in expected if row["counts_as_present"]]
    percent = round(100 * len(present) / len(expected)) if expected else 0
    return {
        "work_date": day,
        "expected": len(expected),
        "present": len(present),
        "late": sum(1 for row in rows if row["status"] == "LATE"),
        "absent": sum(1 for row in rows if row["status"] == "ABSENT"),
        "excused": sum(1 for row in rows if row["status"] in {"VACATION", "SICK", "TRIP", "REST"}),
        "missing_checkout": sum(1 for row in rows if row["status"] == "MISSING_CHECKOUT"),
        "attendance_percent": percent,
        "rows": rows,
    }


def request_correction(db: Session, actor: User, employee_id: int, fields: dict) -> dict:
    assert_visible(db, actor, employee_id)
    row = HrAttendanceCorrection(
        employee_id=employee_id,
        work_date=str(fields.get("work_date") or ""),
        requested_time=str(fields.get("requested_time") or ""),
        reason=str(fields.get("reason") or ""),
        evidence_note=str(fields.get("evidence_note") or ""),
        status="PENDING",
        requested_by=actor.username,
        old_json=_json({"source": "device_event_unchanged"}),
        new_json=_json({"requested_time": fields.get("requested_time"), "reason": fields.get("reason")}),
    )
    db.add(row)
    audit(db, "correction_request", actor.username, employee_id, {}, {"work_date": row.work_date, "reason": row.reason})
    db.commit()
    db.refresh(row)
    return {"id": row.id, "status": row.status}


def review_correction(db: Session, actor: User, correction_id: int, approve: bool) -> dict:
    row = db.get(HrAttendanceCorrection, correction_id)
    if row is None:
        raise HrError("correction_not_found", 404)
    if row.status != "PENDING":
        raise HrError("correction_closed", 409)
    before = db.query(AttendanceEvent.raw_json, AttendanceEvent.event_time_tashkent).filter(
        AttendanceEvent.hikvision_employee_no.in_(_numbers(db, row.employee_id))
    ).all()
    row.status = "APPROVED" if approve else "REJECTED"
    row.reviewed_by = actor.username
    row.reviewed_at = datetime.utcnow()
    audit(db, "correction_review", actor.username, row.employee_id, {"status": "PENDING"}, {"status": row.status})
    db.commit()
    after = db.query(AttendanceEvent.raw_json, AttendanceEvent.event_time_tashkent).filter(
        AttendanceEvent.hikvision_employee_no.in_(_numbers(db, row.employee_id))
    ).all()
    if before != after:
        raise HrError("event_mutated", 500)
    return {"id": row.id, "status": row.status}


def _numbers(db: Session, employee_id: int) -> set[str]:
    employee = db.get(HrEmployee, employee_id)
    numbers = {employee.employee_code} if employee else set()
    numbers.update(
        row.hikvision_employee_no
        for row in db.query(HrDeviceIdentity).filter(HrDeviceIdentity.employee_id == employee_id).all()
    )
    return numbers or {""}


def set_day_mark(db: Session, actor: User, employee_id: int, day: str, status: str) -> None:
    if status not in {"VACATION", "SICK", "TRIP", "REST"}:
        raise HrError("mark_status")
    row = db.query(HrDayMark).filter(HrDayMark.employee_id == employee_id, HrDayMark.work_date == day).one_or_none()
    if row is None:
        row = HrDayMark(employee_id=employee_id, work_date=day, status=status)
        db.add(row)
    else:
        row.status = status
    audit(db, "day_mark", actor.username, employee_id, {}, {"work_date": day, "status": status})
    db.commit()


def save_shift(db: Session, actor: User, fields: dict) -> dict:
    row = db.get(AttendanceShiftRule, fields.get("id")) if fields.get("id") else None
    if row is None:
        row = AttendanceShiftRule(name=fields["name"], start_hhmm=fields["start_hhmm"], end_hhmm=fields["end_hhmm"])
        db.add(row)
    row.name = fields.get("name", row.name)
    row.start_hhmm = fields.get("start_hhmm", row.start_hhmm)
    row.end_hhmm = fields.get("end_hhmm", row.end_hhmm)
    row.break_minutes = int(fields.get("break_minutes") or 0)
    row.grace_minutes = int(fields.get("grace_minutes") or 0)
    row.early_leave_grace_minutes = int(fields.get("early_leave_grace_minutes") or 0)
    row.night_shift = bool(fields.get("night_shift"))
    row.weekdays = fields.get("weekdays") or "1,2,3,4,5"
    row.timezone = "Asia/Tashkent"
    row.active = True
    audit(db, "shift_save", actor.username, None, {}, {"name": row.name, "start": row.start_hhmm, "end": row.end_hhmm})
    db.commit()
    db.refresh(row)
    return {"id": row.id, "name": row.name, "night_shift": row.night_shift}


def record_kpi(db: Session, employee_id: int, period_key: str, facts: list[dict] | None) -> dict:
    employee = db.get(HrEmployee, employee_id)
    if employee is None:
        raise HrError("employee_not_found", 404)
    position = db.get(HrPosition, employee.position_id) if employee.position_id else None
    profession = position.normalized_key if position else "generic"
    definitions = db.query(HrKpiDefinition).filter(HrKpiDefinition.profession_key == profession, HrKpiDefinition.is_active.is_(True)).all()
    if not definitions:
        profession = "generic"
        definitions = db.query(HrKpiDefinition).filter(HrKpiDefinition.profession_key == profession, HrKpiDefinition.is_active.is_(True)).all()
    formula = "; ".join(f"{item.name} {item.weight}%" for item in definitions)
    samples = facts or []
    enough = bool(samples) and all(int(item.get("samples") or 0) >= 1 for item in samples) and len(samples) >= len(definitions)
    by_name = {item["name"]: item for item in samples}
    if not enough or any(item.name not in by_name for item in definitions):
        status, score = "INSUFFICIENT", None
    else:
        total = sum(item.weight for item in definitions) or 1
        score = round(sum(float(by_name[item.name]["value"]) * item.weight for item in definitions) / total)
        status = "READY"
    row = db.query(HrKpiSnapshot).filter(
        HrKpiSnapshot.employee_id == employee_id,
        HrKpiSnapshot.period_key == period_key,
        HrKpiSnapshot.profession_key == profession,
    ).one_or_none()
    if row is None:
        row = HrKpiSnapshot(employee_id=employee_id, period_key=period_key, profession_key=profession)
        db.add(row)
    row.score = score
    row.status = status
    row.formula_note = formula
    row.sample_count = len(samples)
    db.commit()
    return {"employee_id": employee_id, "profession_key": profession, "score": score, "status": status, "formula": formula}


def rankings(db: Session, actor: User | None, period_key: str, profession_key: str = "") -> dict:
    query = db.query(HrKpiSnapshot).filter(HrKpiSnapshot.period_key == period_key, HrKpiSnapshot.status == "READY")
    if profession_key:
        query = query.filter(HrKpiSnapshot.profession_key == profession_key)
    allowed = visible_employee_ids(db, actor)
    grouped: dict[str, list] = {}
    for row in query.all():
        if allowed is not None and row.employee_id not in allowed:
            continue
        grouped.setdefault(row.profession_key, []).append({
            "employee_id": row.employee_id,
            "score": row.score,
            "profession_key": row.profession_key,
        })
    for rows in grouped.values():
        rows.sort(key=lambda item: item["score"], reverse=True)
    return {"period_key": period_key, "groups": grouped}


def brigade_kpi(db: Session, brigade_id: int, period_key: str) -> dict:
    members = db.query(HrEmployee).filter(HrEmployee.mes_brigade_id == brigade_id, HrEmployee.status == "ACTIVE").all()
    snapshots = []
    for member in members:
        row = (
            db.query(HrKpiSnapshot)
            .filter(HrKpiSnapshot.employee_id == member.id, HrKpiSnapshot.period_key == period_key, HrKpiSnapshot.status == "READY")
            .one_or_none()
        )
        if row:
            snapshots.append(row.score)
    if not snapshots:
        return {"brigade_id": brigade_id, "status": "INSUFFICIENT", "score": None, "members": len(members)}
    return {"brigade_id": brigade_id, "status": "READY", "score": round(sum(snapshots) / len(snapshots)), "members": len(snapshots)}


def dashboard(db: Session, actor: User | None, day: str) -> dict:
    ensure_catalogs(db)
    attendance = daily_attendance(db, actor, day)
    employees = list_employees(db, actor)
    active = [row for row in employees if row["status"] == "ACTIVE"]
    from services.permissions import user_has_permission
    sees_pending = actor is None or actor.role in {"admin", "super_admin"} or user_has_permission(db, actor, "hr_view") or user_has_permission(db, actor, "hr_manage")
    return {
        "employees": len(employees),
        "active": len(active),
        "pending": db.query(HrPendingProfile).filter(HrPendingProfile.status.in_(["NEW", "MATCH_REVIEW", "FILLING", "IN_REVIEW"])).count() if sees_pending else 0,
        "incomplete": sum(1 for row in active if not row["department"] or not row["position"]),
        "attendance": attendance,
        "departments": db.query(HrDepartment).count(),
        "positions": [
            {"name": row.name_source, "key": row.normalized_key}
            for row in db.query(HrPosition).all()
        ],
    }
