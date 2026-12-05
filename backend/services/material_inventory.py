"""Raw-material inventory count workflow.

Phase 1 deliberately stops at REVIEW. It captures counts and variances but
never changes Material.quantity, profile lots, pieces, or stock movements.
"""

from __future__ import annotations

from datetime import datetime
import json
import secrets

from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload

from models import Material, MaterialStockLengthLot, MaterialStockPiece, MaterialStockMovement
from models_material_inventory import MaterialInventory, MaterialInventoryLine

EPSILON = 0.000001
ALLOWED_REASONS = {
    "MISSING_ISSUE",
    "CUTTING_SCRAP",
    "LOSS",
    "MEASUREMENT_ERROR",
    "RECEIPT_VARIANCE",
    "OTHER",
}


class MaterialInventoryError(ValueError):
    def __init__(self, code: str, message: str, status_code: int = 400):
        super().__init__(message)
        self.code = code
        self.status_code = status_code


def _error(code: str, message: str, status_code: int = 400):
    raise MaterialInventoryError(code, message, status_code)


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _profile_lot_snapshot(db: Session, material_id: int) -> list[dict]:
    rows = (
        db.query(MaterialStockLengthLot)
        .filter(MaterialStockLengthLot.material_id == material_id)
        .order_by(MaterialStockLengthLot.id)
        .all()
    )
    return [
        {
            "id": row.id,
            "length_m": round(float(row.length_m or 0), 6),
            "pieces_on_hand": int(row.pieces_on_hand or 0),
            "pieces_reserved": int(row.pieces_reserved or 0),
            "total_meters": round(float(row.total_meters or 0), 6),
            "status": row.status or "ACTIVE",
            "version": int(row.version or 1),
            "warehouse_name": row.warehouse_name or "",
            "location_code": row.location_code or "",
            "lot_number": row.lot_number or "",
        }
        for row in rows
    ]


def _profile_piece_snapshot(db: Session, material_id: int) -> list[dict]:
    """Compact physical-piece fingerprint; avoids storing one row per piece."""
    rows = (
        db.query(
            MaterialStockPiece.status,
            MaterialStockPiece.current_length_m,
            MaterialStockPiece.reserved_issue_id,
            func.count(MaterialStockPiece.id),
        )
        .filter(MaterialStockPiece.material_id == material_id)
        .group_by(
            MaterialStockPiece.status,
            MaterialStockPiece.current_length_m,
            MaterialStockPiece.reserved_issue_id,
        )
        .all()
    )
    result = [
        {
            "status": status or "",
            "current_length_m": round(float(length or 0), 6),
            "reserved_issue_id": reserved_issue_id,
            "count": int(count),
        }
        for status, length, reserved_issue_id, count in rows
    ]
    return sorted(result, key=lambda x: (x["status"], x["current_length_m"], x["reserved_issue_id"] or 0))


def _last_movement_id(db: Session, material_id: int) -> int:
    return int(
        db.query(func.max(MaterialStockMovement.id))
        .filter(MaterialStockMovement.material_id == material_id)
        .scalar()
        or 0
    )


def _line_payload(line: MaterialInventoryLine) -> dict:
    counted = None if line.counted_quantity is None else float(line.counted_quantity)
    system = float(line.system_quantity or 0)
    delta = None if counted is None else round(counted - system, 6)
    shortage = max(0.0, -delta) if delta is not None else 0.0
    surplus = max(0.0, delta) if delta is not None else 0.0
    difference_value = None if delta is None else round(delta * float(line.unit_cost or 0), 2)
    try:
        profile_snapshot = json.loads(line.snapshot_profile_lots_json or "[]")
    except (TypeError, ValueError):
        profile_snapshot = []
    try:
        piece_snapshot = json.loads(line.snapshot_profile_pieces_json or "[]")
    except (TypeError, ValueError):
        piece_snapshot = []
    try:
        counted_profile = json.loads(line.counted_profile_lots_json or "[]")
    except (TypeError, ValueError):
        counted_profile = []
    return {
        "id": line.id,
        "inventory_id": line.inventory_id,
        "material_id": line.material_id,
        "material_code": line.material_code or "",
        "material_name": line.material_name,
        "material_type": line.material_type,
        "unit": line.unit,
        "system_quantity": system,
        "counted_quantity": counted,
        "difference": delta,
        "shortage_quantity": round(shortage, 6),
        "surplus_quantity": round(surplus, 6),
        "unit_cost": float(line.unit_cost or 0),
        "shortage_value": round(shortage * float(line.unit_cost or 0), 2),
        "surplus_value": round(surplus * float(line.unit_cost or 0), 2),
        "difference_value": difference_value,
        "reason_code": line.reason_code or "",
        "notes": line.notes or "",
        "version": int(line.version or 1),
        "counted_by": line.counted_by,
        "counted_at": line.counted_at,
        "profile_lot_snapshot": profile_snapshot,
        "profile_piece_snapshot": piece_snapshot,
        "counted_profile_lots": counted_profile,
        "created_at": line.created_at,
        "updated_at": line.updated_at,
    }


