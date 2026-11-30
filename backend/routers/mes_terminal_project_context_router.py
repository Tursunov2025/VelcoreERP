from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from auth.deps import get_current_user
from database import get_db
from models import (
    MesJobRouteStep,
    MesJobLaminateTask,
    MesProductionJob,
    MesProductionStage,
    MesTerminalProjectContext,
    ProductionProject,
    User,
)
from services.production_brigades import user_has_brigade_terminal_access
from services.detail_route_engine import detail_terminal_project_summary
from services.mes_terminal_common import get_active_step, selected_terminal_project_id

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
        raise HTTPException(
            status_code=401,
            detail="Identity session is required",
        )
    return int(session_id)


def _require_stage_access(db: Session, user: User, stage_id: int) -> MesProductionStage:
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

    if user.role not in ("admin", "super_admin") and not user_has_brigade_terminal_access(
        db,
        user_id=user.id,
        stage_id=stage.id,
    ):
        raise HTTPException(
            status_code=403,
            detail="Siz ushbu terminalga kirish huquqiga ega emassiz",
        )

    return stage


def _available_projects(db: Session, stage_id: int):
    stage = (
        db.query(MesProductionStage)
        .filter(MesProductionStage.id == stage_id)
        .first()
    )

    project_ids = set()

    # Laminat mustaqil parallel jarayon:
    # uning topshiriqlari MesJobLaminateTask orqali yuritiladi.
    if stage and stage.name == "Laminat":
        rows = (
            db.query(MesProductionJob.project_id)
            .join(
                MesJobLaminateTask,
                MesJobLaminateTask.job_id == MesProductionJob.id,
            )
            .join(
                ProductionProject,
                MesProductionJob.project_id == ProductionProject.id,
            )
            .filter(
                MesProductionJob.status.in_(("released", "in_progress")),
                MesProductionJob.deleted_at.is_(None),
                MesJobLaminateTask.status.in_(
                    ("pending", "accepted", "in_progress")
                ),
                ProductionProject.status != "cancelled",
                ProductionProject.archived_at.is_(None),
            )
            .distinct()
            .all()
        )
        project_ids = {row[0] for row in rows if row[0] is not None}

    else:
        jobs = (
            db.query(MesProductionJob)
            .join(
                ProductionProject,
                MesProductionJob.project_id == ProductionProject.id,
            )
            .filter(
                MesProductionJob.status.in_(("released", "in_progress")),
                MesProductionJob.deleted_at.is_(None),
                ProductionProject.status != "cancelled",
                ProductionProject.archived_at.is_(None),
            )
            .all()
        )

        for job in jobs:
            active_step = get_active_step(job)
            if active_step and active_step.stage_id == stage_id:
                project_ids.add(job.project_id)

    detail_summary = detail_terminal_project_summary(db, stage.name if stage else "")
    if detail_summary:
        detail_projects = (
            db.query(ProductionProject.id)
            .filter(
                ProductionProject.id.in_(list(detail_summary)),
                ProductionProject.status != "cancelled",
                ProductionProject.archived_at.is_(None),
            )
            .all()
        )
        project_ids.update(row[0] for row in detail_projects if row[0] is not None)

    if not project_ids:
        return []

    rows = (
        db.query(ProductionProject)
        .filter(
            ProductionProject.id.in_(project_ids),
            ProductionProject.archived_at.is_(None),
        )
        .order_by(ProductionProject.priority, ProductionProject.id)
        .all()
    )

    projects = []
    for project in rows:
        stats = detail_summary.get(project.id) or {}
        projects.append({
            "id": project.id,
            "code": project.project_code,
            "name": project.project_name,
            "status": project.status,
            "customer_name": project.customer_name_snapshot,
            "destination_city": project.destination_city or "",
            "site_name": project.site_name or "",
            "active_detail_count": len(stats.get("active_detail_ids") or ()),
            "ready_quantity": stats.get("ready_quantity", 0),
            "waiting_operation_count": stats.get("waiting_operations", 0),
        })
    return projects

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

    projects = _available_projects(db, stage_id)

    return {
        "stage_id": stage_id,
        "selected_project_id": context.project_id if context else None,
        "projects": projects,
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
                ProductionProject.archived_at.is_(None),
        )
        .first()
    )
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    available_ids = {
        item["id"]
        for item in _available_projects(db, payload.stage_id)
    }
    if project.id not in available_ids:
        raise HTTPException(
            status_code=409,
            detail="Bu project ushbu terminalda hozir faol emas",
        )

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
