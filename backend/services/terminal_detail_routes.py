"""Attach the existing detail route queue to a terminal router.

The legacy job queue stays in place. These routes only add the per-detail
operations for the terminal's own operation codes.
"""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from auth.deps import get_current_user
from database import get_db
from models import User
from services.detail_route_engine import (
    DetailRouteError,
    complete_part_operation,
    detail_qr_route_history,
    pause_part_operation,
    reopen_for_rework,
    resume_part_operation,
    set_defect_quantity,
    start_part_operation,
    terminal_detail_queue,
)
from services.mes_terminal_common import selected_terminal_project_id


class VersionAction(BaseModel):
    project_id: int
    expected_version: int = Field(ge=1)


class QuantityAction(VersionAction):
    completed_quantity: float = Field(ge=0)


class DefectAction(VersionAction):
    defect_quantity: float = Field(ge=0)


class ReworkAction(VersionAction):
    quantity: float = Field(gt=0)
    reason: str = Field(min_length=1, max_length=240)


def queue_details(db: Session, project_id: int | None, operation_codes: tuple[str, ...]) -> list[dict]:
    if project_id is None:
        return []
    return terminal_detail_queue(db, int(project_id), operation_codes)


def bind_detail_actions(router: APIRouter, *, operation_codes: tuple[str, ...], require_access) -> None:
    def _run(action):
        def endpoint(
            step_id: int,
            payload: VersionAction,
            db: Session = Depends(get_db),
            user: User = Depends(get_current_user),
        ):
            require_access(db, user)
            try:
                step = action(db, step_id, operation_codes, payload.project_id, payload.expected_version, user.username)
                _selected_project_guard(db, user, step)
                db.commit()
                db.refresh(step)
            except DetailRouteError as exc:
                db.rollback()
                raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from exc
            return _step_payload(step)
        return endpoint

    router.add_api_route("/detail-steps/{step_id}/start", _run(start_part_operation), methods=["POST"], name=f"{operation_codes[0]}_detail_start")
    router.add_api_route("/detail-steps/{step_id}/pause", _run(pause_part_operation), methods=["POST"], name=f"{operation_codes[0]}_detail_pause")
    router.add_api_route("/detail-steps/{step_id}/resume", _run(resume_part_operation), methods=["POST"], name=f"{operation_codes[0]}_detail_resume")

    def progress(
        step_id: int,
        payload: QuantityAction,
        db: Session = Depends(get_db),
        user: User = Depends(get_current_user),
    ):
        require_access(db, user)
        try:
            step = complete_part_operation(
                db, step_id, operation_codes, payload.project_id,
                payload.completed_quantity, payload.expected_version, user.username,
            )
            _selected_project_guard(db, user, step)
            db.commit()
            db.refresh(step)
        except DetailRouteError as exc:
            db.rollback()
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from exc
        return _step_payload(step)

    def defect(
        step_id: int,
        payload: DefectAction,
        db: Session = Depends(get_db),
        user: User = Depends(get_current_user),
    ):
        require_access(db, user)
        try:
            step = set_defect_quantity(
                db, step_id, operation_codes, payload.project_id,
                payload.defect_quantity, payload.expected_version, user.username,
            )
            _selected_project_guard(db, user, step)
            db.commit()
            db.refresh(step)
        except DetailRouteError as exc:
            db.rollback()
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from exc
        return _step_payload(step)

    def rework(
        step_id: int,
        payload: ReworkAction,
        db: Session = Depends(get_db),
        user: User = Depends(get_current_user),
    ):
        require_access(db, user)
        try:
            from models import MesJobPartRouteStep
            current = db.get(MesJobPartRouteStep, step_id)
            if current is None:
                raise DetailRouteError("part_route_step_not_found", "Detail route step not found", 404)
            if current.operation_code not in operation_codes:
                raise DetailRouteError("wrong_terminal", "This detail operation belongs to another terminal", 409)
            if int(current.project_id) != int(payload.project_id):
                raise DetailRouteError("detail_project_mismatch", "Detail belongs to another project", 409)
            step = reopen_for_rework(db, step_id, payload.quantity, payload.reason, payload.expected_version, user.username)
            _selected_project_guard(db, user, step)
            db.commit()
            db.refresh(step)
        except DetailRouteError as exc:
            db.rollback()
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from exc
        return _step_payload(step)

    def scan(
        token: str,
        db: Session = Depends(get_db),
        user: User = Depends(get_current_user),
    ):
        require_access(db, user)
        try:
            history = detail_qr_route_history(db, token)
        except DetailRouteError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from exc
        stage_id = _stage_id_for_codes(db, operation_codes)
        selected = selected_terminal_project_id(db, user, stage_id) if stage_id else None
        if not qr_history_visible(history, selected):
            raise HTTPException(
                status_code=404,
                detail={"code": "detail_qr_not_found", "message": "Detail QR was not found"},
            )
        return qr_history_for_terminal(history, operation_codes)

    router.add_api_route("/detail-steps/{step_id}/progress", progress, methods=["POST"], name=f"{operation_codes[0]}_detail_progress")
    router.add_api_route("/detail-steps/{step_id}/defect", defect, methods=["POST"], name=f"{operation_codes[0]}_detail_defect")
    router.add_api_route("/detail-steps/{step_id}/rework", rework, methods=["POST"], name=f"{operation_codes[0]}_detail_rework")
    router.add_api_route("/detail-qr/{token}", scan, methods=["GET"], name=f"{operation_codes[0]}_detail_qr")


def qr_history_visible(history: dict, selected_project_id: int | None) -> bool:
    """Reading a QR follows the same project boundary as the terminal queue."""
    project_id = history.get("project_id")
    if selected_project_id is None:
        return project_id is None
    return project_id == int(selected_project_id)


def qr_history_for_terminal(history: dict, operation_codes: tuple[str, ...]) -> dict:
    """Return the full route. Operating remains limited to this terminal's codes."""
    current = next(
        (item for item in history.get("operations", []) if item.get("status") != "completed"),
        None,
    )
    payload = dict(history)
    payload["can_operate"] = bool(current and current.get("operation_code") in operation_codes)
    return payload


def _stage_id_for_codes(db: Session, operation_codes: tuple[str, ...]) -> int | None:
    from models import MesProductionStage
    from services.detail_route_engine import _STAGE_CANDIDATES, _norm_stage

    candidates = {_norm_stage(name) for name in _STAGE_CANDIDATES.get(operation_codes[0], ())}
    if not candidates:
        return None
    for stage in db.query(MesProductionStage).all():
        if _norm_stage(stage.name) in candidates:
            return stage.id
    return None


def _selected_project_guard(db: Session, user: User, step) -> None:
    if step.stage_id is None:
        return
    selected = selected_terminal_project_id(db, user, step.stage_id)
    if selected is not None and int(selected) != int(step.project_id):
        raise DetailRouteError("detail_project_mismatch", "Selected project does not match this detail", 409)


def _step_payload(step) -> dict:
    return {
        "id": step.id,
        "project_id": step.project_id,
        "operation_code": step.operation_code,
        "run_status": step.run_status,
        "completed_quantity": step.completed_quantity,
        "defect_quantity": step.defect_quantity,
        "rework_quantity": step.rework_quantity,
        "version": step.version,
        "standard_minutes": step.standard_minutes,
        "active_seconds": step.active_seconds,
    }
