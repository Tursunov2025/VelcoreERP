"""HR directory queries and edits. Attendance events and biometric templates stay untouched."""

from __future__ import annotations

from io import BytesIO

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from attendance.models import AttendanceDevice, AttendanceEmployeeLink, AttendanceProfile, AttendanceShiftRule
from hr.models import (
    HrAssignment,
    HrAudit,
    HrDepartment,
    HrDeviceIdentity,
    HrEmployee,
    HrPendingProfile,
    HrPosition,
)
from hr.service import HrError, assert_visible, audit, today_tashkent, visible_employee_ids
from models import MesTerminalBrigade, User

SORTS = {
    "employee_code": HrEmployee.employee_code,
    "full_name": HrEmployee.full_name,
    "status": HrEmployee.status,
    "hired_on": HrEmployee.hired_on,
}


def _bind_user(db: Session, user_id, employee_id: int | None) -> int | None:
    if user_id in (None, "", 0):
        return None
    user_id = int(user_id)
    user = db.get(User, user_id)
    if user is None:
        raise HrError("user_not_found", 404)
    taken = db.query(HrEmployee).filter(HrEmployee.user_id == user_id)
    if employee_id:
        taken = taken.filter(HrEmployee.id != employee_id)
    if taken.first():
        raise HrError("user_already_linked", 409)
    return user_id


def _maps(db: Session, employees: list[HrEmployee]) -> dict:
    department_ids = {row.department_id for row in employees if row.department_id}
    position_ids = {row.position_id for row in employees if row.position_id}
    shift_ids = {row.shift_rule_id for row in employees if row.shift_rule_id}
    brigade_ids = {row.mes_brigade_id for row in employees if row.mes_brigade_id}
    user_ids = {row.user_id for row in employees if row.user_id}
    employee_ids = [row.id for row in employees]
    departments = {row.id: row for row in db.query(HrDepartment).filter(HrDepartment.id.in_(department_ids or {0})).all()}
    positions = {row.id: row for row in db.query(HrPosition).filter(HrPosition.id.in_(position_ids or {0})).all()}
    shifts = {row.id: row for row in db.query(AttendanceShiftRule).filter(AttendanceShiftRule.id.in_(shift_ids or {0})).all()}
    brigades = {row.id: row for row in db.query(MesTerminalBrigade).filter(MesTerminalBrigade.id.in_(brigade_ids or {0})).all()}
    users = {row.id: row for row in db.query(User).filter(User.id.in_(user_ids or {0})).all()}
    devices: dict[int, list] = {}
    if employee_ids:
        for item in db.query(HrDeviceIdentity).filter(HrDeviceIdentity.employee_id.in_(employee_ids)).all():
            devices.setdefault(item.employee_id, []).append(item)
    return {
        "departments": departments,
        "positions": positions,
        "shifts": shifts,
        "brigades": brigades,
        "users": users,
        "devices": devices,
    }


def _card(row: HrEmployee, maps: dict) -> dict:
    department = maps["departments"].get(row.department_id)
    position = maps["positions"].get(row.position_id)
    shift = maps["shifts"].get(row.shift_rule_id)
    brigade = maps["brigades"].get(row.mes_brigade_id)
    user = maps["users"].get(row.user_id)
    identities = maps["devices"].get(row.id, [])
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
        "brigade": brigade.name if brigade else "",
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
                "id": item.id,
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


