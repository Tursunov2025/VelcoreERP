"""MES dispatch packing/list template helpers."""

from __future__ import annotations

from sqlalchemy.orm import Session, joinedload

from models import MesDispatchLine, MesProductTemplate


def active_dispatch_lines(template: MesProductTemplate) -> list[MesDispatchLine]:
    lines = template.dispatch_lines or []
    return sorted(
        [
            line
            for line in lines
            if line.is_active and line.deleted_at is None
        ],
        key=lambda line: (line.sort_order, line.id),
    )


def serialize_dispatch_line(line: MesDispatchLine) -> dict:
    part = line.part
    material = line.material
    return {
        "id": line.id,
        "template_id": line.template_id,
        "part_id": line.part_id,
        "material_id": line.material_id,
        "part_number": part.part_number if part else (material.code if material else None),
        "part_name": part.name if part else (material.name if material else None),
        "part_unit": part.unit if part else (material.unit if material else line.unit),
        "material_code": material.code if material else None,
        "material_name": material.name if material else None,
        "required_quantity": float(line.required_quantity or 0),
        "unit": line.unit or (part.unit if part else material.unit if material else None),
        "notes": line.notes or "",
        "sort_order": int(line.sort_order or 0),
        "is_active": bool(line.is_active),
        "created_at": line.created_at,
    }


def serialize_dispatch(template: MesProductTemplate) -> dict:
    lines = active_dispatch_lines(template)
    return {
        "lines": [serialize_dispatch_line(line) for line in lines],
        "summary": {
            "items_count": len(lines),
            "total_required_quantity": sum(
                float(line.required_quantity or 0) for line in lines
            ),
        },
    }


def next_dispatch_sort_order(db: Session, template_id: int) -> int:
    last = (
        db.query(MesDispatchLine)
        .filter(
            MesDispatchLine.template_id == template_id,
            MesDispatchLine.is_active.is_(True),
            MesDispatchLine.deleted_at.is_(None),
        )
        .order_by(
            MesDispatchLine.sort_order.desc(),
            MesDispatchLine.id.desc(),
        )
        .first()
    )
    if not last:
        return 0
    return int(last.sort_order or 0) + 1


def find_dispatch_line(
    db: Session,
    template_id: int,
    line_id: int,
    *,
    active_only: bool = True,
) -> MesDispatchLine | None:
    query = (
        db.query(MesDispatchLine)
        .options(
            joinedload(MesDispatchLine.part),
            joinedload(MesDispatchLine.material),
        )
        .filter(
            MesDispatchLine.id == line_id,
            MesDispatchLine.template_id == template_id,
        )
    )
    if active_only:
        query = query.filter(
            MesDispatchLine.is_active.is_(True),
            MesDispatchLine.deleted_at.is_(None),
        )
    return query.first()
