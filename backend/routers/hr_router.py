"""HR API. It reads Hikvision identifiers already stored by attendance and does not call the device."""

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from auth.deps import get_current_user
from database import get_db
from hr.workforce import (
    archive_employee,
    create_employee,
    discovered_profiles,
    employee_page,
    export_employees,
    history,
    link_face,
    list_brigades,
    list_devices,
    list_shifts,
    save_brigade,
    save_department,
    save_position,
    unlink_face,
)
from hr.service import (
    HrError,
    apply_roster,
    assign_employee,
    brigade_kpi,
    complete_pending,
    daily_attendance,
    dashboard,
    ensure_catalogs,
    get_employee,
    list_employees,
    list_pending,
    preview_roster,
    rankings,
    record_kpi,
    request_correction,
    review_correction,
    save_shift,
    set_day_mark,
    today_tashkent,
    update_employee,
)
from hr.models import HrAttendanceCorrection, HrDepartment, HrKpiDefinition, HrPosition
from models import User
from services.permissions import user_has_permission

router = APIRouter(prefix="/hr", tags=["hr"])


class DecisionBody(BaseModel):
    decisions: list[dict]
    roster_text: str | None = None


class EmployeeBody(BaseModel):
    full_name: str | None = None
    phone: str | None = None
    address: str | None = None
    document_note: str | None = None
    photo_url: str | None = None
    job_title: str | None = None
    qualification: str | None = None
    hired_on: str | None = None
    left_on: str | None = None
    status: str | None = None
    user_id: int | None = None


class AssignmentBody(BaseModel):
    valid_from: str
    department_id: int | None = None
    position_id: int | None = None
    job_title: str | None = None
    mes_brigade_id: int | None = None
    shift_rule_id: int | None = None


class PendingBody(BaseModel):
    status: str | None = None
    full_name: str | None = None
    phone: str | None = None
    hired_on: str | None = None
    job_title: str | None = None
    department_id: int | None = None
    position_id: int | None = None
    shift_rule_id: int | None = None
    mes_brigade_id: int | None = None


class CorrectionBody(BaseModel):
    employee_id: int
    work_date: str
    requested_time: str = ""
    reason: str
    evidence_note: str = ""


class ReviewBody(BaseModel):
    approve: bool


class MarkBody(BaseModel):
    employee_id: int
    work_date: str
    status: str


class ShiftBody(BaseModel):
    id: int | None = None
    name: str
    start_hhmm: str
    end_hhmm: str
    break_minutes: int = 0
    grace_minutes: int = 0
    early_leave_grace_minutes: int = 0
    night_shift: bool = False
    weekdays: str = "1,2,3,4,5"


class KpiBody(BaseModel):
    employee_id: int
    period_key: str
    facts: list[dict] | None = None


class EmployeeCreateBody(BaseModel):
    employee_code: str
    full_name: str
    phone: str = ""
    address: str = ""
    document_note: str = ""
    photo_url: str = ""
    job_title: str = ""
    qualification: str = ""
    hired_on: str = ""
    status: str = "DRAFT"
    department_id: int | None = None
    position_id: int | None = None
    mes_brigade_id: int | None = None
    shift_rule_id: int | None = None
    user_id: int | None = None


class DepartmentBody(BaseModel):
    id: int | None = None
    code: str = ""
    name: str
    kind: str = "DEPARTMENT"
    responsible_name: str = ""
    is_active: bool = True
    mes_brigade_id: int | None = None


class PositionBody(BaseModel):
    id: int | None = None
    code: str = ""
    name: str
    profession_key: str = ""
    description: str = ""
    is_active: bool = True


class BrigadeBody(BaseModel):
    id: int | None = None
    name: str
    brigadier_user_id: int | None = None
    hr_department_id: int | None = None
    shift_rule_id: int | None = None
    is_active: bool = True


class FaceLinkBody(BaseModel):
    device_key: str
    hikvision_employee_no: str
    confirm: bool = False


def _call(db: Session, action):
    try:
        return action()
    except HrError as exc:
        db.rollback()
        raise HTTPException(status_code=exc.status_code, detail=exc.code) from exc


def _view(db: Session, user: User) -> None:
    if user.role in {"admin", "super_admin"} or user_has_permission(db, user, "hr_view"):
        return
    if user_has_permission(db, user, "hr_manage"):
        return
    raise HTTPException(status_code=403, detail="hr_view_required")


