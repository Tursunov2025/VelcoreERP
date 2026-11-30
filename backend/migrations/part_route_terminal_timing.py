"""Timing, defect and standard-minute columns for per-detail route steps.

Prepared only. This module is not registered in run_migrations() and must not
be executed until the schema change is explicitly approved.

Existing route rows keep their quantities. New columns receive constants:
run_status pending, defect and rework 0, active time 0. Standard minutes and
timestamps stay null until an operator starts the operation.
"""

from sqlalchemy import inspect, text

MIGRATION_NAME = "2026_11_30_part_route_terminal_timing"

_CHECKS = (
    (
        "ck_part_route_run_status",
        "run_status IN ('pending', 'in_progress', 'paused', 'completed')",
    ),
    ("ck_part_route_defect_nonnegative", "defect_quantity >= 0"),
    ("ck_part_route_rework_nonnegative", "rework_quantity >= 0"),
    ("ck_part_route_active_seconds", "active_seconds >= 0"),
    (
        "ck_part_route_standard_minutes",
        "standard_minutes IS NULL OR standard_minutes >= 0",
    ),
)


def _columns(conn, table: str) -> set[str]:
    return {col["name"] for col in inspect(conn).get_columns(table)}


def _constraint_names(conn, table: str) -> set[str]:
    if conn.engine.dialect.name != "postgresql":
        return set()
    rows = conn.execute(
        text(
            """
            SELECT con.conname
            FROM pg_constraint con
            JOIN pg_class rel ON rel.oid = con.conrelid
            JOIN pg_namespace nsp ON nsp.oid = rel.relnamespace
            WHERE nsp.nspname = 'public' AND rel.relname = :table
            """
        ),
        {"table": table},
    ).fetchall()
    return {row[0] for row in rows}


def upgrade(engine) -> None:
    number = "DOUBLE PRECISION" if engine.dialect.name == "postgresql" else "FLOAT"
    stamp = "TIMESTAMP"
    statements = (
        ("standard_minutes", "INTEGER"),
        ("run_status", "VARCHAR(16) NOT NULL DEFAULT 'pending'"),
        ("started_at", stamp),
        ("paused_at", stamp),
        ("resumed_at", stamp),
        ("finished_at", stamp),
        ("active_seconds", "INTEGER NOT NULL DEFAULT 0"),
        ("defect_quantity", f"{number} NOT NULL DEFAULT 0"),
        ("rework_quantity", f"{number} NOT NULL DEFAULT 0"),
    )
    with engine.begin() as conn:
        present = _columns(conn, "mes_job_part_route_steps")
        for name, declaration in statements:
            if name not in present:
                conn.execute(text(
                    f"ALTER TABLE mes_job_part_route_steps ADD COLUMN {name} {declaration}"
                ))
                present.add(name)
        if engine.dialect.name == "postgresql":
            names = _constraint_names(conn, "mes_job_part_route_steps")
            for name, expression in _CHECKS:
                if name not in names:
                    conn.execute(text(
                        f"ALTER TABLE mes_job_part_route_steps "
                        f"ADD CONSTRAINT {name} CHECK ({expression})"
                    ))


def downgrade(engine) -> None:
    if engine.dialect.name != "postgresql":
        raise RuntimeError("Downgrade is implemented for PostgreSQL only")
    with engine.begin() as conn:
        blocked = conn.execute(text(
            """
            SELECT COUNT(*) FROM mes_job_part_route_steps
            WHERE run_status <> 'pending'
               OR started_at IS NOT NULL
               OR defect_quantity <> 0
               OR rework_quantity <> 0
               OR active_seconds <> 0
               OR standard_minutes IS NOT NULL
            """
        )).scalar()
        if blocked:
            raise RuntimeError("Refusing downgrade while terminal timing data exists")
        for name, _expression in _CHECKS:
            conn.execute(text(f"ALTER TABLE mes_job_part_route_steps DROP CONSTRAINT IF EXISTS {name}"))
        for name in (
            "standard_minutes", "run_status", "started_at", "paused_at", "resumed_at",
            "finished_at", "active_seconds", "defect_quantity", "rework_quantity",
        ):
            conn.execute(text(f"ALTER TABLE mes_job_part_route_steps DROP COLUMN IF EXISTS {name}"))