def employee_page(db: Session, actor: User | None, filters: dict | None = None) -> dict:
    filters = filters or {}
    allowed = visible_employee_ids(db, actor)
    query = db.query(HrEmployee)
    if allowed is not None:
        if not allowed:
            return {"rows": [], "total": 0, "page": 1, "page_size": 0}
        query = query.filter(HrEmployee.id.in_(allowed))
    text = str(filters.get("q") or "").strip()
    if text:
        like = f"%{text}%"
        query = query.filter(or_(
            HrEmployee.employee_code.ilike(like),
            HrEmployee.full_name.ilike(like),
            HrEmployee.phone.ilike(like),
        ))
    for key, column in (
        ("status", HrEmployee.status),
        ("department_id", HrEmployee.department_id),
        ("position_id", HrEmployee.position_id),
        ("mes_brigade_id", HrEmployee.mes_brigade_id),
        ("shift_rule_id", HrEmployee.shift_rule_id),
    ):
        if filters.get(key) not in (None, ""):
            query = query.filter(column == filters[key])
    if filters.get("face") == "linked":
        query = query.filter(HrEmployee.id.in_(db.query(HrDeviceIdentity.employee_id)))
    elif filters.get("face") == "missing":
        query = query.filter(~HrEmployee.id.in_(db.query(HrDeviceIdentity.employee_id)))
    total = query.count()
    sort = SORTS.get(str(filters.get("sort") or "employee_code"), HrEmployee.employee_code)
    query = query.order_by(sort.desc() if filters.get("direction") == "desc" else sort.asc())
    page = max(1, int(filters.get("page") or 1))
    page_size = min(100, max(1, int(filters.get("page_size") or 25)))
    if filters.get("export"):
        page, page_size = 1, min(5000, total or 1)
    rows = query.offset((page - 1) * page_size).limit(page_size).all()
    maps = _maps(db, rows)
    return {"rows": [_card(row, maps) for row in rows], "total": total, "page": page, "page_size": page_size}


def create_employee(db: Session, actor: User, fields: dict) -> dict:
    code = str(fields.get("employee_code") or "").strip()
    name = str(fields.get("full_name") or "").strip()
    if not code or not name:
        raise HrError("employee_name_required")
    if db.query(HrEmployee).filter(HrEmployee.employee_code == code).first():
        raise HrError("employee_code_taken", 409)
    status = str(fields.get("status") or "DRAFT")
    if status not in {"DRAFT", "ACTIVE", "INACTIVE"}:
        raise HrError("employee_status")
    row = HrEmployee(
        employee_code=code,
        full_name=name,
        phone=str(fields.get("phone") or ""),
        address=str(fields.get("address") or ""),
        document_note=str(fields.get("document_note") or ""),
        photo_url=str(fields.get("photo_url") or ""),
        job_title=str(fields.get("job_title") or ""),
        qualification=str(fields.get("qualification") or ""),
        hired_on=str(fields.get("hired_on") or ""),
        left_on="",
        status=status,
        source="MANUAL",
        department_id=fields.get("department_id") or None,
        position_id=fields.get("position_id") or None,
        mes_brigade_id=fields.get("mes_brigade_id") or None,
        shift_rule_id=fields.get("shift_rule_id") or None,
        user_id=_bind_user(db, fields.get("user_id"), None),
    )
    db.add(row)
    db.flush()
    db.add(HrAssignment(
        employee_id=row.id,
        department_id=row.department_id,
        position_id=row.position_id,
        job_title=row.job_title,
        mes_brigade_id=row.mes_brigade_id,
        shift_rule_id=row.shift_rule_id,
        valid_from=row.hired_on or today_tashkent(),
        valid_to="",
        changed_by=actor.username,
    ))
    audit(db, "employee_create", actor.username, row.id, {}, {"employee_code": code, "status": status})
    db.commit()
    return employee_page(db, actor, {"q": code, "page_size": 1})["rows"][0]


def archive_employee(db: Session, actor: User, employee_id: int) -> dict:
    row = db.get(HrEmployee, employee_id)
    if row is None:
        raise HrError("employee_not_found", 404)
    assert_visible(db, actor, employee_id)
    old = row.status
    row.status = "INACTIVE"
    if not row.left_on:
        row.left_on = today_tashkent()
    audit(db, "employee_archive", actor.username, row.id, {"status": old}, {"status": "INACTIVE", "left_on": row.left_on})
    db.commit()
    return {"id": row.id, "status": row.status, "left_on": row.left_on}


