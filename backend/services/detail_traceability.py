"""Idempotent QR identity generation for physical MES BOM details."""

from __future__ import annotations

import math
import secrets
import uuid
from datetime import datetime
from decimal import Decimal, InvalidOperation

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from models import MesDetailQR, MesJobBomLine, MesJobRouteStep
from services.feature_flags import traceability_enabled
from services.print_jobs import queue_detail_qr_print_job


_NON_PRODUCTION_STAGE_WORDS = (
    "upakov",
    "qadoq",
    "packag",
    "nazorat",
    "sifat",
    "quality",
    "ombor",
    "sklad",
    "warehouse",
    "yuklash",
    "dispatch",
    "logistics",
)


def _is_physical_piece_unit(unit: str | None) -> bool:
    normalized = (unit or "").strip().lower()
    return normalized == "dona" or normalized.startswith("dona ")


def _is_production_stage(stage_name: str | None) -> bool:
    normalized = (stage_name or "").strip().lower()
    return not any(word in normalized for word in _NON_PRODUCTION_STAGE_WORDS)


def _physical_quantity(line: MesJobBomLine) -> int:
    raw = line.production_required_quantity
    try:
        quantity = Decimal(str(raw if raw is not None else 0))
    except (InvalidOperation, ValueError):
        raise ValueError(
            f"BOM line {line.id}: ishlab chiqarish miqdori noto'g'ri"
        )

    if not quantity.is_finite() or quantity < 0:
        raise ValueError(
            f"BOM line {line.id}: ishlab chiqarish miqdori noto'g'ri ({raw})"
        )

    if quantity != quantity.to_integral_value():
        raise ValueError(
            f"BOM line {line.id}: kasrli dona miqdori QR uchun ruxsat etilmaydi ({raw})"
        )

    return int(quantity)


def ensure_detail_qrs_for_first_stage(
    db: Session,
    job,
    step: MesJobRouteStep,
    username: str,
) -> list[MesDetailQR]:
    """
    Create one stable QR identity per physical BOM detail unit.

    Call after the terminal's existing stock/material checks succeed and
    before the route step is marked started. Does not commit the transaction.
    """
    if not traceability_enabled():
        return []

    required_steps = sorted(
        (item for item in (job.route_steps or []) if item.is_required),
        key=lambda item: (item.step_order, item.id),
    )

    if not required_steps or required_steps[0].id != step.id:
        return []

    if not _is_production_stage(step.stage_name):
        return []

    lines = (
        db.query(MesJobBomLine)
        .filter(MesJobBomLine.job_id == job.id)
        .order_by(MesJobBomLine.sort_order, MesJobBomLine.id)
        .all()
    )

    eligible = []
    for line in lines:
        if not _is_physical_piece_unit(line.unit):
            continue

        quantity = _physical_quantity(line)
        if quantity > 0:
            eligible.append((line, quantity))

    created_or_existing: list[MesDetailQR] = []
    now = datetime.utcnow()
    stage_name = (step.stage_name or "").strip()[:120]

    for line, quantity in eligible:
        existing_rows = (
            db.query(MesDetailQR)
            .filter(MesDetailQR.bom_line_id == line.id)
            .order_by(MesDetailQR.unit_index)
            .all()
        )
        by_index = {row.unit_index: row for row in existing_rows}

        for unit_index in range(1, quantity + 1):
            existing = by_index.get(unit_index)
            if existing is not None:
                created_or_existing.append(existing)
                continue

            token = secrets.token_urlsafe(24)
            serial = f"DTL-{now.year}-{uuid.uuid4().hex[:12].upper()}"

            row = MesDetailQR(
                job_id=job.id,
                bom_line_id=line.id,
                part_id=line.part_id,
                first_stage_id=step.stage_id,
                first_stage_name=stage_name,
                unit_index=unit_index,
                serial_number=serial,
                qr_token=token,
                # Opaque token until the public detail-tracking endpoint is added.
                qr_data=token,
                status="created",
                created_at=now,
                created_by=(username or "")[:100],
            )

            try:
                with db.begin_nested():
                    db.add(row)
                    db.flush()
                by_index[unit_index] = row
                created_or_existing.append(row)
            except IntegrityError:
                # A concurrent request may have created this BOM unit.
                winner = (
                    db.query(MesDetailQR)
                    .filter(
                        MesDetailQR.bom_line_id == line.id,
                        MesDetailQR.unit_index == unit_index,
                    )
                    .first()
                )
                if winner is None:
                    raise
                by_index[unit_index] = winner
                created_or_existing.append(winner)

    return created_or_existing



