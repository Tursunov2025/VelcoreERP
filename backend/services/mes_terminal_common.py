"""Shared MES shop-floor terminal helpers."""

from __future__ import annotations

from datetime import datetime

from models import MesJobBomLine, MesJobRouteStep, MesProductionJob

QUEUE_JOB_STATUSES = ("released", "in_progress")
PRIORITY_RANK = {"urgent": 0, "high": 1, "normal": 2, "low": 3}


def ordered_steps(job: MesProductionJob) -> list[MesJobRouteStep]:
    return sorted(job.route_steps or [], key=lambda step: (step.step_order, step.id))


def get_active_step(job: MesProductionJob) -> MesJobRouteStep | None:
    for step in ordered_steps(job):
        if step.is_required and step.completed_at is None:
            return step
    return None


def prior_steps_complete(job: MesProductionJob, step: MesJobRouteStep) -> bool:
    for prior in ordered_steps(job):
        if prior.step_order >= step.step_order:
            break
        if prior.is_required and prior.completed_at is None:
            return False
    return True


def terminal_step_state(step: MesJobRouteStep | None) -> str:
    if not step:
        return "missing"
    if step.completed_at:
        return "completed"
    if step.started_at:
        return "in_progress"
    if step.accepted_at:
        return "accepted"
    return "pending_accept"


def serialize_route_step(step: MesJobRouteStep | None) -> dict | None:
    if not step:
        return None
    return {
        "id": step.id,
        "stage_id": step.stage_id,
        "stage_name": step.stage_name,
        "step_order": step.step_order,
        "department": step.department,
        "responsible_role": step.responsible_role,
        "estimated_minutes": step.estimated_minutes,
        "required_parts_count": int(step.required_parts_count or 0),
        "completed_parts_count": int(step.completed_parts_count or 0),
        "started_at": step.started_at,
        "accepted_at": step.accepted_at,
        "accepted_by_user_id": step.accepted_by_user_id,
        "brigade_id": step.brigade_id,
        "completed_at": step.completed_at,
        "instructions": step.instructions or "",
        "state": terminal_step_state(step),
    }


def project_terminal_metadata(job: MesProductionJob) -> dict:
    project = getattr(job, "project", None)
    if not project:
        return {"project_id": None, "project_line_id": None, "project": None}
    return {
        "project_id": job.project_id,
        "project_line_id": job.project_line_id,
        "project": {
            "code": project.project_code,
            "name": project.project_name,
            "destination_city": project.destination_city or "",
            "site_name": project.site_name or "",
            "deadline": job.due_date or project.required_delivery_date,
            "priority": job.priority or project.priority,
        },
    }


def sort_queue(items: list[dict]) -> list[dict]:
    items.sort(
        key=lambda item: (
            PRIORITY_RANK.get(item.get("priority") or "normal", 2),
            item.get("due_date") or datetime.max,
            item.get("created_at") or datetime.max,
        )
    )
    return items


def selected_terminal_project_id(db, user, stage_id: int) -> int | None:
    """Return the project selected for this user's current identity session and terminal."""
    session_id = getattr(user, "_session_id", None)
    if session_id is None:
        return None

    from models import MesTerminalProjectContext, ProductionProject

    context = (
        db.query(MesTerminalProjectContext)
        .filter(
            MesTerminalProjectContext.session_id == int(session_id),
            MesTerminalProjectContext.stage_id == int(stage_id),
        )
        .first()
    )
    if not context or not context.project_id:
        return None

    active_project = (
        db.query(ProductionProject.id)
        .filter(ProductionProject.id == context.project_id)
        .first()
    )
    return context.project_id if active_project else None


def filter_terminal_queue_by_project(jobs, selected_project_id):
    """Keep one project, or only independent jobs when no project is selected."""
    if selected_project_id is None:
        return [job for job in jobs if job.get("project_id") is None]
    selected = int(selected_project_id)
    return [job for job in jobs if job.get("project_id") == selected]

