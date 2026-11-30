from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from auth.deps import get_current_user
from database import get_db
from models import MesJobRouteStep, MesProductionStage, User
from services.mes_jobs import load_job
from services.mes_lazer_terminal import (
    accept_lazer_job,
    complete_lazer_job,
    get_lazer_stage,
    list_lazer_queue,
    serialize_terminal_job,
    start_lazer_job,
    update_lazer_quantities,
)
from services.permissions import (
    require_project_job_permission,
    require_terminal_project_context,
    user_has_permission,
)
from services.mes_terminal_common import filter_terminal_queue_by_project, selected_terminal_project_id
from services.terminal_detail_routes import bind_detail_actions, queue_details
from services.production_brigades import (
    attach_participants_to_operation,
    resolve_brigade_for_brigadier,
    user_has_brigade_terminal_access,
    validate_worker_ids,
)

router = APIRouter(prefix="/mes/terminal/lazer", tags=["mes-terminal-lazer"])


@router.get("/brigade")
def lazer_brigade(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_lazer_terminal(db, user)

    stage = _lazer_stage_or_404(db)

    try:
        brigade = resolve_brigade_for_brigadier(
            db,
            stage_id=stage.id,
            user_id=user.id,
        )
    except ValueError as exc:
        # Terminal access was already checked. Not being the brigadier is an
        # empty assignment, not a denied terminal.
        return {
            "brigade": None,
            "brigadier": None,
            "members": [],
            "is_brigadier": False,
            "message": str(exc),
        }

    members = [
        member.user
        for member in brigade.members
        if member.is_active and member.user and member.user.is_active
    ]

    def profile(user_obj):
        identity = getattr(user_obj, "identity_profile", None)
        return {
            "id": user_obj.id,
            "full_name": (
                getattr(identity, "full_name", None)
                or getattr(user_obj, "full_name", None)
                or user_obj.username
            ),
            "username": user_obj.username,
            "employee_id": getattr(identity, "employee_id", None),
            "position": getattr(identity, "position", None),
        }

    return {
        "brigade": {
            "id": brigade.id,
            "name": brigade.name,
        },
        "brigadier": profile(user),
        "members": [profile(member) for member in members],
        "is_brigadier": True,
    }


class BomQuantityItem(BaseModel):
    bom_line_id: int
    completed_quantity: float = Field(ge=0)


class QuantitiesUpdate(BaseModel):
    lines: list[BomQuantityItem]


def _require_lazer_terminal(db: Session, user: User) -> None:
    if user_has_permission(db, user, "mes_terminal_lazer"):
        return

    stage = (
        db.query(MesProductionStage)
        .filter(
            MesProductionStage.name == "Lazer",
            MesProductionStage.is_active.is_(True),
        )
        .first()
    )

    if stage and user_has_brigade_terminal_access(
        db,
        user_id=user.id,
        stage_id=stage.id,
    ):
        return

    raise HTTPException(
        status_code=403,
        detail="Bu terminalga kirish uchun terminal ruxsati yoki unga biriktirilgan faol brigada kerak",
    )


def _lazer_stage_or_404(db: Session):
    stage = get_lazer_stage(db)
    if not stage:
        raise HTTPException(status_code=503, detail="Lazer production stage is not configured")
    return stage


@router.get("/queue")
def lazer_queue(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_lazer_terminal(db, user)
    stage = _lazer_stage_or_404(db)
    jobs = list_lazer_queue(db, stage.id)
    selected_project_id = selected_terminal_project_id(db, user, stage.id)
    jobs = filter_terminal_queue_by_project(jobs, selected_project_id)
    return {
        "stage": {"id": stage.id, "name": stage.name, "department": stage.department},
        "jobs": jobs,
        "details": queue_details(db, selected_project_id, ("LAZER",)),
        "selected_project_id": selected_project_id,
    }


@router.get("/jobs/{job_id}")
def lazer_job_detail(
    job_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_lazer_terminal(db, user)
    stage = _lazer_stage_or_404(db)
    job = load_job(db, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    require_terminal_project_context(db, user, job, stage.id)
    return serialize_terminal_job(job, stage.id, include_bom=True)


@router.post("/jobs/{job_id}/accept")
def lazer_accept_job(
    job_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_lazer_terminal(db, user)
    stage = _lazer_stage_or_404(db)
    job = load_job(db, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    require_project_job_permission(
        db,
        user,
        job,
        "production_projects_execute",
        terminal_stage_id=stage.id,
    )

    try:
        brigade = resolve_brigade_for_brigadier(
            db,
            stage_id=stage.id,
            user_id=user.id,
        )

        step = (
            db.query(MesJobRouteStep)
            .filter(
                MesJobRouteStep.job_id == job.id,
                MesJobRouteStep.stage_id == stage.id,
            )
            .first()
        )
        if not step:
            raise ValueError("Lazer bosqichi topilmadi")

        if step.brigade_id is not None and step.brigade_id != brigade.id:
            raise ValueError(
                "Bu ish boshqa brigadaga biriktirilgan"
            )

        if (
            step.accepted_by_user_id is not None
            and step.accepted_by_user_id != user.id
        ):
            raise ValueError(
                "Bu ishni boshqa brigadir qabul qilgan"
            )

        step.brigade_id = brigade.id
        step.accepted_by_user_id = user.id

        accept_lazer_job(db, job, stage.id, user.username)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.commit()
    return serialize_terminal_job(load_job(db, job_id), stage.id, include_bom=True)


@router.post("/jobs/{job_id}/start")
def lazer_start_job(
    job_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_lazer_terminal(db, user)
    stage = _lazer_stage_or_404(db)
    job = load_job(db, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    require_project_job_permission(db, user, job, "production_projects_execute", terminal_stage_id=stage.id)
    try:
        start_lazer_job(db, job, stage.id, user.username)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.commit()
    return serialize_terminal_job(load_job(db, job_id), stage.id, include_bom=True)


class CompletePayload(BaseModel):
    worker_user_ids: list[int] = Field(default_factory=list)


@router.post("/jobs/{job_id}/complete")
def lazer_complete_job(
    job_id: int,
    data: CompletePayload,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_lazer_terminal(db, user)

    stage = _lazer_stage_or_404(db)
    job = load_job(db, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    require_project_job_permission(
        db,
        user,
        job,
        "production_projects_execute",
        terminal_stage_id=stage.id,
    )

    route_step = next(
        (
            step
            for step in (job.route_steps or [])
            if step.stage_id == stage.id
        ),
        None,
    )
    if not route_step:
        raise HTTPException(
            status_code=400,
            detail="Lazer route step not found",
        )

    if route_step.accepted_by_user_id != user.id:
        raise HTTPException(
            status_code=403,
            detail="Only the brigadier who accepted this job can complete it",
        )

    try:
        brigade = resolve_brigade_for_brigadier(
            db,
            stage_id=stage.id,
            user_id=user.id,
        )

        workers = validate_worker_ids(
            db,
            brigade=brigade,
            worker_user_ids=data.worker_user_ids,
        )

        complete_lazer_job(
            db,
            job,
            stage.id,
            user.username,
        )

        from models import ProjectProductionOperation

        operations = (
            db.query(ProjectProductionOperation)
            .filter(
                ProjectProductionOperation.job_id == job.id,
                ProjectProductionOperation.route_step_id == route_step.id,
            )
            .all()
        )

        for operation in operations:
            attach_participants_to_operation(
                db,
                operation=operation,
                brigade=brigade,
                brigadier=user,
                workers=workers,
                started_at=route_step.started_at,
                completed_at=route_step.completed_at,
            )

    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    db.commit()

    return serialize_terminal_job(
        load_job(db, job_id),
        stage.id,
        include_bom=True,
    )


@router.put("/jobs/{job_id}/quantities")
def lazer_update_quantities(
    job_id: int,
    data: QuantitiesUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_lazer_terminal(db, user)
    stage = _lazer_stage_or_404(db)
    job = load_job(db, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    require_project_job_permission(db, user, job, "production_projects_execute", terminal_stage_id=stage.id)
    if not data.lines:
        raise HTTPException(status_code=400, detail="No quantity lines provided")
    try:
        auto_completed = update_lazer_quantities(
            db,
            job,
            stage.id,
            user.username,
            [(item.bom_line_id, item.completed_quantity) for item in data.lines],
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.commit()
    payload = serialize_terminal_job(load_job(db, job_id), stage.id, include_bom=True)
    payload["auto_completed"] = auto_completed
    payload["surplus_candidates"] = [
        {"bom_line_id": line.id, "part_number": line.part_number, "part_name": line.part_name,
         "required_quantity": float(line.allocated_quantity or 0), "completed_quantity": float(line.completed_quantity or 0),
         "surplus_quantity": float(line.completed_quantity or 0) - float(line.allocated_quantity or 0) - float(line.surplus_stocked_quantity or 0)}
        for line in (load_job(db, job_id).bom_lines or []) if float(line.completed_quantity or 0) - float(line.allocated_quantity or 0) - float(line.surplus_stocked_quantity or 0) > 0
    ]
    return payload

bind_detail_actions(router, require_access=_require_lazer_terminal, operation_codes=("LAZER",))