def queue_detail_qr_print_jobs_if_job_completed(db: Session, job) -> list:
    """Queue detail labels only after every required route step is complete."""
    if not traceability_enabled() or getattr(job, "status", None) != "completed":
        return []

    required_steps = [
        step for step in (getattr(job, "route_steps", None) or [])
        if step.is_required
    ]
    if not required_steps or any(step.completed_at is None for step in required_steps):
        return []

    detail_qrs = (
        db.query(MesDetailQR)
        .filter(MesDetailQR.job_id == job.id)
        .order_by(MesDetailQR.id)
        .all()
    )

    queued = []
    for detail_qr in detail_qrs:
        queued.append(queue_detail_qr_print_job(db, detail_qr))
    return queued



def queue_detail_qr_print_jobs_for_completed_first_stage(
    db: Session, job, step
) -> list:
    """Queue detail QR labels as soon as their first production stage completes."""
    if not traceability_enabled() or not getattr(step, "completed_at", None):
        return []

    detail_qrs = (
        db.query(MesDetailQR)
        .filter(
            MesDetailQR.job_id == job.id,
            MesDetailQR.first_stage_id == step.stage_id,
        )
        .order_by(MesDetailQR.id)
        .all()
    )

    return [queue_detail_qr_print_job(db, qr) for qr in detail_qrs]


def public_detail_url(token: str) -> str:
    """Public URL encoded into an individual detail QR label."""
    return f"https://erp.velcore.uz/track/detail/{token}"


def serialize_detail_qr(row: MesDetailQR, include_internal: bool = False) -> dict:
    part = row.part
    job = row.job
    result = {
        "serial_number": row.serial_number,
        "part_code": getattr(part, "part_number", "") or "",
        "part_name": getattr(part, "name", "") or "",
        "unit_index": row.unit_index,
        "first_stage": row.first_stage_name,
        "status": row.status,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }
    if include_internal:
        result.update({
            "id": row.id,
            "job_id": row.job_id,
            "bom_line_id": row.bom_line_id,
            "part_id": row.part_id,
            "qr_token": row.qr_token,
            "job_number": getattr(job, "job_number", "") if job else "",
        })
    return result



