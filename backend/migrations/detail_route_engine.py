"""Additive detail-route and assembly-gate tables.

SQLite and PostgreSQL both receive the tables through SQLAlchemy metadata.
Existing mes_job_route_steps rows are not altered.
"""

from sqlalchemy import inspect


MIGRATION_NAME = "2026_11_26_detail_route_engine"


def upgrade(engine) -> None:
    from models import (
        AssemblyGateAudit,
        AssemblyGatePolicy,
        AssemblyGateTransfer,
        MesJobPartRouteDependency,
        MesJobPartRouteStep,
    )

    MesJobPartRouteStep.__table__.create(bind=engine, checkfirst=True)
    MesJobPartRouteDependency.__table__.create(bind=engine, checkfirst=True)
    AssemblyGatePolicy.__table__.create(bind=engine, checkfirst=True)
    AssemblyGateAudit.__table__.create(bind=engine, checkfirst=True)
    AssemblyGateTransfer.__table__.create(bind=engine, checkfirst=True)

    inspector = inspect(engine)
    required = {
        "mes_job_part_route_steps",
        "mes_job_part_route_dependencies",
        "assembly_gate_policies",
        "assembly_gate_audits",
        "assembly_gate_transfers",
    }
    missing = required - set(inspector.get_table_names())
    if missing:
        raise RuntimeError(
            "Detail route engine migration incomplete: " + ", ".join(sorted(missing))
        )
