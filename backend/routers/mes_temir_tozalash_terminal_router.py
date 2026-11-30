from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from auth.deps import get_current_user
from database import get_db
from models import MesProductionStage, User
from services.mes_jobs import load_job
from services.mes_temir_tozalash_terminal import (
    accept_temir_tozalash_job,
    complete_temir_tozalash_job,
    get_temir_tozalash_stages,
    list_temir_tozalash_queue,
    serialize_terminal_job,
    start_temir_tozalash_job,
    update_temir_tozalash_quantities,
    temir_tozalash_dashboard as build_temir_tozalash_dashboard,
    temir_tozalash_stage_ids,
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
    brigade_assigned_to_stage,
    resolve_brigade_for_brigadier,
    user_has_brigade_terminal_access,
    validate_worker_ids,
)

router = APIRouter(prefix="/mes/terminal/temir-tozalash", tags=["mes-terminal-temir-tozalash"])


@router.get("/brigade")
def temir_tozalash_brigade(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_temir_tozalash_terminal(db, user)

    ids = temir_tozalash_stage_ids(db)
    stage = next(
        (stage for stage_id in ids if (stage := db.get(MesProductionStage, stage_id))),
        None,
    )
    if not stage:
        raise HTTPException(
            status_code=404,
            detail="Temir tozalash production stage not found",
        )

    try:
        brigade = resolve_brigade_for_brigadier(
            db,
            stage_id=stage.id,
            user_id=user.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    members = [
        member.user
        for member in brigade.members
        if member.is_active and member.user and member.user.is_active
    ]

    def profile(user_obj):
        profile = getattr(user_obj, "identity_profile", None)
        return {
            "id": user_obj.id,
            "username": user_obj.username,
            "full_name": (
                getattr(profile, "full_name", None) or user_obj.username
            ),
            "employee_id": getattr(profile, "employee_id", None) or "",
            "position": getattr(profile, "position", None)
            or user_obj.department
            or "",
        }

    return {
        "id": brigade.id,
        "name": brigade.name,
        "is_brigadier": brigade.brigadier_user_id == user.id,
        "brigadier": profile(user),
        "members": [profile(member) for member in members],
    }


class BomQuantityItem(BaseModel):
    bom_line_id: int
    completed_quantity: Optional[float] = Field(None, ge=0)
    accepted_quantity: Optional[float] = Field(None, ge=0)
    rejected_quantity: Optional[float] = Field(None, ge=0)


class QuantitiesUpdate(BaseModel):
    lines: list[BomQuantityItem]


def _require_temir_tozalash_terminal(db: Session, user: User) -> None:
    if user_has_permission(db, user, "mes_terminal_temir_tozalash"):
        return

    stage = (
        db.query(MesProductionStage)
        .filter(
            MesProductionStage.name == "Temir tozalash",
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


def _temir_tozalash_stages_or_503(db: Session):
    stages = get_temir_tozalash_stages(db)
    if not stages:
        raise HTTPException(status_code=503, detail="Welding production stages are not configured")
    return stages


@router.get("/dashboard")
def temir_tozalash_dashboard(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_temir_tozalash_terminal(db, user)
    stages = _temir_tozalash_stages_or_503(db)
    ids = {s.id for s in stages}
    stats = build_temir_tozalash_dashboard(db, ids)
    return {
        "stages": [{"id": s.id, "name": s.name, "department": s.department} for s in stages],
        **stats,
    }


@router.get("/queue")
def temir_tozalash_queue(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_temir_tozalash_terminal(db, user)
    stages = _temir_tozalash_stages_or_503(db)
    ids = {s.id for s in stages}
    jobs = list_temir_tozalash_queue(db, ids)
    selected_project_id = selected_terminal_project_id(db, user, stages[0].id) if stages else None
    jobs = filter_terminal_queue_by_project(jobs, selected_project_id)
    return {
        "stages": [{"id": s.id, "name": s.name, "department": s.department} for s in stages],
        "jobs": jobs,
        "details": queue_details(db, selected_project_id, ("TEMIR",)),
        "selected_project_id": selected_project_id,
    }


@router.get("/jobs/{job_id}")
def temir_tozalash_job_detail(
    job_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_temir_tozalash_terminal(db, user)
    stages = _temir_tozalash_stages_or_503(db)
    ids = {s.id for s in stages}
    job = load_job(db, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    require_terminal_project_context(db, user, job, stages[0].id)
    return serialize_terminal_job(job, ids, include_bom=True)


@router.post("/jobs/{job_id}/accept")
def temir_tozalash_accept_job(
    job_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_temir_tozalash_terminal(db, user)
    ids = temir_tozalash_stage_ids(db)
    job = load_job(db, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    try:
        stage = next(
            (stage for stage_id in ids if (stage := db.get(MesProductionStage, stage_id))),
            None,
        )
        if not stage:
            raise ValueError("Temir tozalash production stage not found")

        require_project_job_permission(
            db,
            user,
            job,
            "production_projects_execute",
            terminal_stage_id=stage.id,
        )

        brigade = resolve_brigade_for_brigadier(
            db,
            stage_id=stage.id,
            user_id=user.id,
        )

        step = next(
            (row for row in job.route_steps if row.stage_id in ids),
            None,
        )
        if not step:
            raise ValueError("Job has no Temir tozalash route step")

        if step.brigade_id and step.brigade_id != brigade.id:
            raise ValueError("Job ushbu brigadaga boshqa brigada tomonidan qabul qilingan")

        step.brigade_id = brigade.id
        step.accepted_by_user_id = user.id

        accept_temir_tozalash_job(db, job, ids, user.username)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.commit()
    return serialize_terminal_job(load_job(db, job_id), ids, include_bom=True)


@router.post("/jobs/{job_id}/start")
def temir_tozalash_start_job(
    job_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_temir_tozalash_terminal(db, user)
    ids = temir_tozalash_stage_ids(db)
    job = load_job(db, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    stage = next(
        (stage for stage_id in ids if (stage := db.get(MesProductionStage, stage_id))),
        None,
    )
    if not stage:
        raise HTTPException(status_code=404, detail="Temir tozalash production stage not found")

    require_project_job_permission(
        db,
        user,
        job,
        "production_projects_execute",
        terminal_stage_id=stage.id,
    )

    try:
        start_temir_tozalash_job(db, job, ids, user.username)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.commit()
    return serialize_terminal_job(load_job(db, job_id), ids, include_bom=True)


class CompletePayload(BaseModel):
    worker_user_ids: list[int] = Field(default_factory=list)


@router.post("/jobs/{job_id}/complete")
def temir_tozalash_complete_job(
    job_id: int,
    data: CompletePayload,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_temir_tozalash_terminal(db, user)

    ids = temir_tozalash_stage_ids(db)
    job = load_job(db, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    stage = next(
        (stage for stage_id in ids if (stage := db.get(MesProductionStage, stage_id))),
        None,
    )
    if not stage:
        raise HTTPException(
            status_code=404,
            detail="Temir tozalash production stage not found",
        )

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
            if step.stage_id in ids
        ),
        None,
    )
    if not route_step:
        raise HTTPException(
            status_code=400,
            detail="Temir tozalash route step not found",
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

        complete_temir_tozalash_job(db, job, ids, user.username)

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
    return serialize_terminal_job(load_job(db, job_id), ids, include_bom=True)


@router.put("/jobs/{job_id}/quantities")
def temir_tozalash_update_quantities(
    job_id: int,
    data: QuantitiesUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_temir_tozalash_terminal(db, user)
    ids = temir_tozalash_stage_ids(db)
    job = load_job(db, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    stage = next(
        (stage for stage_id in ids if (stage := db.get(MesProductionStage, stage_id))),
        None,
    )
    if not stage:
        raise HTTPException(
            status_code=404,
            detail="Temir tozalash production stage not found",
        )

    require_project_job_permission(
        db,
        user,
        job,
        "production_projects_execute",
        terminal_stage_id=stage.id,
    )

    if not data.lines:
        raise HTTPException(status_code=400, detail="No quantity lines provided")
    try:
        payload_lines = [item.model_dump(exclude_none=True) for item in data.lines]
        auto_completed = update_temir_tozalash_quantities(db, job, ids, user.username, payload_lines)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.commit()
    result = serialize_terminal_job(load_job(db, job_id), ids, include_bom=True)
    result["auto_completed"] = auto_completed
    return result

bind_detail_actions(router, require_access=_require_temir_tozalash_terminal, operation_codes=("TEMIR",))

