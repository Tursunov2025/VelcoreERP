"""Atomic cloud print queue for individual detail QR labels."""

from datetime import datetime

from sqlalchemy import update
from sqlalchemy.orm import Session, joinedload

from models import (
    DetailPrintJob,
    MesDetailQR,
    MesProductionJob,
    MesJobRouteStep,
)


def get_detail_print_job(db: Session, job_id: int):
    return (
        db.query(DetailPrintJob)
        .options(joinedload(DetailPrintJob.detail_qr))
        .filter(DetailPrintJob.id == job_id)
        .first()
    )


def claim_detail_print_job(db: Session, printer_name: str):
    """Atomically claim one pending job for this printer."""
    printer_name = (printer_name or "").strip()
    if not printer_name:
        raise ValueError("printer_name is required")

    for _ in range(10):
        candidate = (
            db.query(DetailPrintJob.id)
            .join(
                MesDetailQR,
                DetailPrintJob.detail_qr_id == MesDetailQR.id,
            )
            .join(
                MesProductionJob,
                MesDetailQR.job_id == MesProductionJob.id,
            )
            .filter(
                DetailPrintJob.status == "pending",
                DetailPrintJob.printer_name == printer_name,
                db.query(MesJobRouteStep.id)
                .filter(
                    MesJobRouteStep.job_id == MesProductionJob.id,
                    MesJobRouteStep.stage_id == MesDetailQR.first_stage_id,
                    MesJobRouteStep.completed_at.isnot(None),
                )
                .exists(),
            )
            .order_by(
                DetailPrintJob.created_at.asc(),
                DetailPrintJob.id.asc(),
            )
            .first()
        )
        if not candidate:
            return None

        now = datetime.utcnow()
        result = db.execute(
            update(DetailPrintJob)
            .where(
                DetailPrintJob.id == candidate[0],
                DetailPrintJob.status == "pending",
                DetailPrintJob.printer_name == printer_name,
            )
            .values(
                status="printing",
                started_at=now,
                attempts=DetailPrintJob.attempts + 1,
                error_message="",
            )
            .execution_options(synchronize_session=False)
        )

        if result.rowcount == 1:
            db.flush()
            return get_detail_print_job(db, candidate[0])

    return None


def complete_detail_print_job(db: Session, job_id: int):
    job = get_detail_print_job(db, job_id)
    if not job:
        raise ValueError("Detail print job not found")
    if job.status != "printing":
        raise ValueError(f"Job cannot complete (status: {job.status})")

    job.status = "completed"
    job.printed_at = datetime.utcnow()
    job.error_message = ""
    return job


def fail_detail_print_job(db: Session, job_id: int, error_message: str):
    job = get_detail_print_job(db, job_id)
    if not job:
        raise ValueError("Detail print job not found")
    if job.status != "printing":
        raise ValueError(f"Job cannot fail (status: {job.status})")

    job.status = "failed"
    job.error_message = (error_message or "Print failed")[:2000]
    return job


def retry_detail_print_job(db: Session, job_id: int):
    job = get_detail_print_job(db, job_id)
    if not job:
        raise ValueError("Detail print job not found")
    if job.status != "failed":
        raise ValueError("Only failed detail print jobs can be retried")

    job.status = "pending"
    job.started_at = None
    job.printed_at = None
    job.error_message = ""
    return job


def serialize_detail_print_job(job: DetailPrintJob):
    qr = job.detail_qr
    return {
        "id": job.id,
        "detail_qr_id": job.detail_qr_id,
        "printer_name": job.printer_name,
        "status": job.status,
        "attempts": job.attempts,
        "serial_number": qr.serial_number if qr else "",
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "printed_at": job.printed_at.isoformat() if job.printed_at else None,
        "error_message": job.error_message or "",
    }