def build_detail_label_png(row: MesDetailQR) -> bytes:
    """Render Velcore industrial detail QR label, 50x30 mm."""
    from io import BytesIO
    import qrcode
    from PIL import Image, ImageDraw, ImageFont

    width, height = 591, 354
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)

    def draw_label_text(*args, **kwargs):
        color = kwargs.get("fill", "black")
        kwargs["stroke_width"] = 1
        kwargs["stroke_fill"] = color
        draw.text(*args, **kwargs)

    font_dir = "/usr/share/fonts/truetype/dejavu"

    def load_font(name, size):
        try:
            return ImageFont.truetype(f"{font_dir}/{name}", size)
        except OSError:
            return ImageFont.load_default()

    bold = load_font("DejaVuSans-Bold.ttf", 25)
    regular = load_font("DejaVuSans-Bold.ttf", 21)
    small_bold = load_font("DejaVuSans-Bold.ttf", 15)
    serial_font = load_font("DejaVuSans-Bold.ttf", 27)
    tiny = load_font("DejaVuSans-Bold.ttf", 14)

    black = "black"

    # Outer frame
    draw.rounded_rectangle(
        (5, 5, width - 6, height - 6),
        radius=17,
        outline=black,
        width=3,
    )

    # QR code: original ERP token URL is preserved.
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=4,
    )
    qr.add_data(public_detail_url(row.qr_token))
    qr.make(fit=True)

    qr_image = qr.make_image(
        fill_color="black",
        back_color="white",
    ).convert("RGB")

    qr_image = qr_image.resize((215, 215), Image.Resampling.NEAREST)
    image.paste(qr_image, (17, 69))

    # Vertical divider
    draw.line((245, 20, 245, 334), fill=black, width=2)

    # Velcore logo mark and wordmark
    draw.polygon(
        [(265, 24), (282, 24), (296, 48), (310, 24),
         (327, 24), (296, 70)],
        fill=black,
    )
    draw_label_text((337, 27), "VELCORE", font=bold, fill=black)
    draw.line((260, 79, 575, 79), fill=black, width=2)

    part = row.part
    part_code = (getattr(part, "part_number", "") or "DETAL").strip()
    part_name = (getattr(part, "name", "") or "").strip()
    stage = (row.first_stage_name or "Belgilanmagan").strip()
    serial = (row.serial_number or "").strip()

    def fit_text(text, font, max_width):
        text = str(text)
        while text and draw.textbbox((0, 0), text, font=font)[2] > max_width:
            text = text[:-1]
        if text != str(text):
            text = text.rstrip() + "..."
        return text

    # Part code and name
    draw_label_text((260, 91), "DETAL KODI", font=tiny, fill=black)
    draw_label_text(
        (260, 108),
        fit_text(part_code, small_bold, 310),
        font=small_bold,
        fill=black,
    )
    draw_label_text(
        (260, 132),
        fit_text(part_name, regular, 310),
        font=regular,
        fill=black,
    )

    draw.line((260, 163, 575, 163), fill=black, width=1)

    # Production stage
    draw_label_text((260, 174), "ISHLAB CHIQARISH BOSQICHI", font=tiny, fill=black)
    draw_label_text(
        (260, 194),
        fit_text(stage, small_bold, 300),
        font=small_bold,
        fill=black,
    )

    # Serial number in a high-contrast bottom panel
    draw.rounded_rectangle(
        (255, 232, 578, 327),
        radius=9,
        fill=black,
    )
    draw_label_text((269, 240), "SERIYA RAQAMI", font=tiny, fill="white")
    draw_label_text(
        (269, 263),
        fit_text(serial, serial_font, 292),
        font=serial_font,
        fill="white",
    )

    output = BytesIO()
    image.save(output, format="PNG", dpi=(300, 300))
    return output.getvalue()