def _summary(lines: list[MaterialInventoryLine]) -> dict:
    counted = [line for line in lines if line.counted_quantity is not None]
    shortage_lines = [line for line in counted if float(line.counted_quantity) < float(line.system_quantity) - EPSILON]
    surplus_lines = [line for line in counted if float(line.counted_quantity) > float(line.system_quantity) + EPSILON]
    shortage_value = sum(
        (float(line.system_quantity) - float(line.counted_quantity)) * float(line.unit_cost or 0)
        for line in shortage_lines
    )
    surplus_value = sum(
        (float(line.counted_quantity) - float(line.system_quantity)) * float(line.unit_cost or 0)
        for line in surplus_lines
    )
    return {
        "material_count": len(lines),
        "counted_count": len(counted),
        "remaining_count": len(lines) - len(counted),
        "shortage_items": len(shortage_lines),
        "surplus_items": len(surplus_lines),
        "balanced_items": len(counted) - len(shortage_lines) - len(surplus_lines),
        "shortage_value": round(shortage_value, 2),
        "surplus_value": round(surplus_value, 2),
    }


def _inventory_payload(row: MaterialInventory, *, include_lines: bool = False) -> dict:
    lines = list(row.lines or [])
    result = {
        "id": row.id,
        "document_number": row.document_number,
        "status": row.status,
        "warehouse_name": row.warehouse_name,
        "notes": row.notes or "",
        "snapshot_at": row.snapshot_at,
        "created_by": row.created_by,
        "created_at": row.created_at,
        "started_by": row.started_by,
        "started_at": row.started_at,
        "submitted_by": row.submitted_by,
        "submitted_at": row.submitted_at,
        "cancelled_by": row.cancelled_by,
        "cancelled_at": row.cancelled_at,
        "version": int(row.version or 1),
        "summary": _summary(lines),
    }
    if include_lines:
        result["lines"] = [_line_payload(line) for line in lines]
    return result


def create_inventory(db: Session, username: str, *, warehouse_name: str = "Xom ashyo ombori", notes: str = "") -> dict:
    materials = (
        db.query(Material)
        .filter(Material.is_active.is_(True))
        .order_by(Material.code, Material.name, Material.id)
        .all()
    )
    if not materials:
        _error("inventory_no_materials", "Inventarizatsiya uchun faol materiallar topilmadi", 409)

    now = datetime.utcnow()
    document_number = f"INV-{now:%Y%m%d}-{secrets.token_hex(3).upper()}"
    row = MaterialInventory(
        document_number=document_number,
        status="DRAFT",
        warehouse_name=(warehouse_name or "Xom ashyo ombori").strip()[:120],
        notes=(notes or "").strip()[:4000],
        snapshot_at=now,
        created_by=username,
        created_at=now,
        version=1,
    )
    db.add(row)
    db.flush()

    for material in materials:
        is_profile = (material.material_type or "").upper() == "PROFILE"
        lots = _profile_lot_snapshot(db, material.id) if is_profile else []
        pieces = _profile_piece_snapshot(db, material.id) if is_profile else []
        db.add(
            MaterialInventoryLine(
                inventory_id=row.id,
                material_id=material.id,
                material_code=material.code or "",
                material_name=material.name,
                material_type=material.material_type or "CONSUMABLE",
                unit=material.unit or "dona",
                system_quantity=round(float(material.quantity or 0), 6),
                unit_cost=round(float(material.unit_cost or 0), 6),
                material_updated_at=material.updated_at,
                last_movement_id=_last_movement_id(db, material.id),
                snapshot_profile_lots_json=_json(lots),
                snapshot_profile_pieces_json=_json(pieces),
                counted_profile_lots_json="[]",
                version=1,
                created_at=now,
                updated_at=now,
            )
        )
    db.flush()
    db.refresh(row)
    return _inventory_payload(row, include_lines=True)