def save_department(db: Session, actor: User, fields: dict) -> dict:
    row = db.get(HrDepartment, fields.get("id")) if fields.get("id") else None
    if row is None:
        code = str(fields.get("code") or "").strip()
        name = str(fields.get("name") or "").strip()
        if not code or not name:
            raise HrError("department_required")
        if db.query(HrDepartment).filter(HrDepartment.code == code).first():
            raise HrError("department_code_taken", 409)
        row = HrDepartment(code=code, name_source=name, kind=fields.get("kind") or "DEPARTMENT")
        db.add(row)
    row.name_source = str(fields.get("name") or row.name_source)
    row.kind = str(fields.get("kind") or row.kind)
    row.responsible_name = str(fields.get("responsible_name") or "")
    row.is_active = bool(fields.get("is_active", True))
    if fields.get("mes_brigade_id") is not None:
        row.mes_brigade_id = fields.get("mes_brigade_id") or None
    audit(db, "department_save", actor.username, None, {}, {"code": row.code, "name": row.name_source})
    db.commit()
    db.refresh(row)
    return {"id": row.id, "code": row.code, "name": row.name_source, "kind": row.kind, "responsible_name": row.responsible_name, "is_active": row.is_active}


def save_position(db: Session, actor: User, fields: dict) -> dict:
    row = db.get(HrPosition, fields.get("id")) if fields.get("id") else None
    if row is None:
        code = str(fields.get("code") or "").strip()
        name = str(fields.get("name") or "").strip()
        if not code or not name:
            raise HrError("position_required")
        if db.query(HrPosition).filter(HrPosition.code == code).first():
            raise HrError("position_code_taken", 409)
        row = HrPosition(code=code, name_source=name, normalized_key=str(fields.get("profession_key") or ""))
        db.add(row)
    row.name_source = str(fields.get("name") or row.name_source)
    row.normalized_key = str(fields.get("profession_key") if fields.get("profession_key") is not None else row.normalized_key)
    row.description = str(fields.get("description") or "")
    row.is_active = bool(fields.get("is_active", True))
    audit(db, "position_save", actor.username, None, {}, {"code": row.code, "name": row.name_source})
    db.commit()
    db.refresh(row)
    return {"id": row.id, "code": row.code, "name": row.name_source, "profession_key": row.normalized_key, "description": row.description, "is_active": row.is_active}


def list_brigades(db: Session, actor: User | None) -> list[dict]:
    query = db.query(MesTerminalBrigade).order_by(MesTerminalBrigade.name)
    if actor and actor.role not in {"admin", "super_admin"}:
        from services.permissions import user_has_permission
        if not (user_has_permission(db, actor, "hr_view") or user_has_permission(db, actor, "hr_manage")):
            query = query.filter(MesTerminalBrigade.brigadier_user_id == actor.id)
    brigades = query.all()
    ids = [row.id for row in brigades]
    counts = dict(
        db.query(HrEmployee.mes_brigade_id, func.count(HrEmployee.id))
        .filter(HrEmployee.mes_brigade_id.in_(ids or [0]), HrEmployee.status != "INACTIVE")
        .group_by(HrEmployee.mes_brigade_id)
        .all()
    )
    users = {row.id: row.username for row in db.query(User).filter(User.id.in_({row.brigadier_user_id for row in brigades} or {0})).all()}
    departments = {row.id: row.name_source for row in db.query(HrDepartment).filter(HrDepartment.id.in_({row.hr_department_id for row in brigades if row.hr_department_id} or {0})).all()}
    shifts = {row.id: row.name for row in db.query(AttendanceShiftRule).filter(AttendanceShiftRule.id.in_({row.shift_rule_id for row in brigades if row.shift_rule_id} or {0})).all()}
    return [
        {
            "id": row.id,
            "name": row.name,
            "is_active": row.is_active,
            "brigadier_user_id": row.brigadier_user_id,
            "brigadier": users.get(row.brigadier_user_id, ""),
            "hr_department_id": row.hr_department_id,
            "department": departments.get(row.hr_department_id, ""),
            "shift_rule_id": row.shift_rule_id,
            "shift": shifts.get(row.shift_rule_id, ""),
            "employees": int(counts.get(row.id, 0)),
        }
        for row in brigades
    ]


