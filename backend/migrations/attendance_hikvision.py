"""Idempotent attendance tables. Existing employees and rows are left in place."""

from sqlalchemy import inspect, text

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
    "attendance_agent_tokens",
    "attendance_reviews",
)


def upgrade(engine) -> None:
    from attendance.models import (
        AttendanceAgentReport,
        AttendanceAgentToken,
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
        AttendanceAgentToken,
        AttendanceReview,
    ):
        model.__table__.create(bind=engine, checkfirst=True)

    _ensure_device_columns(engine)
    inspector = inspect(engine)
    present = set(inspector.get_table_names())
    missing = [name for name in TABLES if name not in present]
    if missing:
        raise RuntimeError(f"attendance tables were not created: {', '.join(missing)}")

    _seed(engine)
    print("ATTENDANCE HIKVISION MIGRATION COMPLETED")


def _ensure_device_columns(engine) -> None:
    inspector = inspect(engine)
    if "attendance_devices" not in inspector.get_table_names():
        return
    present = {column["name"] for column in inspector.get_columns("attendance_devices")}
    boolean = "BOOLEAN DEFAULT TRUE" if engine.dialect.name == "postgresql" else "BOOLEAN DEFAULT 1"
    columns = {
        "name": "VARCHAR(120) DEFAULT ''",
        "port": "INTEGER DEFAULT 80",
        "protocol": "VARCHAR(8) DEFAULT 'http'",
        "username_encrypted": "TEXT DEFAULT ''",
        "password_encrypted": "TEXT DEFAULT ''",
        "probe_path": "VARCHAR(160) DEFAULT '/ISAPI/System/deviceInfo'",
        "enabled": boolean,
        "sync_interval_seconds": "INTEGER DEFAULT 60",
        "connection_status": "VARCHAR(64) DEFAULT 'never'",
        "last_contact_at": "TIMESTAMP",
    }
    added = [name for name in columns if name not in present]
    if not added:
        return
    with engine.begin() as conn:
        for name in added:
            conn.execute(text(f"ALTER TABLE attendance_devices ADD COLUMN {name} {columns[name]}"))
        if "name" in added:
            conn.execute(text("UPDATE attendance_devices SET name = 'Kirish' WHERE device_key = 'entry-201' AND (name IS NULL OR name = '')"))
            conn.execute(text("UPDATE attendance_devices SET name = 'Chiqish' WHERE device_key = 'exit-202' AND (name IS NULL OR name = '')"))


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
                        name="Kirish" if role == "entry" else "Chiqish",
                        port=80,
                        protocol="http",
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