def get_inventory(db: Session, inventory_id: int) -> dict | None:
    row = (
        db.query(MaterialInventory)
        .options(joinedload(MaterialInventory.lines))
        .filter(MaterialInventory.id == inventory_id)
        .first()
    )
    return _inventory_payload(row, include_lines=True) if row else None


def list_inventories(db: Session, *, status: str = "", q: str = "", limit: int = 100) -> list[dict]:
    limit = max(1, min(int(limit or 100), 300))
    query = db.query(MaterialInventory).options(joinedload(MaterialInventory.lines))
    if status:
        query = query.filter(MaterialInventory.status == status.strip().upper())
    needle = (q or "").strip()
    if needle:
        like = f"%{needle}%"
        query = query.filter(
            or_(
                MaterialInventory.document_number.ilike(like),
                MaterialInventory.warehouse_name.ilike(like),
                MaterialInventory.created_by.ilike(like),
            )
        )
    rows = query.order_by(MaterialInventory.created_at.desc(), MaterialInventory.id.desc()).limit(limit).all()
    return [_inventory_payload(row) for row in rows]


def start_inventory(db: Session, inventory_id: int, username: str) -> dict:
    row = db.query(MaterialInventory).filter(MaterialInventory.id == inventory_id).with_for_update().first()
    if not row:
        _error("inventory_not_found", "Inventarizatsiya hujjati topilmadi", 404)
    if row.status != "DRAFT":
        _error("inventory_state_conflict", "Faqat qoralama hujjat sanashga boshlanishi mumkin", 409)
    row.status = "COUNTING"
    row.started_by = username
    row.started_at = datetime.utcnow()
    row.version = int(row.version or 1) + 1
    db.flush()
    return get_inventory(db, row.id)


def update_inventory_line(
    db: Session,
    inventory_id: int,
    line_id: int,
    username: str,
    *,
    expected_version: int,
    counted_quantity: float | None,
    counted_profile_lots: list[dict] | None = None,
    reason_code: str = "",
    notes: str = "",
) -> dict:
    header = db.query(MaterialInventory).filter(MaterialInventory.id == inventory_id).with_for_update().first()
    if not header:
        _error("inventory_not_found", "Inventarizatsiya hujjati topilmadi", 404)
    if header.status != "COUNTING":
        _error("inventory_not_counting", "Hujjat hozir sanash holatida emas", 409)
    line = (
        db.query(MaterialInventoryLine)
        .filter(MaterialInventoryLine.id == line_id, MaterialInventoryLine.inventory_id == inventory_id)
        .with_for_update()
        .first()
    )
    if not line:
        _error("inventory_line_not_found", "Inventarizatsiya qatori topilmadi", 404)
    if int(line.version or 1) != int(expected_version):
        _error("inventory_line_version_conflict", "Qator boshqa foydalanuvchi tomonidan yangilangan; ma'lumotni qayta yuklang", 409)

    is_profile = (line.material_type or "").upper() == "PROFILE"
    normalized_profile_rows: list[dict] = []
    if is_profile:
        if counted_profile_lots is None:
            _error("inventory_profile_count_required", "Profil material uchun uzunlik va dona bo'yicha sanash qatorlarini kiriting")
        seen = set()
        for item in counted_profile_lots:
            length_m = float(item.get("length_m") or 0)
            piece_count = int(item.get("piece_count") or 0)
            if length_m <= 0 or piece_count < 1 or float(item.get("piece_count") or 0) != piece_count:
                _error("inventory_profile_count_invalid", "Profil uzunligi va dona soni musbat bo'lishi kerak")
            warehouse = str(item.get("warehouse_name") or "").strip()[:120]
            location = str(item.get("location_code") or "").strip()[:120]
            lot_number = str(item.get("lot_number") or "").strip()[:120]
            key = (round(length_m, 6), warehouse.casefold(), location.casefold(), lot_number.casefold())
            if key in seen:
                _error("inventory_profile_count_duplicate", "Bir xil uzunlik va joylashuv qatorini takrorlamang")
            seen.add(key)
            normalized_profile_rows.append({
                "length_m": round(length_m, 6),
                "piece_count": piece_count,
                "total_meters": round(length_m * piece_count, 6),
                "warehouse_name": warehouse,
                "location_code": location,
                "lot_number": lot_number,
                "notes": str(item.get("notes") or "").strip()[:500],
            })
        calculated = round(sum(item["total_meters"] for item in normalized_profile_rows), 6)
        if counted_quantity is not None and abs(float(counted_quantity) - calculated) > 0.0001:
            _error("inventory_profile_meter_mismatch", "Profil metraji uzunlik × dona yig'indisiga teng bo'lishi kerak")
        new_count = calculated
    else:
        if counted_quantity is None:
            _error("inventory_count_required", "Haqiqiy qoldiqni kiriting")
        new_count = float(counted_quantity)
        if new_count < 0:
            _error("inventory_count_negative", "Haqiqiy qoldiq manfiy bo'lishi mumkin emas")
        if counted_profile_lots:
            _error("inventory_profile_rows_not_applicable", "Profil uzunlik qatorlari faqat profil materiallari uchun")

    clean_reason = (reason_code or "").strip().upper()
    if clean_reason and clean_reason not in ALLOWED_REASONS:
        _error("inventory_reason_invalid", "Sabab ro'yxatidan qiymat tanlang")
    now = datetime.utcnow()
    line.counted_quantity = round(new_count, 6)
    line.counted_profile_lots_json = _json(normalized_profile_rows)
    line.reason_code = clean_reason
    line.notes = (notes or "").strip()[:4000]
    line.counted_by = username
    line.counted_at = now
    line.updated_at = now
    line.version = int(line.version or 1) + 1
    header.version = int(header.version or 1) + 1
    db.flush()
    db.refresh(line)
    return _line_payload(line)


