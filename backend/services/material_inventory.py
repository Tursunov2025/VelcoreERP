"""Raw-material inventory count workflow.

Counting, recount, review and approval record the document only.
They never change Material.quantity, profile lots, pieces, or stock movements.
"""

from __future__ import annotations

from datetime import datetime
import json
import secrets

from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload

from models import Material, MaterialReceipt, MaterialStockLengthLot, MaterialStockPiece, MaterialStockMovement
from models_material_inventory import (
    MaterialInventory,
    MaterialInventoryAssignment,
    MaterialInventoryAudit,
    MaterialInventoryCountEvent,
    MaterialInventoryEvidence,
    MaterialInventoryLine,
    MaterialInventoryZone,
)

EPSILON = 0.000001
ALLOWED_REASONS = {
    "MISSING_ISSUE",
    "CUTTING_SCRAP",
    "LOSS",
    "MEASUREMENT_ERROR",
    "RECEIPT_VARIANCE",
    "SHORTAGE",
    "SURPLUS",
    "WRONG_LOCATION",
    "DAMAGED",
    "LOT_ERROR",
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


def _loads(value) -> list:
    try:
        parsed = json.loads(value or "[]")
    except (TypeError, ValueError):
        return []
    return parsed if isinstance(parsed, list) else []


def _audit(db: Session, inventory_id: int, username: str, action: str, *, line_id: int | None = None, old=None, new=None) -> None:
    db.add(MaterialInventoryAudit(
        inventory_id=inventory_id,
        line_id=line_id,
        action=action,
        username=username,
        created_at=datetime.utcnow(),
        old_json=_json(old or {}),
        new_json=_json(new or {}),
    ))


def _location_for_material(db: Session, material_id: int, lots: list[dict]) -> str:
    for lot in lots:
        if lot.get("location_code"):
            return str(lot["location_code"])
    receipt = (
        db.query(MaterialReceipt.location_code)
        .filter(MaterialReceipt.material_id == material_id, MaterialReceipt.location_code != "")
        .order_by(MaterialReceipt.id.desc())
        .first()
    )
    return (receipt[0] if receipt else "") or ""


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
        "counted_profile_pieces": _loads(line.counted_profile_pieces_json),
        "location_code": line.location_code or "",
        "damaged": bool(line.damaged),
        "system_hidden": False,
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
        "progress_percent": round((100.0 * len(counted) / len(lines)) if lines else 0, 1),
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
        "blind_count": bool(row.blind_count),
        "responsible_username": row.responsible_username or row.created_by,
        "approved_by": row.approved_by,
        "approved_at": row.approved_at,
        "ended_at": row.submitted_at or row.approved_at or row.cancelled_at,
        "version": int(row.version or 1),
        "summary": _summary(lines),
    }
    if include_lines:
        result["lines"] = [_line_payload(line) for line in lines]
    return result


def create_inventory(
    db: Session,
    username: str,
    *,
    warehouse_name: str = "Xom ashyo ombori",
    notes: str = "",
    blind_count: bool = False,
    responsible_username: str = "",
    counters: list[str] | None = None,
    zones: list[dict] | None = None,
) -> dict:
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
        blind_count=bool(blind_count),
        responsible_username=(responsible_username or username).strip()[:100],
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
                counted_profile_pieces_json="[]",
                location_code=_location_for_material(db, material.id, lots)[:120],
                version=1,
                created_at=now,
                updated_at=now,
            )
        )
    responsible = (responsible_username or username).strip()[:100]
    db.add(MaterialInventoryAssignment(
        inventory_id=row.id, username=responsible, role="RESPONSIBLE", created_at=now,
    ))
    for counter in counters or []:
        name = str(counter or "").strip()[:100]
        if name and name != responsible:
            db.add(MaterialInventoryAssignment(
                inventory_id=row.id, username=name, role="COUNTER", created_at=now,
            ))
    for zone in zones or []:
        db.add(MaterialInventoryZone(
            inventory_id=row.id,
            location_id=int(zone["location_id"]) if zone.get("location_id") else None,
            zone_code=str(zone.get("zone_code") or "").strip()[:120],
            zone_name=str(zone.get("zone_name") or zone.get("zone_code") or "").strip()[:180],
            assigned_username=str(zone.get("assigned_username") or "").strip()[:100],
            created_at=now,
        ))
    _audit(db, row.id, username, "DOCUMENT_CREATED", new={
        "document_number": row.document_number,
        "blind_count": bool(blind_count),
        "warehouse_name": row.warehouse_name,
    })
    db.flush()
    db.refresh(row)
    return get_inventory(db, row.id)


