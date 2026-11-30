from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from auth.deps import get_current_user, require_admin
from database import get_db
from models import MesJobPartRouteStep, User
from services.detail_route_engine import (
    DetailRouteError,
    detail_qr_route_history,
    list_gate_audit,
    list_part_routes,
    project_route_monitor,
    ready_details_for_stage,
    resolve_policy,
    serialize_policy,
    set_assembly_gate,
    set_operation_completed,
    transfer_to_assembly,
)
from services.permissions import user_has_permission

router = APIRouter(prefix="/production-projects", tags=["detail-routes"])


class AssemblyGateUpdate(BaseModel):
    mode: Literal["FULL_ONLY", "PARTIAL_ALLOWED", "BLOCKED"]
    minimum_quantity: float | None = Field(default=None, ge=0)
    minimum_percent: float | None = Field(default=None, ge=0, le=100)
    note: str = Field(default="", max_length=500)


class AssemblyTransferRequest(BaseModel):
    project_line_bom_snapshot_id: int
    quantity: float = Field(gt=0)
    idempotency_key: str = Field(min_length=8, max_length=160)


class PartRouteProgressRequest(BaseModel):
    completed_quantity: float = Field(ge=0)
    expected_version: int = Field(ge=1)


def _error(exc: DetailRouteError) -> None:
    raise HTTPException(
        status_code=exc.status_code,
        detail={"code": exc.code, "message": exc.message},
    ) from exc


def _require_route_actor(db: Session, user: User) -> None:
    if user.role in {"admin", "super_admin"} or user.department == "Admin":
        return
    if user_has_permission(db, user, "mes_jobs_manage"):
        return
    raise HTTPException(
        status_code=403,
        detail={"code": "permission_denied", "message": "Administrator or job manager access required"},
    )


