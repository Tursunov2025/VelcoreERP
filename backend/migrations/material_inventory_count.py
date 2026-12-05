"""Additive migration for raw-material inventory count documents."""


def upgrade(engine) -> None:
    # Import models here as well so the mapped tables are registered before create.
    from models_material_inventory import MaterialInventory, MaterialInventoryLine

    MaterialInventory.__table__.create(bind=engine, checkfirst=True)
    MaterialInventoryLine.__table__.create(bind=engine, checkfirst=True)


def downgrade(engine) -> None:
    """Intentionally non-destructive: inventory documents are audit records."""
    return None