def _team_payload(db: Session, inventory_id: int) -> dict:
    zones = db.query(MaterialInventoryZone).filter(MaterialInventoryZone.inventory_id == inventory_id).all()
    assignments = db.query(MaterialInventoryAssignment).filter(MaterialInventoryAssignment.inventory_id == inventory_id).all()
    return {
        "zones": [
            {
                "id": zone.id,
                "location_id": zone.location_id,
                "zone_code": zone.zone_code,
                "zone_name": zone.zone_name,
                "assigned_username": zone.assigned_username,
            }
            for zone in zones
        ],
        "assignments": [
            {"id": row.id, "username": row.username, "role": row.role}
            for row in assignments
        ],
    }


def get_inventory(db: Session, inventory_id: int) -> dict | None:
    row = (
        db.query(MaterialInventory)
        .options(joinedload(MaterialInventory.lines))
        .filter(MaterialInventory.id == inventory_id)
        .first()
    )
    if not row:
        return None
    payload = _inventory_payload(row, include_lines=True)
    payload.update(_team_payload(db, row.id))
    evidence = db.query(MaterialInventoryEvidence).filter(MaterialInventoryEvidence.inventory_id == row.id).all()
    by_line: dict[int, list] = {}
    for item in evidence:
        by_line.setdefault(item.line_id, []).append({
            "id": item.id,
            "file_url": item.file_url,
            "original_name": item.original_name,
            "damaged": bool(item.damaged),
            "notes": item.notes,
            "uploaded_by": item.uploaded_by,
            "uploaded_at": item.uploaded_at,
        })
    for line in payload.get("lines") or []:
        line["evidence"] = by_line.get(line["id"], [])
    payload["audits"] = [
        {
            "id": item.id,
            "line_id": item.line_id,
            "action": item.action,
            "username": item.username,
            "created_at": item.created_at,
            "old": json.loads(item.old_json or "{}"),
            "new": json.loads(item.new_json or "{}"),
        }
        for item in db.query(MaterialInventoryAudit)
        .filter(MaterialInventoryAudit.inventory_id == row.id)
        .order_by(MaterialInventoryAudit.id.desc())
        .limit(200)
        .all()
    ]
    payload["count_events"] = [
        {
            "id": item.id,
            "line_id": item.line_id,
            "round_number": item.round_number,
            "counted_quantity": float(item.counted_quantity or 0),
            "reason_code": item.reason_code,
            "notes": item.notes,
            "counted_by": item.counted_by,
            "counted_at": item.counted_at,
        }
        for item in db.query(MaterialInventoryCountEvent)
        .filter(MaterialInventoryCountEvent.inventory_id == row.id)
        .order_by(MaterialInventoryCountEvent.id)
        .all()
    ]
    return payload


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
    _audit(db, row.id, username, "COUNTING_STARTED")
    db.flush()
    return get_inventory(db, row.id)


def _assert_zone_access(db: Session, header: MaterialInventory, line: MaterialInventoryLine, username: str, approver: bool) -> None:
    if approver or username == (header.responsible_username or header.created_by):
        return
    zones = db.query(MaterialInventoryZone).filter(MaterialInventoryZone.inventory_id == header.id).all()
    if not zones:
        return
    mine = [zone for zone in zones if (zone.assigned_username or "") == username]
    if not mine:
        _error("inventory_zone_forbidden", "Bu zona sizga biriktirilmagan", 403)
    codes = {(zone.zone_code or "").casefold() for zone in mine if zone.zone_code}
    location = (line.location_code or "").casefold()
    if location and codes and location not in codes:
        _error("inventory_zone_forbidden", "Bu material boshqa zonaga biriktirilgan", 403)