@router.get("/{project_id}/detail-routes")
def project_detail_routes(
    project_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if not user_has_permission(db, user, "production_projects_view") and user.role not in {"admin", "super_admin"}:
        raise HTTPException(status_code=403, detail={"code": "permission_denied", "message": "Permission required: production_projects_view"})
    return {"project_id": project_id, "details": list_part_routes(db, project_id)}


@router.get("/{project_id}/route-monitor")
def project_route_monitor_view(
    project_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if not user_has_permission(db, user, "production_projects_view") and user.role not in {"admin", "super_admin"}:
        raise HTTPException(status_code=403, detail={"code": "permission_denied", "message": "Permission required: production_projects_view"})
    return project_route_monitor(db, project_id)


@router.get("/{project_id}/assembly-gate")
def get_project_assembly_gate(
    project_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if not user_has_permission(db, user, "production_projects_view") and user.role not in {"admin", "super_admin"}:
        raise HTTPException(status_code=403, detail={"code": "permission_denied", "message": "Permission required: production_projects_view"})
    policy, scope = resolve_policy(db, project_id, None)
    return serialize_policy(policy, scope, project_id, None)


@router.put("/{project_id}/assembly-gate")
def update_project_assembly_gate(
    project_id: int,
    payload: AssemblyGateUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    try:
        policy = set_assembly_gate(
            db,
            project_id=project_id,
            job_id=None,
            mode=payload.mode,
            minimum_quantity=payload.minimum_quantity,
            minimum_percent=payload.minimum_percent,
            username=admin.username,
            note=payload.note,
        )
        db.commit()
        db.refresh(policy)
    except DetailRouteError as exc:
        db.rollback()
        _error(exc)
    return serialize_policy(policy, "project", project_id, None)


@router.get("/{project_id}/jobs/{job_id}/assembly-gate")
def get_job_assembly_gate(
    project_id: int,
    job_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if not user_has_permission(db, user, "production_projects_view") and user.role not in {"admin", "super_admin"}:
        raise HTTPException(status_code=403, detail={"code": "permission_denied", "message": "Permission required: production_projects_view"})
    policy, scope = resolve_policy(db, project_id, job_id)
    return serialize_policy(policy, scope, project_id, job_id)


@router.put("/{project_id}/jobs/{job_id}/assembly-gate")
def update_job_assembly_gate(
    project_id: int,
    job_id: int,
    payload: AssemblyGateUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    try:
        policy = set_assembly_gate(
            db,
            project_id=project_id,
            job_id=job_id,
            mode=payload.mode,
            minimum_quantity=payload.minimum_quantity,
            minimum_percent=payload.minimum_percent,
            username=admin.username,
            note=payload.note,
        )
        db.commit()
        db.refresh(policy)
    except DetailRouteError as exc:
        db.rollback()
        _error(exc)
    return serialize_policy(policy, "job", project_id, job_id)


@router.get("/{project_id}/assembly-gate/audit")
def assembly_gate_audit(
    project_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    rows = list_gate_audit(db, project_id)
    return {
        "project_id": project_id,
        "items": [
            {
                "id": row.id,
                "policy_id": row.policy_id,
                "job_id": row.job_id,
                "old_mode": row.old_mode,
                "new_mode": row.new_mode,
                "old_minimum_quantity": row.old_minimum_quantity,
                "new_minimum_quantity": row.new_minimum_quantity,
                "old_minimum_percent": row.old_minimum_percent,
                "new_minimum_percent": row.new_minimum_percent,
                "changed_by": row.changed_by,
                "note": row.note,
                "changed_at": row.changed_at,
            }
            for row in rows
        ],
    }


@router.post("/{project_id}/jobs/{job_id}/assembly-transfers")
def create_assembly_transfer(
    project_id: int,
    job_id: int,
    payload: AssemblyTransferRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_route_actor(db, user)
    try:
        transfer, replayed = transfer_to_assembly(
            db,
            project_id=project_id,
            job_id=job_id,
            project_line_bom_snapshot_id=payload.project_line_bom_snapshot_id,
            quantity=payload.quantity,
            idempotency_key=payload.idempotency_key,
            username=user.username,
        )
        db.commit()
        db.refresh(transfer)
    except DetailRouteError as exc:
        db.rollback()
        _error(exc)
    return {
        "id": transfer.id,
        "project_id": transfer.project_id,
        "job_id": transfer.job_id,
        "project_line_bom_snapshot_id": transfer.project_line_bom_snapshot_id,
        "part_route_step_id": transfer.part_route_step_id,
        "quantity": transfer.quantity,
        "mode_at_transfer": transfer.mode_at_transfer,
        "idempotency_key": transfer.idempotency_key,
        "replayed": replayed,
    }


@router.post("/{project_id}/part-route-steps/{step_id}/progress")
def record_part_route_progress(
    project_id: int,
    step_id: int,
    payload: PartRouteProgressRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_route_actor(db, user)
    try:
        current = db.get(MesJobPartRouteStep, step_id)
        if current is None:
            raise DetailRouteError("part_route_step_not_found", "Detail route step not found", 404)
        if current.project_id != project_id:
            raise DetailRouteError("detail_project_mismatch", "Route step belongs to another project")
        step = set_operation_completed(
            db,
            step_id,
            payload.completed_quantity,
            payload.expected_version,
            user.username,
        )
        db.commit()
        db.refresh(step)
    except DetailRouteError as exc:
        db.rollback()
        _error(exc)
    return {
        "id": step.id,
        "project_line_bom_snapshot_id": step.project_line_bom_snapshot_id,
        "operation_code": step.operation_code,
        "completed_quantity": step.completed_quantity,
        "version": step.version,
    }


@router.get("/{project_id}/terminals/{stage_name}/ready-details")
def terminal_ready_details(
    project_id: int,
    stage_name: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if not user_has_permission(db, user, "production_projects_view") and user.role not in {"admin", "super_admin"}:
        raise HTTPException(status_code=403, detail={"code": "permission_denied", "message": "Permission required: production_projects_view"})
    return {"project_id": project_id, "stage_name": stage_name, "details": ready_details_for_stage(db, stage_name, project_id)}


@router.get("/detail-qr/{token}/route")
def detail_qr_route(
    token: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if not user_has_permission(db, user, "production_projects_view") and user.role not in {"admin", "super_admin"}:
        raise HTTPException(status_code=403, detail={"code": "permission_denied", "message": "Permission required: production_projects_view"})
    try:
        return detail_qr_route_history(db, token)
    except DetailRouteError as exc:
        _error(exc)