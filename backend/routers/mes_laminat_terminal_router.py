from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import or_
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, joinedload

from auth.deps import get_current_user
from database import get_db
from models import (
    MesJobLaminateTask,
    MesProductionJob,
    MesJobLaminateLine,
    MesProductionStage,
    MesTerminalBrigadeMember,
    User,
)
from services.permissions import require_terminal_project_context, user_has_permission
from services.production_brigades import (
    brigade_assigned_to_stage,
    resolve_brigade_for_brigadier,
    user_has_brigade_terminal_access,
)
from services.mes_jobs import load_job
from services.mes_terminal_common import (
    filter_terminal_queue_by_project,
    selected_terminal_project_id,
)
from services.terminal_detail_routes import bind_detail_actions, queue_details

router = APIRouter(prefix="/mes/terminal/laminat", tags=["mes-terminal-laminat"])


class LineQuantity(BaseModel):
    line_id: int
    completed_quantity: float = Field(ge=0)
    rejected_quantity: float = Field(ge=0)


class LinesPayload(BaseModel):
    lines: list[LineQuantity]


def _stage(db: Session):
    stage = (
        db.query(MesProductionStage)
        .filter(
            MesProductionStage.name == "Laminat",
            MesProductionStage.is_active.is_(True),
        )
        .first()
    )
    if not stage:
        raise HTTPException(status_code=503, detail="Laminat bosqichi sozlanmagan")
    return stage


def _access(db: Session, user: User):
    stage = _stage(db)
    if user_has_permission(db, user, "mes_terminal_laminat"):
        return stage
    if user_has_brigade_terminal_access(
        db, user_id=user.id, stage_id=stage.id
    ):
        return stage
    raise HTTPException(status_code=403, detail="Laminat terminaliga ruxsat yo‘q")


def _task_query(db: Session):
    return db.query(MesJobLaminateTask).options(
        joinedload(MesJobLaminateTask.job),
        joinedload(MesJobLaminateTask.brigade),
        joinedload(MesJobLaminateTask.lines).joinedload(MesJobLaminateLine.source_line),
    )


def _drawing_for_source(job, source) -> str:
    if job is None or source is None:
        return ""
    for bom_line in job.bom_lines or []:
        if source.part_id and bom_line.part_id == source.part_id and bom_line.drawing_url:
            return bom_line.drawing_url
    return ""


def _serialize(task):
    job = task.job
    lines = []
    for row in task.lines or []:
        source = row.source_line
        if source is None:
            continue
        allocated = float(source.allocated_quantity or 0)
        length = float(source.length_mm or 0)
        width = float(source.width_mm or 0)
        lines.append({
            "id": row.id,
            "source_yigish_line_id": source.id,
            "part_number": source.part_number,
            "part_name": source.part_name,
            "length_mm": length,
            "width_mm": width,
            "thickness_mm": float(source.thickness_mm or 0),
            "area_per_piece_m2": length * width / 1_000_000,
            "total_area_m2": length * width * allocated / 1_000_000,
            "allocated_quantity": allocated,
            "completed_quantity": float(row.completed_quantity or 0),
            "rejected_quantity": float(row.rejected_quantity or 0),
            "remaining_quantity": max(
                allocated - float(row.completed_quantity or 0)
                - float(row.rejected_quantity or 0), 0
            ),
            "unit": source.unit or "dona",
            "notes": row.notes or source.notes or "",
            "drawing_url": _drawing_for_source(job, source),
        })
    return {
        "id": task.id,
        "job_id": task.job_id,
        "job_number": job.job_number if job else "",
        "project_id": job.project_id if job else None,
        "project": ({
            "code": job.project.project_code,
            "name": job.project.project_name,
        } if job and job.project else None),
        "template_name": job.template.name if job and job.template else "",
        "quantity": float(job.quantity or 0) if job else 0,
        "job_status": job.status if job else "",
        "status": task.status,
        "brigade_id": task.brigade_id,
        "brigade_name": task.brigade.name if task.brigade else "",
        "accepted_by_user_id": task.accepted_by_user_id,
        "accepted_at": task.accepted_at,
        "started_at": task.started_at,
        "completed_at": task.completed_at,
        "created_at": task.created_at,
        "lines": lines,
    }


def _guard_project(db: Session, user: User, stage: MesProductionStage, task: MesJobLaminateTask) -> None:
    require_terminal_project_context(db, user, task.job, stage.id)


def _get_task(db: Session, job_id: int):
    task = _task_query(db).filter(
        MesJobLaminateTask.job_id == job_id
    ).first()
    if not task:
        raise HTTPException(status_code=404, detail="Laminat topshirig‘i topilmadi")
    if not task.job or task.job.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Ishlab chiqarish topshirig‘i topilmadi")
    # LAMINAT is an independent parallel workflow.
    # Main production may finish before laminate processing is completed.
    if task.job.status not in ("released", "in_progress", "completed"):
        raise HTTPException(status_code=409, detail="Ishlab chiqarish topshirig‘i faol emas")
    return task


def _require_brigadier(db: Session, user: User, stage_id: int):
    try:
        return resolve_brigade_for_brigadier(
            db, stage_id=stage_id, user_id=user.id
        )
    except ValueError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


