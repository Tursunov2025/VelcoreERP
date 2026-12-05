"""Additive migration for raw-material inventory count documents."""


def upgrade(engine) -> None:
    # Import models here as well so the mapped tables are registered before create.
    from sqlalchemy import inspect, text

    from models_material_inventory import MaterialInventory, MaterialInventoryLine

    MaterialInventory.__table__.create(bind=engine, checkfirst=True)
    MaterialInventoryLine.__table__.create(bind=engine, checkfirst=True)
    inspector = inspect(engine)
    if "material_inventories" not in inspector.get_table_names():
        return
    present = {column["name"] for column in inspector.get_columns("material_inventories")}
    statements = []
    if "cancelled_by" not in present:
        statements.append("ALTER TABLE material_inventories ADD COLUMN cancelled_by VARCHAR(100)")
    if "cancelled_at" not in present:
        statements.append("ALTER TABLE material_inventories ADD COLUMN cancelled_at DATETIME")
    if statements:
        with engine.begin() as connection:
            for statement in statements:
                connection.execute(text(statement))


def downgrade(engine) -> None:
    """Intentionally non-destructive: inventory documents are audit records."""
    return None
