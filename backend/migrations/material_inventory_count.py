"""Additive migration for raw-material inventory count documents.

Rollback strategy: downgrade() is a deliberate no-op. Inventory documents,
count rounds, evidence and audit rows are historical records. New columns and
tables are not dropped, so a rollback cannot erase a count that already happened.
Re-running upgrade() is safe: tables use checkfirst and columns are added only
when missing.
"""


def _column_type(engine, ddl: str) -> str:
    if engine.dialect.name == "postgresql" and ddl == "BOOLEAN_FALSE":
        return "BOOLEAN DEFAULT FALSE"
    if ddl == "BOOLEAN_FALSE":
        return "BOOLEAN DEFAULT 0"
    return ddl


def _ensure_columns(engine, table: str, columns: dict[str, str]) -> None:
    from sqlalchemy import inspect, text

    inspector = inspect(engine)
    if table not in inspector.get_table_names():
        return
    present = {column["name"] for column in inspector.get_columns(table)}
    missing = [(name, _column_type(engine, ddl)) for name, ddl in columns.items() if name not in present]
    if not missing:
        return
    with engine.begin() as connection:
        for name, ddl in missing:
            connection.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))


def upgrade(engine) -> None:
    from sqlalchemy import inspect, text

    from models_material_inventory import (
        MaterialInventory,
        MaterialInventoryAssignment,
        MaterialInventoryAudit,
        MaterialInventoryCountEvent,
        MaterialInventoryEvidence,
        MaterialInventoryLine,
        MaterialInventoryZone,
    )

    for model in (
        MaterialInventory,
        MaterialInventoryLine,
        MaterialInventoryZone,
        MaterialInventoryAssignment,
        MaterialInventoryCountEvent,
        MaterialInventoryEvidence,
        MaterialInventoryAudit,
    ):
        model.__table__.create(bind=engine, checkfirst=True)

    _ensure_columns(engine, "material_inventories", {
        "cancelled_by": "VARCHAR(100)",
        "cancelled_at": "TIMESTAMP",
        "blind_count": "BOOLEAN_FALSE",
        "responsible_username": "VARCHAR(100)",
        "approved_by": "VARCHAR(100)",
        "approved_at": "TIMESTAMP",
    })
    _ensure_columns(engine, "material_inventory_lines", {
        "counted_profile_pieces_json": "TEXT DEFAULT '[]'",
        "location_code": "VARCHAR(120) DEFAULT ''",
        "damaged": "BOOLEAN_FALSE",
    })
    _ensure_columns(engine, "materials", {"barcode": "VARCHAR(120)"})
    inspector = inspect(engine)
    if "materials" in inspector.get_table_names():
        indexes = {index["name"] for index in inspector.get_indexes("materials")}
        if "ix_materials_barcode" not in indexes:
            with engine.begin() as connection:
                connection.execute(text("CREATE INDEX IF NOT EXISTS ix_materials_barcode ON materials (barcode)"))


def downgrade(engine) -> None:
    """Non-destructive. See the module docstring."""
    return None
