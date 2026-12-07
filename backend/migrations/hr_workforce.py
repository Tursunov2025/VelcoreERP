"""Additive HR tables. Existing attendance events and MES brigades stay in place."""

from sqlalchemy import inspect, text

MIGRATION_NAME = "2026_12_07_hr_workforce"


def upgrade(engine) -> None:
    from hr.models import (
        HrAssignment,
        HrAttendanceCorrection,
        HrAudit,
        HrDayMark,
        HrDepartment,
        HrDeviceIdentity,
        HrEmployee,
        HrKpiDefinition,
        HrKpiSnapshot,
        HrPendingProfile,
        HrPendingSighting,
        HrPosition,
    )

    for model in (
        HrDepartment,
        HrPosition,
        HrEmployee,
        HrDeviceIdentity,
        HrPendingProfile,
        HrPendingSighting,
        HrAssignment,
        HrDayMark,
        HrAttendanceCorrection,
        HrKpiDefinition,
        HrKpiSnapshot,
        HrAudit,
    ):
        model.__table__.create(bind=engine, checkfirst=True)
    _ensure_shift_columns(engine)
    print("HR WORKFORCE MIGRATION COMPLETED")


def downgrade(engine) -> None:
    """Historical HR rows are not dropped automatically."""
    return None


def _ensure_shift_columns(engine) -> None:
    inspector = inspect(engine)
    if "attendance_shift_rules" not in inspector.get_table_names():
        return
    present = {column["name"] for column in inspector.get_columns("attendance_shift_rules")}
    boolean_false = "BOOLEAN DEFAULT FALSE" if engine.dialect.name == "postgresql" else "BOOLEAN DEFAULT 0"
    columns = {
        "break_minutes": "INTEGER DEFAULT 0",
        "grace_minutes": "INTEGER DEFAULT 0",
        "early_leave_grace_minutes": "INTEGER DEFAULT 0",
        "night_shift": boolean_false,
        "weekdays": "VARCHAR(32) DEFAULT '1,2,3,4,5'",
    }
    for name, ddl in columns.items():
        if name in present:
            continue
        with engine.begin() as connection:
            connection.execute(text(f"ALTER TABLE attendance_shift_rules ADD COLUMN {name} {ddl}"))
