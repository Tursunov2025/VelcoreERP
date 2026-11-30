"""Idempotent attendance tables. Existing employees and rows are left in place."""

from sqlalchemy import inspect

MIGRATION_NAME = "2026_11_30_attendance_hikvision"

TABLES = (
    "attendance_devices",
    "attendance_employee_links",
    "attendance_profiles",
    "attendance_cards",
    "attendance_events",
    "attendance_photos",
    "attendance_shift_rules",
    "attendance_agent_reports",
    "attendance_reviews",
)


def upgrade(engine) -> None:
    from attendance.models import (
        AttendanceAgentReport,
        AttendanceCard,
        AttendanceDevice,
        AttendanceEmployeeLink,
        AttendanceEvent,
        AttendancePhoto,
        AttendanceProfile,
        AttendanceReview,
        AttendanceShiftRule,
    )

    for model in (
        AttendanceDevice,
        AttendanceEmployeeLink,
        AttendanceProfile,
        AttendanceCard,
        AttendanceEvent,
        AttendancePhoto,
        AttendanceShiftRule,
        AttendanceAgentReport,
        AttendanceReview,
    ):
        model.__table__.create(bind=engine, checkfirst=True)

    inspector = inspect(engine)
    present = set(inspector.get_table_names())
    missing = [name for name in TABLES if name not in present]
    if missing:
        raise RuntimeError(f"attendance tables were not created: {', '.join(missing)}")

    _seed(engine)
    print("ATTENDANCE HIKVISION MIGRATION COMPLETED")


def _seed(engine) -> None:
    from sqlalchemy.orm import Session

    from attendance.devices import ENTRY_DEVICE_ID, ENTRY_HOST, EXIT_DEVICE_ID, EXIT_HOST
    from attendance.models import AttendanceDevice, AttendanceShiftRule

    with Session(engine) as db:
        seeds = (
            (ENTRY_DEVICE_ID, ENTRY_HOST, "entry", "unverified_get_only"),
            (EXIT_DEVICE_ID, EXIT_HOST, "exit", "existing_integration"),
        )
        for device_key, ip, role, auth_state in seeds:
            row = db.query(AttendanceDevice).filter(AttendanceDevice.device_key == device_key).one_or_none()
            if row is None:
                db.add(
                    AttendanceDevice(
                        device_key=device_key,
                        ip=ip,
                        role=role,
                        model="DS-K1T341AMF",
                        firmware="V3.2.30",
                        auth_state=auth_state,
                        last_status="never",
                    )
                )
        if db.query(AttendanceShiftRule).count() == 0:
            db.add(
                AttendanceShiftRule(
                    name="Kunduzgi",
                    start_hhmm="09:00",
                    end_hhmm="18:00",
                    timezone="Asia/Tashkent",
                    active=True,
                )
            )
        db.commit()