def update_inventory_line(
    db: Session,
    inventory_id: int,
    line_id: int,
    username: str,
    *,
    expected_version: int,
    counted_quantity: float | None,
    counted_profile_lots: list[dict] | None = None,
    counted_profile_pieces: list[dict] | None = None,
    reason_code: str = "",
    notes: str = "",
    damaged: bool = False,
    approver: bool = False,
) -> dict:
    header = db.query(MaterialInventory).filter(MaterialInventory.id == inventory_id).with_for_update().first()
    if not header:
        _error("inventory_not_found", "Inventarizatsiya hujjati topilmadi", 404)
    if header.status == "APPROVED":
        _error("inventory_locked", "Tasdiqlangan hujjatni o'zgartirib bo'lmaydi", 409)
    if header.status not in {"COUNTING", "RECOUNT"}:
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
    _assert_zone_access(db, header, line, username, approver)

    is_profile = (line.material_type or "").upper() == "PROFILE"
    normalized_profile_rows: list[dict] = []
    normalized_pieces: list[dict] = []
    piece_rows = counted_profile_pieces or []
    if piece_rows and counted_profile_lots:
        _error("inventory_profile_double_count", "Lot va fizik bo'lakni birga qo'shib hisoblamang", 400)
    if is_profile and piece_rows:
        seen_pieces = set()
        for item in piece_rows:
            length_m = float(item.get("length_m") or 0)
            if length_m <= 0:
                _error("inventory_profile_count_invalid", "Profil uzunligi va dona soni musbat bo'lishi kerak")
            piece_id = int(item["piece_id"]) if item.get("piece_id") else None
            if piece_id and piece_id in seen_pieces:
                _error("inventory_profile_count_duplicate", "Bir xil fizik bo'lak ikki marta sanalmasin")
            if piece_id:
                seen_pieces.add(piece_id)
            found = bool(item.get("found", True))
            normalized_pieces.append({
                "piece_id": piece_id,
                "length_m": round(length_m, 6),
                "found": found,
                "status": str(item.get("status") or "")[:24],
                "location_code": str(item.get("location_code") or "")[:120],
                "lot_number": str(item.get("lot_number") or "")[:120],
            })
        calculated = round(sum(item["length_m"] for item in normalized_pieces if item["found"]), 6)
        if counted_quantity is not None and abs(float(counted_quantity) - calculated) > 0.0001:
            _error("inventory_profile_meter_mismatch", "Profil metraji uzunlik × dona yig'indisiga teng bo'lishi kerak")
        new_count = calculated
    elif is_profile:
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
        if counted_profile_lots or piece_rows:
            _error("inventory_profile_rows_not_applicable", "Profil uzunlik qatorlari faqat profil materiallari uchun")

    clean_reason = (reason_code or "").strip().upper()
    if clean_reason and clean_reason not in ALLOWED_REASONS:
        _error("inventory_reason_invalid", "Sabab ro'yxatidan qiymat tanlang")
    now = datetime.utcnow()
    previous = {
        "counted_quantity": None if line.counted_quantity is None else float(line.counted_quantity),
        "reason_code": line.reason_code or "",
    }
    prior_rounds = int(
        db.query(func.count(MaterialInventoryCountEvent.id))
        .filter(MaterialInventoryCountEvent.line_id == line.id)
        .scalar()
        or 0
    )
    line.counted_quantity = round(new_count, 6)
    line.counted_profile_lots_json = _json(normalized_profile_rows)
    line.counted_profile_pieces_json = _json(normalized_pieces)
    line.reason_code = clean_reason
    line.notes = (notes or "").strip()[:4000]
    line.damaged = bool(damaged)
    line.counted_by = username
    line.counted_at = now
    line.updated_at = now
    line.version = int(line.version or 1) + 1
    header.version = int(header.version or 1) + 1
    db.add(MaterialInventoryCountEvent(
        inventory_id=header.id,
        line_id=line.id,
        round_number=prior_rounds + 1,
        counted_quantity=line.counted_quantity,
        counted_profile_lots_json=line.counted_profile_lots_json,
        counted_profile_pieces_json=line.counted_profile_pieces_json,
        reason_code=clean_reason,
        notes=line.notes,
        counted_by=username,
        counted_at=now,
    ))
    action = "MATERIAL_RECOUNTED" if prior_rounds else "MATERIAL_COUNTED"
    if previous["counted_quantity"] is not None and previous["counted_quantity"] != float(line.counted_quantity):
        action = "QUANTITY_CHANGED" if prior_rounds else action
    if previous["reason_code"] and previous["reason_code"] != clean_reason:
        _audit(db, header.id, username, "REASON_CHANGED", line_id=line.id, old=previous, new={"reason_code": clean_reason})
    _audit(db, header.id, username, action, line_id=line.id, old=previous, new={
        "counted_quantity": float(line.counted_quantity),
        "reason_code": clean_reason,
        "round_number": prior_rounds + 1,
    })
    db.flush()
    db.refresh(line)
    payload = _line_payload(line)
    if header.blind_count and not approver:
        for key in (
            "system_quantity", "difference", "difference_value", "shortage_quantity",
            "surplus_quantity", "shortage_value", "surplus_value", "unit_cost",
        ):
            payload[key] = None
        payload["system_hidden"] = True
        payload["profile_lot_snapshot"] = []
        payload["profile_piece_snapshot"] = []
    return payload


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
    if row.status not in {"COUNTING", "RECOUNT"}:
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
    unexplained = [
        line.material_code or line.material_name
        for line in lines
        if abs(float(line.counted_quantity) - float(line.system_quantity or 0)) > 0.0001 and not (line.reason_code or "").strip()
    ]
    if unexplained:
        preview = ", ".join(unexplained[:5])
        _error("inventory_reason_required", f"Tafovutli material uchun sabab tanlang: {preview}", 409)
    changed = [line.material_code or line.material_name for line in lines if not _current_snapshot_still_matches(db, line)]
    if changed:
        preview = ", ".join(changed[:5])
        _error("inventory_snapshot_stale", f"Sanash vaqtida ombor harakati o'zgargan: {preview}. Yangi inventarizatsiya hujjati oching.", 409)
    now = datetime.utcnow()
    row.status = "REVIEW"
    row.submitted_by = username
    row.submitted_at = now
    row.version = int(row.version or 1) + 1
    _audit(db, row.id, username, "SUBMITTED_FOR_REVIEW")
    db.flush()
    return get_inventory(db, row.id)