def save_brigade(db: Session, actor: User, fields: dict) -> dict:
    row = db.get(MesTerminalBrigade, fields.get("id")) if fields.get("id") else None
    if row is None:
        brigadier = db.get(User, int(fields.get("brigadier_user_id") or 0))
        if brigadier is None:
            raise HrError("brigadier_required")
        row = MesTerminalBrigade(name=str(fields.get("name") or "").strip(), brigadier_user_id=brigadier.id, is_active=True, created_by=actor.username, updated_by=actor.username)
        if not row.name:
            raise HrError("brigade_name_required")
        db.add(row)
    else:
        row.name = str(fields.get("name") or row.name)
        if fields.get("brigadier_user_id"):
            brigadier = db.get(User, int(fields["brigadier_user_id"]))
            if brigadier is None:
                raise HrError("user_not_found", 404)
            row.brigadier_user_id = brigadier.id
        row.updated_by = actor.username
    row.is_active = bool(fields.get("is_active", True))
    row.hr_department_id = fields.get("hr_department_id") or None
    row.shift_rule_id = fields.get("shift_rule_id") or None
    db.flush()
    audit(db, "brigade_save", actor.username, None, {}, {"name": row.name, "id": row.id})
    db.commit()
    db.refresh(row)
    return {"id": row.id, "name": row.name}


def list_shifts(db: Session) -> list[dict]:
    rows = db.query(AttendanceShiftRule).order_by(AttendanceShiftRule.name).all()
    return [
        {
            "id": row.id,
            "name": row.name,
            "start_hhmm": row.start_hhmm,
            "end_hhmm": row.end_hhmm,
            "break_minutes": row.break_minutes or 0,
            "grace_minutes": row.grace_minutes or 0,
            "early_leave_grace_minutes": row.early_leave_grace_minutes or 0,
            "night_shift": bool(row.night_shift),
            "weekdays": row.weekdays or "1,2,3,4,5",
            "active": bool(row.active),
            "timezone": row.timezone or "Asia/Tashkent",
        }
        for row in rows
    ]


def list_devices(db: Session) -> list[dict]:
    rows = db.query(AttendanceDevice).order_by(AttendanceDevice.device_key).all()
    return [
        {
            "device_key": row.device_key,
            "name": row.name or row.device_key,
            "ip": row.ip,
            "role": row.role,
            "model": row.model or "",
            "connection_status": row.connection_status or "",
            "last_contact_at": row.last_contact_at.isoformat() if row.last_contact_at else "",
            "last_sync_at": row.last_sync_at.isoformat() if row.last_sync_at else "",
            "last_status": row.last_status or "",
            "enabled": bool(row.enabled),
        }
        for row in rows
    ]