def serialize_public_detail_passport(db: Session, row: MesDetailQR) -> dict:
    """Return public production history for one physical detail."""
    from models import (
        ProjectProductionOperation,
        ProjectProductionOperationParticipant,
    )

    job = row.job
    line = row.bom_line
    project = getattr(job, "project", None) if job else None

    operations = (
        db.query(ProjectProductionOperation)
        .filter(
            ProjectProductionOperation.job_id == row.job_id,
            ProjectProductionOperation.job_line_id == row.bom_line_id,
        )
        .order_by(
            ProjectProductionOperation.occurred_at.asc(),
            ProjectProductionOperation.id.asc(),
        )
        .all()
    )

    history = []
    total_seconds = 0

    for operation in operations:
        participants = (
            db.query(ProjectProductionOperationParticipant)
            .filter(
                ProjectProductionOperationParticipant.operation_id == operation.id
            )
            .order_by(ProjectProductionOperationParticipant.id.asc())
            .all()
        )

        people = []
        starts = []
        finishes = []

        for person in participants:
            if person.started_at:
                starts.append(person.started_at)
            if person.completed_at:
                finishes.append(person.completed_at)

            people.append({
                "role": person.participation_role,
                "name": person.full_name_snapshot or "",
                "started_at": person.started_at.isoformat() if person.started_at else None,
                "completed_at": person.completed_at.isoformat() if person.completed_at else None,
            })

        duration_seconds = None
        if starts and finishes:
            duration_seconds = max(
                0, int((max(finishes) - min(starts)).total_seconds())
            )
            total_seconds += duration_seconds

        history.append({
            "stage": operation.terminal or "",
            "operation_type": operation.operation_type,
            "result": operation.result,
            "quantity": operation.quantity,
            "accepted_quantity": operation.accepted_quantity,
            "rejected_quantity": operation.rejected_quantity,
            "rework_quantity": operation.rework_quantity,
            "occurred_at": operation.occurred_at.isoformat() if operation.occurred_at else None,
            "started_at": min(starts).isoformat() if starts else None,
            "completed_at": max(finishes).isoformat() if finishes else None,
            "duration_seconds": duration_seconds,
            "participants": people,
        })

    # Buyurtma darajasidagi bosqichlar tarixi.
    # Bu vaqtlar alohida fizik dona uchun aniq vaqt deb talqin qilinmaydi.
    from models import AuditLog
    import json

    route_steps = sorted(
        getattr(job, "route_steps", []) or [],
        key=lambda item: (item.step_order or 0, item.id),
    ) if job else []

    step_ids = [step.id for step in route_steps]
    audit_logs = (
        db.query(AuditLog)
        .filter(
            AuditLog.entity_type == "mes_job_route_step",
            AuditLog.entity_id.in_(step_ids),
        )
        .order_by(AuditLog.created_at.desc())
        .all()
    ) if step_ids else []

    operator_by_step = {}
    for log in audit_logs:
        try:
            details = json.loads(log.details or "{}")
        except (TypeError, ValueError):
            continue
        field = details.get("field")
        if field in ("accepted_at", "started_at", "completed_at"):
            operator_by_step.setdefault((log.entity_id, field), log.username)

    job_route_history = []
    job_route_total_seconds = 0

    for step in route_steps:
        started = step.started_at
        completed = step.completed_at
        duration = (
            max(0, int((completed - started).total_seconds()))
            if started and completed else None
        )
        if duration is not None:
            job_route_total_seconds += duration

        job_route_history.append({
            "stage": step.stage_name or "",
            "order": step.step_order,
            "status": (
                "completed" if completed else
                "in_progress" if started else
                "pending"
            ),
            "accepted_at": step.accepted_at.isoformat() if step.accepted_at else None,
            "accepted_by": operator_by_step.get((step.id, "accepted_at")),
            "started_at": started.isoformat() if started else None,
            "started_by": operator_by_step.get((step.id, "started_at")),
            "completed_at": completed.isoformat() if completed else None,
            "completed_by": operator_by_step.get((step.id, "completed_at")),
            "duration_seconds": duration,
            "required": bool(step.is_required),
        })

    return {
        "serial_number": row.serial_number,
        "unit_index": row.unit_index,
        "status": row.status,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "detail": {
            "code": getattr(line, "part_number", "") or "",
            "name": getattr(line, "part_name", "") or "",
            "unit": getattr(line, "unit", "") or "",
        },
        "job": {
            "number": getattr(job, "job_number", "") or "",
            "customer": getattr(job, "customer_name", "") or "",
            "order_reference": getattr(job, "order_reference", "") or "",
            "status": getattr(job, "status", "") or "",
            "started_at": job.started_at.isoformat() if job and job.started_at else None,
            "completed_at": job.completed_at.isoformat() if job and job.completed_at else None,
        },
        "project": {
            "code": getattr(project, "project_code", "") or "",
            "name": getattr(project, "project_name", "") or "",
            "customer": getattr(project, "customer_name_snapshot", "") or "",
        } if project else None,
        "history": history,
        "job_route_history": job_route_history,
        "job_route_total_seconds": job_route_total_seconds,
        "total_recorded_stage_seconds": total_seconds,
        "duration_note": "Vaqtlar qayd etilgan ishtirokchilar vaqtiga asoslangan; bu alohida dona uchun aniq vaqt bo'lmasligi mumkin.",
    }