def cancel_inventory(db: Session, inventory_id: int, username: str) -> dict:
    row = db.query(MaterialInventory).filter(MaterialInventory.id == inventory_id).with_for_update().first()
    if not row:
        _error("inventory_not_found", "Inventarizatsiya hujjati topilmadi", 404)
    if row.status not in {"DRAFT", "COUNTING", "RECOUNT"}:
        _error("inventory_state_conflict", "Tekshiruvga yuborilgan hujjatni bu amal bilan bekor qilib bo'lmaydi", 409)
    now = datetime.utcnow()
    row.status = "CANCELLED"
    row.cancelled_by = username
    row.cancelled_at = now
    row.notes = ((row.notes or "") + f"\nBekor qildi: {username}").strip()
    row.version = int(row.version or 1) + 1
    _audit(db, row.id, username, "DOCUMENT_CANCELLED")
    db.flush()
    return get_inventory(db, row.id)


def redact_inventory(payload: dict | None, *, reveal: bool) -> dict | None:
    if not payload or reveal or not payload.get("blind_count"):
        return payload
    hidden_lines = []
    for line in payload.get("lines") or []:
        hidden = {
            **line,
            "system_quantity": None,
            "difference": None,
            "difference_value": None,
            "shortage_quantity": None,
            "surplus_quantity": None,
            "shortage_value": None,
            "surplus_value": None,
            "unit_cost": None,
            "system_hidden": True,
            "profile_lot_snapshot": [],
            "profile_piece_snapshot": [],
        }
        hidden_lines.append(hidden)
    summary = dict(payload.get("summary") or {})
    for key in ("shortage_items", "surplus_items", "balanced_items", "shortage_value", "surplus_value"):
        summary[key] = None
    summary["system_hidden"] = True
    result = {**payload, "summary": summary, "count_events": []}
    if "lines" in payload:
        result["lines"] = hidden_lines
    return result