def discovered_profiles(db: Session) -> list[dict]:
    linked = {
        (row.device_key, row.hikvision_employee_no)
        for row in db.query(HrDeviceIdentity).filter(HrDeviceIdentity.employee_id.isnot(None)).all()
    }
    pending = db.query(HrPendingProfile).filter(HrPendingProfile.status.in_(["NEW", "MATCH_REVIEW", "FILLING", "IN_REVIEW"])).all()
    profiles = db.query(AttendanceProfile).all()
    employees = db.query(HrEmployee).all()
    by_code = {row.employee_code: row for row in employees}
    rows = []
    seen = set()
    for item in pending:
        if (item.device_key, item.hikvision_employee_no) in linked or item.hikvision_employee_no in seen:
            continue
        seen.add(item.hikvision_employee_no)
        suggestion = by_code.get(item.hikvision_employee_no)
        rows.append({
            "source": "pending",
            "id": item.id,
            "device_key": item.device_key,
            "device_name": item.device_name,
            "hikvision_employee_no": item.hikvision_employee_no,
            "seen_name": item.seen_name,
            "first_seen_at": item.first_seen_at,
            "last_seen_at": item.last_seen_at,
            "event_count": item.event_count,
            "status": item.status,
            "suggested_employee_id": suggestion.id if suggestion else None,
            "suggested_name": suggestion.full_name if suggestion else "",
            "confirmed": False,
        })
    for item in db.query(AttendanceEmployeeLink).filter(AttendanceEmployeeLink.status == "needs_review").all():
        number = str(item.hikvision_employee_no or "")
        if not number or number in seen or any(pair[1] == number for pair in linked):
            continue
        seen.add(number)
        suggestion = by_code.get(number)
        rows.append({
            "source": "attendance_link",
            "id": item.id,
            "device_key": "",
            "device_name": "",
            "hikvision_employee_no": number,
            "seen_name": "",
            "first_seen_at": "",
            "last_seen_at": "",
            "event_count": 0,
            "status": item.status or "needs_review",
            "suggested_employee_id": suggestion.id if suggestion else None,
            "suggested_name": suggestion.full_name if suggestion else "",
            "confirmed": False,
        })
    for item in profiles:
        number = str(item.hikvision_employee_no or "")
        if not number or number in seen or any(pair[1] == number for pair in linked):
            continue
        seen.add(number)
        suggestion = by_code.get(number)
        rows.append({
            "source": "device_profile",
            "id": item.id,
            "device_key": "",
            "device_name": "",
            "hikvision_employee_no": number,
            "seen_name": item.name or "",
            "first_seen_at": "",
            "last_seen_at": "",
            "event_count": 0,
            "status": "REVIEW",
            "suggested_employee_id": suggestion.id if suggestion else None,
            "suggested_name": suggestion.full_name if suggestion else "",
            "confirmed": False,
        })
    return rows


def link_face(db: Session, actor: User, employee_id: int, fields: dict) -> dict:
    if not fields.get("confirm"):
        raise HrError("face_confirm_required")
    assert_visible(db, actor, employee_id)
    employee = db.get(HrEmployee, employee_id)
    if employee is None:
        raise HrError("employee_not_found", 404)
    device_key = str(fields.get("device_key") or "").strip()
    employee_no = str(fields.get("hikvision_employee_no") or "").strip()
    if not device_key or not employee_no:
        raise HrError("face_key_required")
    current = (
        db.query(HrDeviceIdentity)
        .filter(HrDeviceIdentity.device_key == device_key, HrDeviceIdentity.hikvision_employee_no == employee_no)
        .one_or_none()
    )
    if current and current.employee_id and current.employee_id != employee.id:
        raise HrError("device_identity_taken", 409)
    if current is None:
        current = HrDeviceIdentity(device_key=device_key, hikvision_employee_no=employee_no)
        db.add(current)
    current.employee_id = employee.id
    current.sync_status = "LINKED"
    current.enrolled = True
    current.last_seen_at = current.last_seen_at or today_tashkent()
    audit(db, "face_link", actor.username, employee.id, {}, {"device_key": device_key, "hikvision_employee_no": employee_no})
    db.commit()
    return {"employee_id": employee.id, "device_key": device_key, "hikvision_employee_no": employee_no, "status": "LINKED"}


def unlink_face(db: Session, actor: User, identity_id: int) -> dict:
    row = db.get(HrDeviceIdentity, identity_id)
    if row is None:
        raise HrError("identity_not_found", 404)
    if row.employee_id:
        assert_visible(db, actor, row.employee_id)
    employee_id = row.employee_id
    row.employee_id = None
    row.enrolled = False
    row.sync_status = "UNLINKED"
    audit(db, "face_unlink", actor.username, employee_id, {"device_key": row.device_key, "hikvision_employee_no": row.hikvision_employee_no}, {"status": "UNLINKED"})
    db.commit()
    return {"id": row.id, "status": "UNLINKED"}