def _require_task_brigadier(task, user: User):
    if not task.brigade_id or task.accepted_by_user_id != user.id:
        raise HTTPException(
            status_code=403,
            detail="Bu topshiriqni qabul qilgan brigadir amal bajarishi mumkin",
        )


@router.get("/brigade")
def laminat_brigade(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    stage = _access(db, user)
    brigade = (
        db.query(MesJobLaminateTask.brigade_id)
        .filter(MesJobLaminateTask.accepted_by_user_id == user.id)
        .first()
    )
    return {
        "stage": {"id": stage.id, "name": stage.name},
        "brigade_id": brigade[0] if brigade else None,
    }


@router.get("/queue")
def laminat_queue(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    stage = _access(db, user)
    tasks = (
        _task_query(db)
        .join(MesJobLaminateTask.job)
        .filter(
            MesJobLaminateTask.status.in_(("pending", "accepted", "in_progress")),
            or_(
                MesProductionJob.project_id.is_(None),
                MesProductionJob.project.has(archived_at=None),
            ),
        )
        .order_by(MesJobLaminateTask.created_at, MesJobLaminateTask.id)
        .all()
    )
    jobs = [_serialize(task) for task in tasks]
    selected_project_id = selected_terminal_project_id(db, user, stage.id)
    jobs = filter_terminal_queue_by_project(jobs, selected_project_id)

    return {
        "stage": {"id": stage.id, "name": stage.name},
        "jobs": jobs,
        "details": queue_details(db, selected_project_id, ("LAMINAT", "KESISH", "QIRRA")),
        "selected_project_id": selected_project_id,
    }


@router.get("/jobs/{job_id}")
def laminat_job(
    job_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    stage = _access(db, user)
    task = _get_task(db, job_id)
    _guard_project(db, user, stage, task)
    return _serialize(task)


@router.post("/jobs/{job_id}/accept")
def laminat_accept(
    job_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    stage = _access(db, user)
    task = _get_task(db, job_id)
    _guard_project(db, user, stage, task)
    if task.status != "pending":
        raise HTTPException(status_code=409, detail="Topshiriq allaqachon qabul qilingan")
    brigade = _require_brigadier(db, user, stage.id)
    task.brigade_id = brigade.id
    task.accepted_by_user_id = user.id
    task.accepted_at = datetime.utcnow()
    task.status = "accepted"
    task.updated_at = datetime.utcnow()
    db.commit()
    return _serialize(_get_task(db, job_id))


@router.post("/jobs/{job_id}/start")
def laminat_start(
    job_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    stage = _access(db, user)
    task = _get_task(db, job_id)
    _guard_project(db, user, stage, task)
    _require_task_brigadier(task, user)
    if task.status != "accepted":
        raise HTTPException(status_code=409, detail="Avval topshiriqni qabul qiling")
    task.status = "in_progress"
    task.started_at = datetime.utcnow()
    task.updated_at = datetime.utcnow()
    db.commit()
    return _serialize(_get_task(db, job_id))


@router.put("/jobs/{job_id}/lines")
def laminat_update_lines(
    job_id: int,
    data: LinesPayload,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    stage = _access(db, user)
    task = _get_task(db, job_id)
    _guard_project(db, user, stage, task)
    _require_task_brigadier(task, user)
    if task.status != "in_progress":
        raise HTTPException(status_code=409, detail="Avval ishni boshlang")

    line_map = {row.id: row for row in task.lines or []}
    for item in data.lines:
        row = line_map.get(item.line_id)
        if not row:
            raise HTTPException(status_code=404, detail=f"Detal topilmadi: {item.line_id}")
        source = row.source_line
        allocated = float(source.allocated_quantity or 0)
        if item.completed_quantity + item.rejected_quantity > allocated:
            raise HTTPException(
                status_code=400,
                detail=f"{source.part_name}: bajarilgan va brak miqdori ajratilgan miqdordan oshmasin",
            )
        row.completed_quantity = item.completed_quantity
        row.rejected_quantity = item.rejected_quantity
        row.updated_at = datetime.utcnow()

    db.commit()
    return _serialize(_get_task(db, job_id))


@router.post("/jobs/{job_id}/complete")
def laminat_complete(
    job_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    stage = _access(db, user)
    task = _get_task(db, job_id)
    _guard_project(db, user, stage, task)
    _require_task_brigadier(task, user)
    if task.status != "in_progress":
        raise HTTPException(status_code=409, detail="Ish boshlanmagan")

    incomplete = []
    for row in task.lines or []:
        source = row.source_line
        allocated = float(source.allocated_quantity or 0)
        accounted = float(row.completed_quantity or 0) + float(row.rejected_quantity or 0)
        if accounted < allocated:
            incomplete.append(source.part_name)

    if incomplete:
        raise HTTPException(
            status_code=409,
            detail={"message": "Barcha detallar bo‘yicha miqdorni kiriting", "lines": incomplete},
        )

    task.status = "completed"
    task.completed_at = datetime.utcnow()
    task.updated_at = datetime.utcnow()
    db.commit()
    return _serialize(_get_task(db, job_id))

def _require_laminat_terminal(db, user):
    _access(db, user)

bind_detail_actions(router, require_access=_require_laminat_terminal, operation_codes=("LAMINAT", "KESISH", "QIRRA"))