def _manage(db: Session, user: User) -> None:
    if user.role in {"admin", "super_admin"} or user_has_permission(db, user, "hr_manage"):
        return
    raise HTTPException(status_code=403, detail="hr_manage_required")


def _approve(db: Session, user: User) -> None:
    if user.role in {"admin", "super_admin"} or user_has_permission(db, user, "hr_approve"):
        return
    raise HTTPException(status_code=403, detail="hr_approve_required")


@router.get("/dashboard")
def hr_dashboard(work_date: str = "", db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return dashboard(db, user, work_date or today_tashkent())


@router.get("/roster/preview")
def hr_roster_preview(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _manage(db, user)
    return _call(db, lambda: preview_roster(db))


@router.post("/roster/apply")
def hr_roster_apply(body: DecisionBody, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _manage(db, user)
    return _call(db, lambda: apply_roster(db, user, body.decisions, text=body.roster_text))


@router.get("/employees")
def hr_employees(
    q: str = "",
    status: str = "",
    department_id: int | None = None,
    position_id: int | None = None,
    mes_brigade_id: int | None = None,
    shift_rule_id: int | None = None,
    face: str = "",
    page: int = 1,
    page_size: int = 25,
    sort: str = "employee_code",
    direction: str = "asc",
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    return employee_page(db, user, {
        "q": q, "status": status, "department_id": department_id, "position_id": position_id,
        "mes_brigade_id": mes_brigade_id, "shift_rule_id": shift_rule_id, "face": face,
        "page": page, "page_size": page_size, "sort": sort, "direction": direction,
    })


@router.get("/employees/export")
def hr_employees_export(
    q: str = "",
    status: str = "",
    department_id: int | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    payload = export_employees(db, user, {"q": q, "status": status, "department_id": department_id})
    return StreamingResponse(iter([payload]), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": "attachment; filename=kadrlar.xlsx"})


@router.post("/employees")
def hr_employee_create(body: EmployeeCreateBody, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _manage(db, user)
    return _call(db, lambda: create_employee(db, user, body.model_dump()))


@router.post("/employees/{employee_id}/archive")
def hr_employee_archive(employee_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _manage(db, user)
    return _call(db, lambda: archive_employee(db, user, employee_id))


@router.post("/employees/{employee_id}/face")
def hr_face_link(employee_id: int, body: FaceLinkBody, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _manage(db, user)
    return _call(db, lambda: link_face(db, user, employee_id, body.model_dump()))


@router.delete("/face/{identity_id}")
def hr_face_unlink(identity_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _manage(db, user)
    return _call(db, lambda: unlink_face(db, user, identity_id))


@router.get("/employees/{employee_id}")
def hr_employee(employee_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _call(db, lambda: get_employee(db, user, employee_id))


@router.put("/employees/{employee_id}")
def hr_employee_update(employee_id: int, body: EmployeeBody, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _manage(db, user)
    return _call(db, lambda: update_employee(db, user, employee_id, body.model_dump()))


@router.post("/employees/{employee_id}/assignment")
def hr_assignment(employee_id: int, body: AssignmentBody, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _manage(db, user)
    return _call(db, lambda: assign_employee(db, user, employee_id, body.model_dump()))


@router.get("/pending")
def hr_pending(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _view(db, user)
    return {"rows": list_pending(db)}


@router.post("/pending/{pending_id}")
def hr_pending_update(pending_id: int, body: PendingBody, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _manage(db, user)
    return _call(db, lambda: complete_pending(db, user, pending_id, body.model_dump()))


@router.get("/attendance")
def hr_attendance(
    work_date: str = "",
    department_id: int | None = None,
    position_id: int | None = None,
    mes_brigade_id: int | None = None,
    status: str = "",
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if user.role not in {"admin", "super_admin"} and not (
        user_has_permission(db, user, "hr_view") or user_has_permission(db, user, "attendance_view")
    ):
        pass
    return daily_attendance(db, user, work_date or today_tashkent(), {
        "department_id": department_id,
        "position_id": position_id,
        "mes_brigade_id": mes_brigade_id,
        "status": status,
    })


@router.post("/attendance/corrections")
def hr_correction(body: CorrectionBody, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _call(db, lambda: request_correction(db, user, body.employee_id, body.model_dump()))


@router.get("/attendance/corrections")
def hr_corrections(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _view(db, user)
    rows = db.query(HrAttendanceCorrection).order_by(HrAttendanceCorrection.id.desc()).limit(200).all()
    return {"rows": [{"id": row.id, "employee_id": row.employee_id, "work_date": row.work_date, "status": row.status, "reason": row.reason, "requested_by": row.requested_by, "reviewed_by": row.reviewed_by} for row in rows]}


@router.post("/attendance/corrections/{correction_id}/review")
def hr_correction_review(correction_id: int, body: ReviewBody, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _approve(db, user)
    return _call(db, lambda: review_correction(db, user, correction_id, body.approve))


@router.post("/attendance/marks")
def hr_mark(body: MarkBody, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _manage(db, user)
    return _call(db, lambda: set_day_mark(db, user, body.employee_id, body.work_date, body.status) or {"ok": True})


@router.get("/departments")
def hr_departments(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.query(HrDepartment).order_by(HrDepartment.name_source).all()
    return {"rows": [{"id": row.id, "code": row.code, "name": row.name_source, "kind": row.kind, "responsible_name": row.responsible_name or "", "is_active": row.is_active, "mes_brigade_id": row.mes_brigade_id} for row in rows]}


@router.post("/departments")
def hr_department_save(body: DepartmentBody, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _manage(db, user)
    return _call(db, lambda: save_department(db, user, body.model_dump()))


@router.get("/positions")
def hr_positions(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.query(HrPosition).order_by(HrPosition.name_source).all()
    return {"rows": [{"id": row.id, "code": row.code, "name": row.name_source, "profession_key": row.normalized_key, "description": row.description or "", "is_active": row.is_active} for row in rows]}


@router.post("/positions")
def hr_position_save(body: PositionBody, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _manage(db, user)
    return _call(db, lambda: save_position(db, user, body.model_dump()))


@router.get("/brigades")
def hr_brigades(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return {"rows": list_brigades(db, user)}


@router.post("/brigades")
def hr_brigade_save(body: BrigadeBody, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _manage(db, user)
    return _call(db, lambda: save_brigade(db, user, body.model_dump()))


@router.get("/shifts")
def hr_shifts(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return {"rows": list_shifts(db)}


@router.get("/devices")
def hr_devices(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if user.role not in {"admin", "super_admin"} and not (
        user_has_permission(db, user, "hr_view")
        or user_has_permission(db, user, "hr_manage")
        or user_has_permission(db, user, "attendance_view")
    ):
        raise HTTPException(status_code=403, detail="hr_permission_denied")
    return {"rows": list_devices(db)}


@router.get("/discovered")
def hr_discovered(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _view(db, user)
    return {"rows": discovered_profiles(db)}


@router.get("/history")
def hr_history(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return {"rows": history(db, user)}


@router.post("/shifts")
def hr_shift(body: ShiftBody, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _manage(db, user)
    return _call(db, lambda: save_shift(db, user, body.model_dump()))


@router.post("/kpi/snapshots")
def hr_kpi(body: KpiBody, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _manage(db, user)
    ensure_catalogs(db)
    return _call(db, lambda: record_kpi(db, body.employee_id, body.period_key, body.facts))


@router.get("/kpi/rankings")
def hr_rankings(period_key: str, profession_key: str = "", db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return rankings(db, user, period_key, profession_key)


@router.get("/kpi/brigades/{brigade_id}")
def hr_brigade_kpi(brigade_id: int, period_key: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    allowed = None
    from hr.service import visible_employee_ids
    allowed = visible_employee_ids(db, user)
    if allowed is not None:
        from hr.models import HrEmployee
        member = db.query(HrEmployee).filter(HrEmployee.mes_brigade_id == brigade_id, HrEmployee.id.in_(allowed)).first()
        if member is None:
            raise HTTPException(status_code=403, detail="hr_scope_denied")
    return brigade_kpi(db, brigade_id, period_key)


@router.get("/kpi/definitions")
def hr_kpi_definitions(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.query(HrKpiDefinition).filter(HrKpiDefinition.is_active.is_(True)).all()
    return {"rows": [{"profession_key": row.profession_key, "name": row.name, "weight": row.weight, "formula": row.formula_note} for row in rows]}