def history(db: Session, actor: User | None, limit: int = 100) -> list[dict]:
    allowed = visible_employee_ids(db, actor)
    query = db.query(HrAudit).order_by(HrAudit.id.desc())
    if allowed is not None:
        if not allowed:
            return []
        query = query.filter(HrAudit.employee_id.in_(allowed))
    rows = query.limit(min(200, max(1, limit))).all()
    return [
        {
            "id": row.id,
            "employee_id": row.employee_id,
            "action": row.action,
            "username": row.username,
            "created_at": row.created_at.isoformat() if row.created_at else "",
            "old_json": row.old_json,
            "new_json": row.new_json,
        }
        for row in rows
    ]


def workforce_stats(db: Session, actor: User | None) -> dict:
    allowed = visible_employee_ids(db, actor)
    query = db.query(HrEmployee.status, func.count(HrEmployee.id))
    if allowed is not None:
        if not allowed:
            query = query.filter(HrEmployee.id.in_({0}))
        else:
            query = query.filter(HrEmployee.id.in_(allowed))
    counts = {status: count for status, count in query.group_by(HrEmployee.status).all()}
    total = sum(counts.values())
    linked_query = db.query(func.count(func.distinct(HrDeviceIdentity.employee_id))).filter(HrDeviceIdentity.employee_id.isnot(None))
    if allowed is not None:
        linked_query = linked_query.filter(HrDeviceIdentity.employee_id.in_(allowed or {0}))
    linked = int(linked_query.scalar() or 0)
    incomplete_query = db.query(func.count(HrEmployee.id)).filter(or_(HrEmployee.department_id.is_(None), HrEmployee.position_id.is_(None), HrEmployee.full_name == ""))
    if allowed is not None:
        incomplete_query = incomplete_query.filter(HrEmployee.id.in_(allowed or {0}))
    from services.permissions import user_has_permission
    sees_pending = actor is None or actor.role in {"admin", "super_admin"} or user_has_permission(db, actor, "hr_view") or user_has_permission(db, actor, "hr_manage")
    return {
        "employees": total,
        "active": int(counts.get("ACTIVE", 0)),
        "inactive": int(counts.get("INACTIVE", 0)),
        "draft": int(counts.get("DRAFT", 0)),
        "departments": db.query(func.count(HrDepartment.id)).filter(HrDepartment.is_active.is_(True)).scalar() or 0,
        "brigades": db.query(func.count(MesTerminalBrigade.id)).filter(MesTerminalBrigade.is_active.is_(True)).scalar() or 0,
        "face_linked": linked,
        "face_unlinked": max(0, total - linked),
        "pending": db.query(func.count(HrPendingProfile.id)).filter(HrPendingProfile.status.in_(["NEW", "MATCH_REVIEW", "FILLING", "IN_REVIEW"])).scalar() or 0 if sees_pending else 0,
        "incomplete": int(incomplete_query.scalar() or 0),
    }


def export_employees(db: Session, actor: User | None, filters: dict) -> bytes:
    from openpyxl import Workbook
    page = employee_page(db, actor, {**filters, "export": True})
    book = Workbook()
    sheet = book.active
    sheet.title = "Kadrlar"
    sheet.append(["Tabel", "F.I.Sh.", "Telefon", "Bo'lim", "Lavozim", "Brigada", "Smena", "Qabul", "Holat", "Face ID"])
    for row in page["rows"]:
        sheet.append([
            row["employee_code"], row["full_name"], row["phone"], row["department"], row["position"],
            row["brigade"], row["shift"], row["hired_on"], row["status"], "ha" if row["face_linked"] else "yo'q",
        ])
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()
