"""Integration checks for the first, non-posting inventory count phase."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

TEST_DB = tempfile.NamedTemporaryFile(suffix=".db", delete=False).name
os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB.replace(chr(92), '/')}"
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-material-inventory-count")

BACKEND = Path(__file__).resolve().parent
sys.path.insert(0, str(BACKEND))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.exc import IntegrityError  # noqa: E402
from database import Base, SessionLocal, engine, run_migrations  # noqa: E402
from main import app  # noqa: E402
from auth.security import hash_password  # noqa: E402
from models import (  # noqa: E402
    Material,
    MaterialStockLengthLot,
    MaterialStockMovement,
    MaterialStockPiece,
    User,
    UserPermission,
)
from models_material_inventory import MaterialInventoryLine  # noqa: E402


def _setup():
    Base.metadata.create_all(bind=engine)
    run_migrations()
    db = SessionLocal()
    if db.query(User).filter(User.username == "admin").first():
        return db

    db.add(
        User(
            username="admin",
            password_hash=hash_password("1234"),
            role="admin",
            department="Admin",
            is_active=True,
        )
    )

    db.add_all([
        Material(
            code="TEST-MAT-COUNT-001",
            name="Inventory Count Test Consumable",
            unit="kg",
            quantity=25,
            min_quantity=0,
            unit_cost=100,
            material_type="CONSUMABLE",
            purchase_unit="kg",
            is_active=True,
        ),
        Material(
            code="TEST-MAT-COUNT-002",
            name="Inventory Count Test Profile",
            unit="m",
            quantity=6,
            min_quantity=0,
            unit_cost=5000,
            material_type="PROFILE",
            purchase_unit="m",
            is_active=True,
        ),
    ])

    db.commit()
    return db


def _token(client: TestClient) -> str:
    response = client.post("/auth/login", json={"username": "admin", "password": "1234"})
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def test_inventory_count_does_not_change_stock_and_submits_to_review():
    db = _setup()
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {_token(client)}"}

    materials_before = {
        item.id: float(item.quantity or 0)
        for item in db.query(Material).filter(Material.is_active.is_(True)).all()
    }
    assert materials_before

    created = client.post(
        "/materials/inventories",
        headers=headers,
        json={"warehouse_name": "Xom ashyo ombori", "notes": "Phase 1 integration test"},
    )
    assert created.status_code == 201, created.text
    inventory = created.json()
    assert inventory["status"] == "DRAFT"
    assert inventory["summary"]["material_count"] == len(materials_before)

    started = client.post(f"/materials/inventories/{inventory['id']}/start", headers=headers)
    assert started.status_code == 200, started.text
    assert started.json()["status"] == "COUNTING"

    detail = client.get(f"/materials/inventories/{inventory['id']}", headers=headers)
    assert detail.status_code == 200, detail.text
    lines = detail.json()["lines"]
    for line in lines:
        body = {
            "expected_version": line["version"],
            "reason_code": "MEASUREMENT_ERROR",
            "notes": "Test count",
        }
        if line["material_type"] == "PROFILE":
            # Preserve the captured physical length distribution in this test.
            body["counted_profile_lots"] = [
                {
                    "length_m": row["length_m"],
                    "piece_count": row["pieces_on_hand"],
                    "warehouse_name": row["warehouse_name"],
                    "location_code": row["location_code"],
                    "lot_number": row["lot_number"],
                }
                for row in line["profile_lot_snapshot"]
                if row["pieces_on_hand"] > 0
            ]
            # Legacy profile stock may have quantity without length lots. The
            # count screen must capture it explicitly rather than invent lots.
            if not body["counted_profile_lots"] and line["system_quantity"] > 0:
                # Keep this test focused on safe count persistence; count the
                # known base quantity as one measured physical length row.
                body["counted_profile_lots"] = [{
                    "length_m": line["system_quantity"],
                    "piece_count": 1,
                    "warehouse_name": "Legacy aggregate",
                    "location_code": "Unassigned",
                }]
        else:
            body["counted_quantity"] = line["system_quantity"]

        saved = client.put(
            f"/materials/inventories/{inventory['id']}/lines/{line['id']}",
            headers=headers,
            json=body,
        )
        assert saved.status_code == 200, saved.text

    submitted = client.post(f"/materials/inventories/{inventory['id']}/submit", headers=headers)
    assert submitted.status_code == 200, submitted.text
    assert submitted.json()["status"] == "REVIEW"
    assert submitted.json()["summary"]["remaining_count"] == 0

    # The whole point of phase 1: counting/review must not mutate canonical stock.
    db.expire_all()
    materials_after = {
        item.id: float(item.quantity or 0)
        for item in db.query(Material).filter(Material.is_active.is_(True)).all()
    }
    assert materials_after == materials_before

    db.close()
    print("Material inventory count phase 1: ALL TESTS PASSED")


def _login(client: TestClient, username: str, password: str = "1234") -> dict:
    response = client.post("/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _error_code(response) -> str:
    detail = response.json().get("detail")
    if isinstance(detail, dict):
        return detail.get("code") or ""
    return ""


def _stock_fingerprint(db):
    db.expire_all()
    materials = {
        item.id: (float(item.quantity or 0), float(item.unit_cost or 0))
        for item in db.query(Material).all()
    }
    lots = [
        (row.id, row.material_id, float(row.length_m), int(row.pieces_on_hand), float(row.total_meters))
        for row in db.query(MaterialStockLengthLot).order_by(MaterialStockLengthLot.id).all()
    ]
    pieces = [
        (row.id, row.material_id, float(row.current_length_m), row.status)
        for row in db.query(MaterialStockPiece).order_by(MaterialStockPiece.id).all()
    ]
    movements = db.query(MaterialStockMovement).count()
    return materials, lots, pieces, movements


def test_inventory_rules_permissions_and_unchanged_stock():
    db = _setup()
    profile = db.query(Material).filter(Material.code == "TEST-MAT-COUNT-002").one()
    profile.quantity = 60
    db.add(Material(
        code="TEST-MAT-COUNT-OFF",
        name="Inactive material",
        unit="dona",
        quantity=9,
        unit_cost=1,
        material_type="CONSUMABLE",
        purchase_unit="dona",
        is_active=False,
    ))
    db.add(MaterialStockLengthLot(
        material_id=profile.id,
        length_m=6,
        pieces_on_hand=10,
        pieces_reserved=0,
        total_meters=60,
        pieces_received=10,
        meters_received=60,
        status="ACTIVE",
        warehouse_name="Xom ashyo ombori",
        location_code="A-1",
        lot_number="LOT-6",
        created_by="admin",
    ))
    db.add(MaterialStockLengthLot(
        material_id=profile.id,
        length_m=3,
        pieces_on_hand=4,
        pieces_reserved=0,
        total_meters=12,
        pieces_received=4,
        meters_received=12,
        status="ACTIVE",
        warehouse_name="Xom ashyo ombori",
        location_code="B-2",
        lot_number="LOT-3",
        created_by="admin",
    ))
    db.add(MaterialStockPiece(
        material_id=profile.id,
        original_length_m=6,
        current_length_m=6,
        status="AVAILABLE",
        warehouse_name="Xom ashyo ombori",
        location_code="A-1",
        lot_number="LOT-6",
        created_by="admin",
    ))
    viewer = User(username="viewer", password_hash=hash_password("1234"), role="operator", department="Kesish", is_active=True)
    blocked = User(username="blocked", password_hash=hash_password("1234"), role="operator", department="Kesish", is_active=True)
    db.add_all([viewer, blocked])
    db.flush()
    db.add(UserPermission(user_id=viewer.id, module="materials_view", enabled=True))
    db.add(UserPermission(user_id=viewer.id, module="materials_edit", enabled=False))
    db.commit()
    before = _stock_fingerprint(db)

    client = TestClient(app)
    admin = _login(client, "admin")
    view = _login(client, "viewer")
    denied = _login(client, "blocked")

    forbidden = client.get("/materials/inventories", headers=denied)
    assert forbidden.status_code == 403, forbidden.text
    view_only = client.post("/materials/inventories", headers=view, json={"warehouse_name": "Xom ashyo ombori"})
    assert view_only.status_code == 403, view_only.text
    assert client.get("/materials/inventories", headers=view).status_code == 200

    created = client.post(
        "/materials/inventories",
        headers=admin,
        json={"warehouse_name": "Asosiy ombor", "notes": "Sanash"},
    )
    assert created.status_code == 201, created.text
    inventory = created.json()
    codes = [line["material_code"] for line in inventory["lines"]]
    assert codes.count("TEST-MAT-COUNT-001") == 1
    assert codes.count("TEST-MAT-COUNT-002") == 1
    assert "TEST-MAT-COUNT-OFF" not in codes
    assert len(codes) == len(set(codes))
    profile_line = next(line for line in inventory["lines"] if line["material_type"] == "PROFILE")
    assert len(profile_line["profile_lot_snapshot"]) == 2
    assert profile_line["profile_piece_snapshot"]
    assert profile_line["counted_profile_lots"] == []

    listed = client.get("/materials/inventories", headers=admin, params={"q": "Asosiy"})
    assert listed.status_code == 200
    assert any(row["document_number"] == inventory["document_number"] for row in listed.json()["inventories"])
    assert listed.json()["inventories"][0]["summary"]["material_count"] == len(codes)

    started = client.post(f"/materials/inventories/{inventory['id']}/start", headers=admin)
    assert started.status_code == 200, started.text
    early = client.post(f"/materials/inventories/{inventory['id']}/submit", headers=admin)
    assert early.status_code == 409
    assert _error_code(early) == "inventory_incomplete"

    consumable = next(line for line in started.json()["lines"] if line["material_type"] != "PROFILE")
    negative = client.put(
        f"/materials/inventories/{inventory['id']}/lines/{consumable['id']}",
        headers=admin,
        json={"expected_version": consumable["version"], "counted_quantity": -1},
    )
    assert negative.status_code == 400
    assert _error_code(negative) == "inventory_count_negative"

    saved = client.put(
        f"/materials/inventories/{inventory['id']}/lines/{consumable['id']}",
        headers=admin,
        json={"expected_version": consumable["version"], "counted_quantity": 20, "reason_code": "LOSS", "notes": "Kam"},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["difference"] == -5
    assert saved.json()["difference_value"] == -500
    assert saved.json()["counted_by"] == "admin"
    conflict = client.put(
        f"/materials/inventories/{inventory['id']}/lines/{consumable['id']}",
        headers=admin,
        json={"expected_version": consumable["version"], "counted_quantity": 25},
    )
    assert conflict.status_code == 409
    assert _error_code(conflict) == "inventory_line_version_conflict"

    bad_meter = client.put(
        f"/materials/inventories/{inventory['id']}/lines/{profile_line['id']}",
        headers=admin,
        json={
            "expected_version": profile_line["version"],
            "counted_quantity": 999,
            "counted_profile_lots": [
                {"length_m": 6, "piece_count": 10, "warehouse_name": "Xom ashyo ombori", "location_code": "A-1", "lot_number": "LOT-6"},
            ],
        },
    )
    assert bad_meter.status_code == 400
    assert _error_code(bad_meter) == "inventory_profile_meter_mismatch"
    duplicate_rows = client.put(
        f"/materials/inventories/{inventory['id']}/lines/{profile_line['id']}",
        headers=admin,
        json={
            "expected_version": profile_line["version"],
            "counted_profile_lots": [
                {"length_m": 6, "piece_count": 10, "location_code": "A-1", "lot_number": "LOT-6"},
                {"length_m": 6, "piece_count": 1, "location_code": "A-1", "lot_number": "LOT-6"},
            ],
        },
    )
    assert duplicate_rows.status_code == 400
    assert _error_code(duplicate_rows) == "inventory_profile_count_duplicate"
    invalid_piece = client.put(
        f"/materials/inventories/{inventory['id']}/lines/{profile_line['id']}",
        headers=admin,
        json={
            "expected_version": profile_line["version"],
            "counted_profile_lots": [{"length_m": 0, "piece_count": 1}],
        },
    )
    assert invalid_piece.status_code == 422

    counted_profile = client.put(
        f"/materials/inventories/{inventory['id']}/lines/{profile_line['id']}",
        headers=admin,
        json={
            "expected_version": profile_line["version"],
            "counted_quantity": 72,
            "counted_profile_lots": [
                {"length_m": 6, "piece_count": 10, "warehouse_name": "Xom ashyo ombori", "location_code": "A-1", "lot_number": "LOT-6", "notes": "Asosiy"},
                {"length_m": 3, "piece_count": 4, "warehouse_name": "Xom ashyo ombori", "location_code": "B-2", "lot_number": "LOT-3", "notes": "Qisqa"},
            ],
        },
    )
    assert counted_profile.status_code == 200, counted_profile.text
    assert counted_profile.json()["counted_quantity"] == 72
    assert counted_profile.json()["difference"] == 12
    assert counted_profile.json()["difference_value"] == 60000
    assert sum(row["total_meters"] for row in counted_profile.json()["counted_profile_lots"]) == 72

    submitted = client.post(f"/materials/inventories/{inventory['id']}/submit", headers=admin)
    assert submitted.status_code == 200, submitted.text
    assert submitted.json()["status"] == "REVIEW"
    assert submitted.json()["submitted_by"] == "admin"
    again = client.post(f"/materials/inventories/{inventory['id']}/submit", headers=admin)
    assert again.status_code == 409
    assert _error_code(again) == "inventory_state_conflict"
    assert _stock_fingerprint(db) == before

    stale_doc = client.post("/materials/inventories", headers=admin, json={"warehouse_name": "Asosiy ombor"})
    assert stale_doc.status_code == 201, stale_doc.text
    stale = stale_doc.json()
    client.post(f"/materials/inventories/{stale['id']}/start", headers=admin)
    detail = client.get(f"/materials/inventories/{stale['id']}", headers=admin).json()
    for line in detail["lines"]:
        body = {"expected_version": line["version"], "reason_code": "OTHER"}
        if line["material_type"] == "PROFILE":
            body["counted_profile_lots"] = [
                {"length_m": 6, "piece_count": 10, "location_code": "A-1", "lot_number": "LOT-6"},
            ]
        else:
            body["counted_quantity"] = line["system_quantity"]
        assert client.put(
            f"/materials/inventories/{stale['id']}/lines/{line['id']}",
            headers=admin,
            json=body,
        ).status_code == 200
    consumable_row = db.query(Material).filter(Material.code == "TEST-MAT-COUNT-001").one()
    consumable_row.quantity = 30
    db.add(MaterialStockMovement(
        material_id=consumable_row.id,
        movement_type="adjustment",
        quantity=5,
        balance_after=30,
        created_by="admin",
        notes="manual movement outside inventory",
    ))
    db.commit()
    blocked_submit = client.post(f"/materials/inventories/{stale['id']}/submit", headers=admin)
    assert blocked_submit.status_code == 409
    assert _error_code(blocked_submit) == "inventory_snapshot_stale"
    db.expire_all()
    assert db.query(MaterialStockMovement).count() == 1
    assert float(db.query(Material).filter(Material.code == "TEST-MAT-COUNT-001").one().quantity) == 30
    assert [(row.length_m, row.pieces_on_hand) for row in db.query(MaterialStockLengthLot).order_by(MaterialStockLengthLot.id)] == [(6, 10), (3, 4)]
    assert db.query(MaterialStockPiece).count() == 1

    draft = client.post("/materials/inventories", headers=admin, json={"warehouse_name": "Bekor ombor"})
    draft_id = draft.json()["id"]
    cancelled = client.post(f"/materials/inventories/{draft_id}/cancel", headers=admin)
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "CANCELLED"
    assert cancelled.json()["cancelled_by"] == "admin"
    assert cancelled.json()["cancelled_at"]
    assert client.post(f"/materials/inventories/{draft_id}/start", headers=admin).status_code == 409

    counting = client.post("/materials/inventories", headers=admin, json={"warehouse_name": "Bekor ombor 2"})
    counting_id = counting.json()["id"]
    client.post(f"/materials/inventories/{counting_id}/start", headers=admin)
    cancelled_counting = client.post(f"/materials/inventories/{counting_id}/cancel", headers=admin)
    assert cancelled_counting.json()["status"] == "CANCELLED"
    line_id = cancelled_counting.json()["lines"][0]["id"]
    assert client.put(
        f"/materials/inventories/{counting_id}/lines/{line_id}",
        headers=admin,
        json={"expected_version": 1, "counted_quantity": 1},
    ).status_code == 409

    first_line = db.query(MaterialInventoryLine).filter(MaterialInventoryLine.inventory_id == inventory["id"]).first()
    db.add(MaterialInventoryLine(
        inventory_id=first_line.inventory_id,
        material_id=first_line.material_id,
        material_code=first_line.material_code,
        material_name=first_line.material_name,
        material_type=first_line.material_type,
        unit=first_line.unit,
        system_quantity=first_line.system_quantity,
        unit_cost=first_line.unit_cost,
        created_at=first_line.created_at,
        updated_at=first_line.updated_at,
    ))
    try:
        db.flush()
        raise AssertionError("duplicate material line was accepted")
    except IntegrityError:
        db.rollback()

    db.close()
    print("Material inventory count rules: ALL TESTS PASSED")


if __name__ == "__main__":
    test_inventory_count_does_not_change_stock_and_submits_to_review()
    test_inventory_rules_permissions_and_unchanged_stock()
    print("Material inventory count: ALL TESTS PASSED")
