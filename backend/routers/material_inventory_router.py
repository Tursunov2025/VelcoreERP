from typing import Optional
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from auth.deps import get_current_user
from database import get_db
from models import MesWarehouseLocation, User
from services.permissions import user_has_permission
from services.material_inventory import (
    MaterialInventoryError,
    approve_inventory,
    cancel_inventory,
    create_inventory,
    dashboard,
    get_inventory,
    list_inventories,
    redact_inventory,
    request_recount,
    save_inventory_evidence,
    scan_inventory_code,
    start_inventory,
    submit_inventory,
    update_inventory_line,
)
from services.material_inventory_report import render_pdf, render_xlsx
from services.material_images import ALLOWED_MATERIAL_IMAGE_EXT, save_material_image

# Importing the mapped classes registers their tables before Base.metadata.create_all.
from models_material_inventory import MaterialInventory, MaterialInventoryLine  # noqa: F401

router = APIRouter(prefix="/materials/inventories", tags=["materials-inventory"])


class ZoneIn(BaseModel):
    zone_code: str = Field(default="", max_length=120)
    zone_name: str = Field(default="", max_length=180)
    assigned_username: str = Field(default="", max_length=100)
    location_id: Optional[int] = None


class InventoryCreate(BaseModel):
    warehouse_name: str = Field(default="Xom ashyo ombori", max_length=120)
    notes: str = Field(default="", max_length=4000)
    blind_count: bool = False
    responsible_username: str = Field(default="", max_length=100)
    counters: list[str] = Field(default_factory=list)
    zones: list[ZoneIn] = Field(default_factory=list)


class ProfileCountRow(BaseModel):
    length_m: float
    piece_count: int
    warehouse_name: str = Field(default="", max_length=120)
    location_code: str = Field(default="", max_length=120)
    lot_number: str = Field(default="", max_length=120)
    notes: str = Field(default="", max_length=500)

    @field_validator("length_m")
    @classmethod
    def _positive_length(cls, value: float) -> float:
        if value <= 0:
            raise ValueError("Profil uzunligi musbat bo'lishi kerak")
        return value

    @field_validator("piece_count")
    @classmethod
    def _positive_pieces(cls, value: int) -> int:
        if value < 1:
            raise ValueError("Profil dona soni musbat bo'lishi kerak")
        return value


class ProfilePieceCount(BaseModel):
    piece_id: Optional[int] = None
    length_m: float
    found: bool = True
    status: str = Field(default="", max_length=24)
    location_code: str = Field(default="", max_length=120)
    lot_number: str = Field(default="", max_length=120)

    @field_validator("length_m")
    @classmethod
    def _positive_piece_length(cls, value: float) -> float:
        if value <= 0:
            raise ValueError("Profil uzunligi musbat bo'lishi kerak")
        return value


class InventoryLineCount(BaseModel):
    expected_version: int = Field(..., ge=1)
    counted_quantity: Optional[float] = None
    counted_profile_lots: Optional[list[ProfileCountRow]] = None
    counted_profile_pieces: Optional[list[ProfilePieceCount]] = None
    reason_code: str = Field(default="", max_length=80)
    notes: str = Field(default="", max_length=4000)
    damaged: bool = False


class ScanIn(BaseModel):
    code: str = Field(default="", max_length=180)


class RecountIn(BaseModel):
    line_ids: list[int] = Field(default_factory=list)
    reason: str = Field(default="", max_length=500)


def _require_view(db: Session, user: User) -> None:
    if user.role == "admin" or user_has_permission(db, user, "materials_view"):
        return
    raise HTTPException(status_code=403, detail="Permission required: materials_view")


def _require_edit(db: Session, user: User) -> None:
    if user.role == "admin" or user_has_permission(db, user, "materials_edit"):
        return
    raise HTTPException(status_code=403, detail="Permission required: materials_edit")


def _can_approve(db: Session, user: User) -> bool:
    return user.role == "admin" or user_has_permission(db, user, "materials_inventory_approve")


def _require_approve(db: Session, user: User) -> None:
    if _can_approve(db, user):
        return
    raise HTTPException(status_code=403, detail="Permission required: materials_inventory_approve")


def _visible(db: Session, user: User, payload: dict | None) -> dict | None:
    return redact_inventory(payload, reveal=_can_approve(db, user))


