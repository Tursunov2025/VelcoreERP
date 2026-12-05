"""Append-only raw-material inventory count documents (phase 1: count/review)."""

from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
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
    blind_count = Column(Boolean, nullable=False, default=False)
    responsible_username = Column(String(100), nullable=True)
    approved_by = Column(String(100), nullable=True)
    approved_at = Column(DateTime, nullable=True)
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
    counted_profile_pieces_json = Column(Text, nullable=False, default="[]")
    location_code = Column(String(120), nullable=False, default="")
    damaged = Column(Boolean, nullable=False, default=False)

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


class MaterialInventoryZone(Base):
    """Counter assignment for one storage zone inside a single inventory document."""

    __tablename__ = "material_inventory_zones"

    id = Column(Integer, primary_key=True, index=True)
    inventory_id = Column(Integer, ForeignKey("material_inventories.id", ondelete="CASCADE"), nullable=False, index=True)
    location_id = Column(Integer, ForeignKey("mes_warehouse_locations.id"), nullable=True, index=True)
    zone_code = Column(String(120), nullable=False, default="")
    zone_name = Column(String(180), nullable=False, default="")
    assigned_username = Column(String(100), nullable=False, default="")
    created_at = Column(DateTime, nullable=False)


class MaterialInventoryAssignment(Base):
    __tablename__ = "material_inventory_assignments"
    __table_args__ = (
        UniqueConstraint("inventory_id", "username", "role", name="uq_material_inventory_assignment"),
    )

    id = Column(Integer, primary_key=True, index=True)
    inventory_id = Column(Integer, ForeignKey("material_inventories.id", ondelete="CASCADE"), nullable=False, index=True)
    username = Column(String(100), nullable=False, index=True)
    role = Column(String(24), nullable=False, default="COUNTER")
    created_at = Column(DateTime, nullable=False)


class MaterialInventoryCountEvent(Base):
    """Append-only count history. Earlier rounds are never deleted."""

    __tablename__ = "material_inventory_count_events"

    id = Column(Integer, primary_key=True, index=True)
    inventory_id = Column(Integer, ForeignKey("material_inventories.id", ondelete="CASCADE"), nullable=False, index=True)
    line_id = Column(Integer, ForeignKey("material_inventory_lines.id", ondelete="CASCADE"), nullable=False, index=True)
    round_number = Column(Integer, nullable=False, default=1)
    counted_quantity = Column(Float, nullable=False, default=0)
    counted_profile_lots_json = Column(Text, nullable=False, default="[]")
    counted_profile_pieces_json = Column(Text, nullable=False, default="[]")
    reason_code = Column(String(80), nullable=False, default="")
    notes = Column(Text, nullable=False, default="")
    counted_by = Column(String(100), nullable=False)
    counted_at = Column(DateTime, nullable=False)


class MaterialInventoryEvidence(Base):
    __tablename__ = "material_inventory_evidence"

    id = Column(Integer, primary_key=True, index=True)
    inventory_id = Column(Integer, ForeignKey("material_inventories.id", ondelete="CASCADE"), nullable=False, index=True)
    line_id = Column(Integer, ForeignKey("material_inventory_lines.id", ondelete="CASCADE"), nullable=False, index=True)
    file_url = Column(String(500), nullable=False)
    original_name = Column(String(255), nullable=False, default="")
    content_type = Column(String(120), nullable=False, default="")
    damaged = Column(Boolean, nullable=False, default=False)
    notes = Column(Text, nullable=False, default="")
    uploaded_by = Column(String(100), nullable=False)
    uploaded_at = Column(DateTime, nullable=False)


class MaterialInventoryAudit(Base):
    __tablename__ = "material_inventory_audits"

    id = Column(Integer, primary_key=True, index=True)
    inventory_id = Column(Integer, ForeignKey("material_inventories.id", ondelete="CASCADE"), nullable=False, index=True)
    line_id = Column(Integer, ForeignKey("material_inventory_lines.id", ondelete="SET NULL"), nullable=True, index=True)
    action = Column(String(64), nullable=False, index=True)
    username = Column(String(100), nullable=False)
    created_at = Column(DateTime, nullable=False, index=True)
    old_json = Column(Text, nullable=False, default="{}")
    new_json = Column(Text, nullable=False, default="{}")