def scan_inventory_code(db: Session, inventory_id: int, code: str) -> dict:
    needle = (code or "").strip()
    if not needle:
        _error("inventory_scan_empty", "Shtrix-kod yoki material kodini kiriting")
    row = db.query(MaterialInventory).filter(MaterialInventory.id == inventory_id).first()
    if not row:
        _error("inventory_not_found", "Inventarizatsiya hujjati topilmadi", 404)
    folded = needle.casefold()
    lines = db.query(MaterialInventoryLine).filter(MaterialInventoryLine.inventory_id == inventory_id).all()
    match = None
    for line in lines:
        names = {(line.material_code or "").casefold()}
        material = db.query(Material).filter(Material.id == line.material_id).first()
        if material and material.barcode:
            names.add(material.barcode.casefold())
        for lot in _loads(line.snapshot_profile_lots_json):
            if lot.get("lot_number"):
                names.add(str(lot["lot_number"]).casefold())
        if folded in names:
            match = line
            break
    if match is None:
        _error("inventory_scan_not_found", "Bu kod bo'yicha material inventarizatsiyada topilmadi", 404)
    return {
        "found": True,
        "already_counted": match.counted_quantity is not None,
        "line_id": match.id,
        "material_code": match.material_code,
        "material_name": match.material_name,
        "location_code": match.location_code or "",
        "counted_quantity": None if match.counted_quantity is None else float(match.counted_quantity),
    }


def request_recount(db: Session, inventory_id: int, username: str, *, line_ids: list[int], reason: str) -> dict:
    row = db.query(MaterialInventory).filter(MaterialInventory.id == inventory_id).with_for_update().first()
    if not row:
        _error("inventory_not_found", "Inventarizatsiya hujjati topilmadi", 404)
    if row.status != "REVIEW":
        _error("inventory_state_conflict", "Qayta sanash faqat tekshiruvdagi hujjat uchun ochiladi", 409)
    clean_reason = (reason or "").strip()
    if not clean_reason:
        _error("inventory_reason_required", "Qayta sanash sababini yozing")
    lines = (
        db.query(MaterialInventoryLine)
        .filter(MaterialInventoryLine.inventory_id == inventory_id, MaterialInventoryLine.id.in_(line_ids or [-1]))
        .all()
    )
    if not lines:
        _error("inventory_line_not_found", "Qayta sanash uchun material tanlang", 404)
    row.status = "RECOUNT"
    row.version = int(row.version or 1) + 1
    for line in lines:
        _audit(db, row.id, username, "RECOUNT_REQUESTED", line_id=line.id, old={
            "counted_quantity": None if line.counted_quantity is None else float(line.counted_quantity),
            "reason_code": line.reason_code,
        }, new={"reason": clean_reason[:500]})
    db.flush()
    return get_inventory(db, row.id)


def approve_inventory(db: Session, inventory_id: int, username: str) -> dict:
    row = db.query(MaterialInventory).filter(MaterialInventory.id == inventory_id).with_for_update().first()
    if not row:
        _error("inventory_not_found", "Inventarizatsiya hujjati topilmadi", 404)
    if row.status != "REVIEW":
        _error("inventory_state_conflict", "Faqat tekshiruvdagi hujjat tasdiqlanadi", 409)
    before = _stock_fingerprint(db)
    row.status = "APPROVED"
    row.approved_by = username
    row.approved_at = datetime.utcnow()
    row.version = int(row.version or 1) + 1
    _audit(db, row.id, username, "DOCUMENT_APPROVED")
    db.flush()
    after = _stock_fingerprint(db)
    if before != after:
        _error("inventory_stock_guard", "Tasdiqlash ombor qoldig'ini o'zgartira olmaydi", 500)
    return get_inventory(db, row.id)


def _stock_fingerprint(db: Session) -> tuple:
    materials = tuple(
        (item.id, float(item.quantity or 0))
        for item in db.query(Material.id, Material.quantity).order_by(Material.id).all()
    )
    lots = tuple(
        (item.id, int(item.pieces_on_hand or 0), float(item.total_meters or 0))
        for item in db.query(MaterialStockLengthLot.id, MaterialStockLengthLot.pieces_on_hand, MaterialStockLengthLot.total_meters)
        .order_by(MaterialStockLengthLot.id)
        .all()
    )
    pieces = db.query(func.count(MaterialStockPiece.id)).scalar() or 0
    movements = db.query(func.count(MaterialStockMovement.id)).scalar() or 0
    return materials, lots, pieces, movements