def _raise_inventory_error(exc: MaterialInventoryError) -> HTTPException:
    return HTTPException(
        status_code=exc.status_code,
        detail={"code": exc.code, "message": str(exc)},
    )


@router.get("")
def get_inventories(
    status: str = "",
    q: str = "",
    limit: int = 100,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_view(db, user)
    return {"inventories": [_visible(db, user, row) for row in list_inventories(db, status=status, q=q, limit=limit)]}


@router.get("/dashboard")
def get_inventory_dashboard(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_view(db, user)
    return dashboard(db, reveal_values=_can_approve(db, user))


@router.get("/meta")
def get_inventory_meta(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_view(db, user)
    users = db.query(User).filter(User.is_active.is_(True)).order_by(User.username).limit(300).all()
    locations = (
        db.query(MesWarehouseLocation)
        .filter(MesWarehouseLocation.is_active.is_(True))
        .order_by(MesWarehouseLocation.code)
        .limit(300)
        .all()
    )
    return {
        "users": [{"username": item.username, "role": item.role} for item in users],
        "locations": [
            {"id": item.id, "code": item.code, "description": item.description or "", "location_type": item.location_type}
            for item in locations
        ],
    }


@router.post("", status_code=201)
def post_inventory(
    body: InventoryCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_edit(db, user)
    try:
        result = create_inventory(
            db,
            user.username,
            warehouse_name=body.warehouse_name,
            notes=body.notes,
            blind_count=body.blind_count,
            responsible_username=body.responsible_username,
            counters=body.counters,
            zones=[item.model_dump() for item in body.zones],
        )
        db.commit()
        return _visible(db, user, result)
    except MaterialInventoryError as exc:
        db.rollback()
        raise _raise_inventory_error(exc) from exc
    except Exception:
        db.rollback()
        raise


@router.get("/{inventory_id}")
def get_inventory_detail(
    inventory_id: int,
    q: str = "",
    variance: str = "",
    sort: str = "",
    page: int = 1,
    page_size: int = Query(default=0, ge=0, le=300),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_view(db, user)
    result = get_inventory(db, inventory_id)
    if not result:
        raise HTTPException(status_code=404, detail="Inventory not found")
    visible = _visible(db, user, result)
    query = (q or "").strip().casefold()
    lines = visible.get("lines") or []
    if query:
        lines = [
            line for line in lines
            if query in f"{line.get('material_code') or ''} {line.get('material_name') or ''} {line.get('location_code') or ''}".casefold()
        ]
    if variance:
        kind = variance.strip().lower()
        def _kind(line):
            difference = line.get("difference")
            if line.get("counted_quantity") is None and not line.get("system_hidden"):
                return "pending"
            if line.get("counted_quantity") is None:
                return "pending"
            if difference is None:
                return "pending"
            if abs(difference) < 0.000001:
                return "balanced"
            return "surplus" if difference > 0 else "shortage"
        lines = [line for line in lines if _kind(line) == kind]
    if sort in {"code", "name", "difference"}:
        lines = sorted(lines, key=lambda line: (
            (line.get("material_code") or "") if sort == "code"
            else (line.get("material_name") or "") if sort == "name"
            else (line.get("difference") is None, line.get("difference") or 0)
        ))
    total = len(lines)
    if page_size:
        start = max(0, (max(page, 1) - 1) * page_size)
        lines = lines[start:start + page_size]
    visible["lines"] = lines
    visible["page"] = {"total": total, "page": page, "page_size": page_size}
    return visible


@router.post("/{inventory_id}/start")
def post_inventory_start(
    inventory_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_edit(db, user)
    try:
        result = start_inventory(db, inventory_id, user.username)
        db.commit()
        return _visible(db, user, result)
    except MaterialInventoryError as exc:
        db.rollback()
        raise _raise_inventory_error(exc) from exc


@router.put("/{inventory_id}/lines/{line_id}")
def put_inventory_line(
    inventory_id: int,
    line_id: int,
    body: InventoryLineCount,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_edit(db, user)
    try:
        result = update_inventory_line(
            db,
            inventory_id,
            line_id,
            user.username,
            expected_version=body.expected_version,
            counted_quantity=body.counted_quantity,
            counted_profile_lots=(
                [item.model_dump() for item in body.counted_profile_lots]
                if body.counted_profile_lots is not None
                else None
            ),
            counted_profile_pieces=(
                [item.model_dump() for item in body.counted_profile_pieces]
                if body.counted_profile_pieces is not None
                else None
            ),
            reason_code=body.reason_code,
            notes=body.notes,
            damaged=body.damaged,
            approver=_can_approve(db, user),
        )
        db.commit()
        return result
    except MaterialInventoryError as exc:
        db.rollback()
        raise _raise_inventory_error(exc) from exc


@router.post("/{inventory_id}/submit")
def post_inventory_submit(
    inventory_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_edit(db, user)
    try:
        result = submit_inventory(db, inventory_id, user.username)
        db.commit()
        return _visible(db, user, result)
    except MaterialInventoryError as exc:
        db.rollback()
        raise _raise_inventory_error(exc) from exc


@router.post("/{inventory_id}/cancel")
def post_inventory_cancel(
    inventory_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_edit(db, user)
    try:
        result = cancel_inventory(db, inventory_id, user.username)
        db.commit()
        return _visible(db, user, result)
    except MaterialInventoryError as exc:
        db.rollback()
        raise _raise_inventory_error(exc) from exc


@router.post("/{inventory_id}/scan")
def post_inventory_scan(
    inventory_id: int,
    body: ScanIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_view(db, user)
    try:
        return scan_inventory_code(db, inventory_id, body.code)
    except MaterialInventoryError as exc:
        raise _raise_inventory_error(exc) from exc


@router.post("/{inventory_id}/recount")
def post_inventory_recount(
    inventory_id: int,
    body: RecountIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_approve(db, user)
    try:
        result = request_recount(db, inventory_id, user.username, line_ids=body.line_ids, reason=body.reason)
        db.commit()
        return _visible(db, user, result)
    except MaterialInventoryError as exc:
        db.rollback()
        raise _raise_inventory_error(exc) from exc


@router.post("/{inventory_id}/approve")
def post_inventory_approve(
    inventory_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_approve(db, user)
    try:
        result = approve_inventory(db, inventory_id, user.username)
        db.commit()
        return _visible(db, user, result)
    except MaterialInventoryError as exc:
        db.rollback()
        raise _raise_inventory_error(exc) from exc


@router.get("/{inventory_id}/export")
def get_inventory_export(
    inventory_id: int,
    file_format: str = Query(default="xlsx", alias="format"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_approve(db, user)
    try:
        if file_format == "pdf":
            content = render_pdf(db, inventory_id)
            media = "application/pdf"
            filename = f"inventory-{inventory_id}.pdf"
        else:
            content = render_xlsx(db, inventory_id)
            media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            filename = f"inventory-{inventory_id}.xlsx"
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Inventory not found") from exc
    return Response(content=content, media_type=media, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.post("/{inventory_id}/lines/{line_id}/evidence")
async def post_inventory_evidence(
    inventory_id: int,
    line_id: int,
    file: UploadFile = File(...),
    damaged: bool = Form(default=False),
    notes: str = Form(default=""),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_edit(db, user)
    content = await file.read()
    if len(content) > 5 * 1024 * 1024:
        raise HTTPException(status_code=400, detail={"code": "inventory_file_too_large", "message": "Rasm 5 MB dan katta bo'lmasin"})
    suffix = "." + (file.filename or "").rsplit(".", 1)[-1].lower() if "." in (file.filename or "") else ""
    if suffix not in ALLOWED_MATERIAL_IMAGE_EXT:
        raise HTTPException(status_code=400, detail={"code": "inventory_file_type", "message": "Faqat PNG, JPG, WEBP yoki GIF rasm yuklang"})
    try:
        stored = save_material_image(content, f"{uuid.uuid4().hex}{suffix}")
        result = save_inventory_evidence(
            db,
            inventory_id,
            line_id,
            user.username,
            file_url=stored["url"],
            original_name=file.filename or stored["filename"],
            content_type=stored["content_type"],
            damaged=damaged,
            notes=notes,
        )
        db.commit()
        return result
    except MaterialInventoryError as exc:
        db.rollback()
        raise _raise_inventory_error(exc) from exc
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail={"code": "inventory_file_type", "message": str(exc)}) from exc
    except MaterialInventoryError as exc:
        db.rollback()
        raise _raise_inventory_error(exc) from exc
