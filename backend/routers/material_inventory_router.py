from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from auth.deps import get_current_user
from database import get_db
from models import User
from services.permissions import user_has_permission
from services.material_inventory import (
    MaterialInventoryError,
    cancel_inventory,
    create_inventory,
    get_inventory,
    list_inventories,
    start_inventory,
    submit_inventory,
    update_inventory_line,
)

# Importing the mapped classes registers their tables before Base.metadata.create_all.
from models_material_inventory import MaterialInventory, MaterialInventoryLine  # noqa: F401

router = APIRouter(prefix="/materials/inventories", tags=["materials-inventory"])


class InventoryCreate(BaseModel):
    warehouse_name: str = Field(default="Xom ashyo ombori", max_length=120)
    notes: str = Field(default="", max_length=4000)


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


class InventoryLineCount(BaseModel):
    expected_version: int = Field(..., ge=1)
    counted_quantity: Optional[float] = None
    counted_profile_lots: Optional[list[ProfileCountRow]] = None
    reason_code: str = Field(default="", max_length=80)
    notes: str = Field(default="", max_length=4000)


def _require_view(db: Session, user: User) -> None:
    if user.role == "admin" or user_has_permission(db, user, "materials_view"):
        return
    raise HTTPException(status_code=403, detail="Permission required: materials_view")


def _require_edit(db: Session, user: User) -> None:
    if user.role == "admin" or user_has_permission(db, user, "materials_edit"):
        return
    raise HTTPException(status_code=403, detail="Permission required: materials_edit")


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
    return {"inventories": list_inventories(db, status=status, q=q, limit=limit)}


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
        )
        db.commit()
        return result
    except MaterialInventoryError as exc:
        db.rollback()
        raise _raise_inventory_error(exc) from exc
    except Exception:
        db.rollback()
        raise


@router.get("/{inventory_id}")
def get_inventory_detail(
    inventory_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_view(db, user)
    result = get_inventory(db, inventory_id)
    if not result:
        raise HTTPException(status_code=404, detail="Inventory not found")
    return result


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
        return result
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
            reason_code=body.reason_code,
            notes=body.notes,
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
        return result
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
        return result
    except MaterialInventoryError as exc:
        db.rollback()
        raise _raise_inventory_error(exc) from exc