def _current_snapshot_still_matches(db: Session, line: MaterialInventoryLine) -> bool:
    material = db.query(Material).filter(Material.id == line.material_id).with_for_update().first()
    if not material or abs(float(material.quantity or 0) - float(line.system_quantity or 0)) > 0.0001:
        return False
    if abs(float(material.unit_cost or 0) - float(line.unit_cost or 0)) > 0.000001:
        return False
    if _last_movement_id(db, material.id) != int(line.last_movement_id or 0):
        return False
    if (line.material_type or "").upper() == "PROFILE":
        if _json(_profile_lot_snapshot(db, material.id)) != _json(json.loads(line.snapshot_profile_lots_json or "[]")):
            return False
        if _json(_profile_piece_snapshot(db, material.id)) != _json(json.loads(line.snapshot_profile_pieces_json or "[]")):
            return False
    return True


def submit_inventory(db: Session, inventory_id: int, username: str) -> dict:
    row = db.query(MaterialInventory).filter(MaterialInventory.id == inventory_id).with_for_update().first()
    if not row:
        _error("inventory_not_found", "Inventarizatsiya hujjati topilmadi", 404)
    if row.status != "COUNTING":
        _error("inventory_state_conflict", "Faqat sanash holatidagi hujjat tekshiruvga yuboriladi", 409)
    lines = (
        db.query(MaterialInventoryLine)
        .filter(MaterialInventoryLine.inventory_id == inventory_id)
        .order_by(MaterialInventoryLine.id)
        .with_for_update()
        .all()
    )
    if not lines:
        _error("inventory_empty", "Inventarizatsiyada material qatorlari yo'q", 409)
    missing = [line.material_name for line in lines if line.counted_quantity is None]
    if missing:
        preview = ", ".join(missing[:5])
        _error("inventory_incomplete", f"Sanalmagan materiallar bor: {preview}", 409)
    changed = [line.material_code or line.material_name for line in lines if not _current_snapshot_still_matches(db, line)]
    if changed:
        preview = ", ".join(changed[:5])
        _error("inventory_snapshot_stale", f"Sanash vaqtida ombor harakati o'zgargan: {preview}. Yangi inventarizatsiya hujjati oching.", 409)
    now = datetime.utcnow()
    row.status = "REVIEW"
    row.submitted_by = username
    row.submitted_at = now
    row.version = int(row.version or 1) + 1
    db.flush()
    return get_inventory(db, row.id)


def cancel_inventory(db: Session, inventory_id: int, username: str) -> dict:
    row = db.query(MaterialInventory).filter(MaterialInventory.id == inventory_id).with_for_update().first()
    if not row:
        _error("inventory_not_found", "Inventarizatsiya hujjati topilmadi", 404)
    if row.status not in {"DRAFT", "COUNTING"}:
        _error("inventory_state_conflict", "Tekshiruvga yuborilgan hujjatni bu amal bilan bekor qilib bo'lmaydi", 409)
    now = datetime.utcnow()
    row.status = "CANCELLED"
    row.cancelled_by = username
    row.cancelled_at = now
    row.notes = ((row.notes or "") + f"\nBekor qildi: {username}").strip()
    row.version = int(row.version or 1) + 1
    db.flush()
    return get_inventory(db, row.id)
