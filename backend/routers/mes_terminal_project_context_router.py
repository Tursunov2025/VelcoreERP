from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session, joinedload

from auth.deps import get_current_user
from database import get_db
from models import (
    MesProductionJob,
    MesProductionStage,
    MesTerminalProjectContext,
    ProductionProject,
    User,
)
from services.mes_terminal_common import get_active_step
from services.production_brigades import user_has_brigade_terminal_access

router = APIRouter(
    prefix="/mes/terminal/project-context",
    tags=["mes-terminal-project-context"],
)


class ProjectContextPayload(BaseModel):
    stage_id: int
    project_id: int


def _session_id_from_user(user: User) -> int:
    session_id = getattr(user, "_session_id", None)
    if session_id is None:
        raise HTTPException(status_code=401, detail="Identity session is required")
    return int(session_id)


def _require_stage_access(db: Session, user: User, stage_id: int) -> MesProductionStage:
    """Admin and the stage brigadier may select a project. A stored terminal key does not."""
    stage = (
        db.query(MesProductionStage)
        .filter(
            MesProductionStage.id == stage_id,
            MesProductionStage.is_active.is_(True),
        )
        .first()
    )
    if not stage:
        raise HTTPException(status_code=404, detail="Terminal stage not found")

    if user.role in ("admin", "super_admin") or (user.department or "") == "Admin":
        return stage
    if user_has_brigade_terminal_access(db, user_id=user.id, stage_id=stage.id):
        return stage
    raise HTTPException(
        status_code=403,
        detail="Siz ushbu terminalga kirish huquqiga ega emassiz",
    )


def _available_projects(db: Session, stage_id: int):
    """Projects whose active required route step is this terminal."""
    jobs = (
        db.query(MesProductionJob)
        .options(joinedload(MesProductionJob.route_steps))
        .join(ProductionProject, MesProductionJob.project_id == ProductionProject.id)
        .filter(
            MesProductionJob.status.in_(("released", "in_progress")),
            ProductionProject.status != "cancelled",
        )
        .all()
    )
    project_ids = set()
    for job in jobs:
        active_step = get_active_step(job)
        if active_step and active_step.stage_id == stage_id and job.project_id:
            project_ids.add(job.project_id)
    if not project_ids:
        return []
    rows = (
        db.query(ProductionProject)
        .filter(ProductionProject.id.in_(project_ids))
        .order_by(ProductionProject.priority, ProductionProject.id)
        .all()
    )
    return [
        {
            "id": project.id,
            "code": project.project_code,
            "name": project.project_name,
            "status": project.status,
            "customer_name": project.customer_name_snapshot,
            "destination_city": project.destination_city or "",
            "site_name": project.site_name or "",
        }
        for project in rows
    ]


@router.get("")
def get_project_context(
    stage_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_stage_access(db, user, stage_id)
    session_id = _session_id_from_user(user)
    context = (
        db.query(MesTerminalProjectContext)
        .filter(
            MesTerminalProjectContext.session_id == session_id,
            MesTerminalProjectContext.stage_id == stage_id,
        )
        .first()
    )
    return {
        "stage_id": stage_id,
        "selected_project_id": context.project_id if context else None,
        "projects": _available_projects(db, stage_id),
    }


@router.post("")
def set_project_context(
    payload: ProjectContextPayload,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_stage_access(db, user, payload.stage_id)
    session_id = _session_id_from_user(user)
    project = (
        db.query(ProductionProject)
        .filter(
            ProductionProject.id == payload.project_id,
            ProductionProject.status != "cancelled",
        )
        .first()
    )
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    available_ids = {item["id"] for item in _available_projects(db, payload.stage_id)}
    if project.id not in available_ids:
        raise HTTPException(status_code=409, detail="Bu project ushbu terminalda hozir faol emas")

    context = (
        db.query(MesTerminalProjectContext)
        .filter(
            MesTerminalProjectContext.session_id == session_id,
            MesTerminalProjectContext.stage_id == payload.stage_id,
        )
        .first()
    )
    if context:
        context.project_id = project.id
    else:
        context = MesTerminalProjectContext(
            session_id=session_id,
            stage_id=payload.stage_id,
            project_id=project.id,
        )
        db.add(context)
    db.commit()
    return {
        "stage_id": payload.stage_id,
        "selected_project_id": project.id,
        "project": {
            "id": project.id,
            "code": project.project_code,
            "name": project.project_name,
            "status": project.status,
        },
    }


@router.delete("")
def clear_project_context(
    stage_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_stage_access(db, user, stage_id)
    session_id = _session_id_from_user(user)
    (
        db.query(MesTerminalProjectContext)
        .filter(
            MesTerminalProjectContext.session_id == session_id,
            MesTerminalProjectContext.stage_id == stage_id,
        )
        .delete(synchronize_session=False)
    )
    db.commit()
    return {"stage_id": stage_id, "selected_project_id": None}
