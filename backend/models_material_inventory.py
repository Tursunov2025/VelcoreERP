"""Append-only raw-material inventory count documents (phase 1: count/review)."""

from sqlalchemy import Column, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import relationship

from models import Base, Material


class MaterialInventory(Base):
    __tablename__ = "material_inventories"
    __table_args__ = (
        UniqueConstraint("document_number", name="uq_material_inventory_document_number"),
    )

    id = Column(Integer, primary_key=True, index=True)
    document_number = Column(String(40), nullable=False, index=True)
    status = Column(String(24), nullable=False, default="DRAFT", index=True)
    warehouse_name = Column(String(120), nullable=False, default="Xom ashyo ombori")
    notes = Column(Text, nullable=False, default="")
    snapshot_at = Column(DateTime, nullable=False)
    created_by = Column(String(100), nullable=False)
    created_at = Column(DateTime, nullable=False)
    started_by = Column(String(100), nullable=True)
    started_at = Column(DateTime, nullable=True)
    submitted_by = Column(String(100), nullable=True)
    submitted_at = Column(DateTime, nullable=True)
    cancelled_by = Column(String(100), nullable=True)
    cancelled_at = Column(DateTime, nullable=True)
    version = Column(Integer, nullable=False, default=1)

    lines = relationship(
        "MaterialInventoryLine",
        back_populates="inventory",
        cascade="all, delete-orphan",
        order_by="MaterialInventoryLine.id",
    )


class MaterialInventoryLine(Base):
    __tablename__ = "material_inventory_lines"
    __table_args__ = (
        UniqueConstraint("inventory_id", "material_id", name="uq_material_inventory_line_material"),
    )

    id = Column(Integer, primary_key=True, index=True)
    inventory_id = Column(Integer, ForeignKey("material_inventories.id", ondelete="CASCADE"), nullable=False, index=True)
    material_id = Column(Integer, ForeignKey("materials.id"), nullable=False, index=True)

    # Immutable material/master snapshot for this inventory document.
    material_code = Column(String(100), nullable=False, default="")
    material_name = Column(String(255), nullable=False)
    material_type = Column(String(32), nullable=False, default="CONSUMABLE")
    unit = Column(String(24), nullable=False, default="dona")
    system_quantity = Column(Float, nullable=False, default=0.0)
    unit_cost = Column(Float, nullable=False, default=0.0)
    material_updated_at = Column(DateTime, nullable=True)
    last_movement_id = Column(Integer, nullable=False, default=0)

    # Profile lot/piece snapshots are retained so a later posting phase can
    # reconcile physical bars and offcuts without guessing from aggregate metres.
    snapshot_profile_lots_json = Column(Text, nullable=False, default="[]")
    snapshot_profile_pieces_json = Column(Text, nullable=False, default="[]")
    counted_profile_lots_json = Column(Text, nullable=False, default="[]")

    counted_quantity = Column(Float, nullable=True)
    reason_code = Column(String(80), nullable=False, default="")
    notes = Column(Text, nullable=False, default="")
    version = Column(Integer, nullable=False, default=1)
    counted_by = Column(String(100), nullable=True)
    counted_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False)
    updated_at = Column(DateTime, nullable=False)

    inventory = relationship("MaterialInventory", back_populates="lines")
    material = relationship(Material)
