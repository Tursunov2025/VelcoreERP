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
    _ensure_hr_columns(engine)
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


def _ensure_hr_columns(engine) -> None:
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    additions = {
        "hr_departments": {"responsible_name": "VARCHAR(120) DEFAULT ''"},
        "hr_positions": {"description": "VARCHAR(400) DEFAULT ''"},
        "mes_terminal_brigades": {
            "hr_department_id": "INTEGER",
            "shift_rule_id": "INTEGER",
        },
    }
    for table, columns in additions.items():
        if table not in tables:
            continue
        present = {column["name"] for column in inspector.get_columns(table)}
        for name, ddl in columns.items():
            if name in present:
                continue
            with engine.begin() as connection:
                connection.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))
    for name, table, column in (
        ("ix_hr_employees_department_id", "hr_employees", "department_id"),
        ("ix_hr_employees_position_id", "hr_employees", "position_id"),
        ("ix_hr_employees_shift_rule_id", "hr_employees", "shift_rule_id"),
    ):
        if table not in tables:
            continue
        existing = {index["name"] for index in inspector.get_indexes(table)}
        if name in existing:
            continue
        with engine.begin() as connection:
            connection.execute(text(f"CREATE INDEX IF NOT EXISTS {name} ON {table} ({column})"))