def dashboard(db: Session, *, reveal_values: bool) -> dict:
    rows = db.query(MaterialInventory).options(joinedload(MaterialInventory.lines)).all()
    by_status = {key: 0 for key in ("DRAFT", "COUNTING", "REVIEW", "RECOUNT", "APPROVED", "CANCELLED")}
    shortage = 0.0
    surplus = 0.0
    warehouses: dict[str, dict] = {}
    types: dict[str, dict] = {}
    staff: dict[str, int] = {}
    for row in rows:
        by_status[row.status] = by_status.get(row.status, 0) + 1
        bucket = warehouses.setdefault(row.warehouse_name or "", {"documents": 0, "shortage_value": 0.0, "surplus_value": 0.0})
        bucket["documents"] += 1
        summary = _summary(list(row.lines or []))
        if reveal_values or not row.blind_count:
            shortage += summary["shortage_value"]
            surplus += summary["surplus_value"]
            bucket["shortage_value"] = round(bucket["shortage_value"] + summary["shortage_value"], 2)
            bucket["surplus_value"] = round(bucket["surplus_value"] + summary["surplus_value"], 2)
            for line in row.lines or []:
                if line.counted_quantity is None:
                    continue
                kind = types.setdefault(line.material_type or "CONSUMABLE", {"shortage_value": 0.0, "surplus_value": 0.0})
                delta = float(line.counted_quantity) - float(line.system_quantity or 0)
                value = delta * float(line.unit_cost or 0)
                if value < 0:
                    kind["shortage_value"] = round(kind["shortage_value"] + abs(value), 2)
                elif value > 0:
                    kind["surplus_value"] = round(kind["surplus_value"] + value, 2)
                if line.counted_by:
                    staff[line.counted_by] = staff.get(line.counted_by, 0) + 1
    return {
        "documents": len(rows),
        "by_status": by_status,
        "in_progress": by_status.get("COUNTING", 0) + by_status.get("RECOUNT", 0),
        "in_review": by_status.get("REVIEW", 0),
        "approved": by_status.get("APPROVED", 0),
        "shortage_value": None if not reveal_values and any(row.blind_count for row in rows) else round(shortage, 2),
        "surplus_value": None if not reveal_values and any(row.blind_count for row in rows) else round(surplus, 2),
        "warehouses": [{"warehouse_name": name, **values} for name, values in sorted(warehouses.items())],
        "material_types": [{"material_type": name, **values} for name, values in sorted(types.items())],
        "counters": [{"username": name, "counted_lines": count} for name, count in sorted(staff.items())],
        "values_hidden": not reveal_values and any(row.blind_count for row in rows),
    }


def save_inventory_evidence(
    db: Session,
    inventory_id: int,
    line_id: int,
    username: str,
    *,
    file_url: str,
    original_name: str,
    content_type: str,
    damaged: bool,
    notes: str,
) -> dict:
    header = db.query(MaterialInventory).filter(MaterialInventory.id == inventory_id).first()
    if not header:
        _error("inventory_not_found", "Inventarizatsiya hujjati topilmadi", 404)
    if header.status == "APPROVED":
        _error("inventory_locked", "Tasdiqlangan hujjatga dalil qo'shib bo'lmaydi", 409)
    line = (
        db.query(MaterialInventoryLine)
        .filter(MaterialInventoryLine.id == line_id, MaterialInventoryLine.inventory_id == inventory_id)
        .first()
    )
    if not line:
        _error("inventory_line_not_found", "Inventarizatsiya qatori topilmadi", 404)
    if damaged:
        line.damaged = True
    item = MaterialInventoryEvidence(
        inventory_id=inventory_id,
        line_id=line_id,
        file_url=file_url,
        original_name=(original_name or "")[:255],
        content_type=(content_type or "")[:120],
        damaged=bool(damaged),
        notes=(notes or "")[:1000],
        uploaded_by=username,
        uploaded_at=datetime.utcnow(),
    )
    db.add(item)
    _audit(db, inventory_id, username, "EVIDENCE_ADDED", line_id=line_id, new={"file_url": file_url, "damaged": bool(damaged)})
    db.flush()
    return {"id": item.id, "file_url": item.file_url, "original_name": item.original_name, "damaged": bool(item.damaged)}
