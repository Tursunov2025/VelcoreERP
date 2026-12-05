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
from database import Base, SessionLocal, engine, run_migrations  # noqa: E402
from main import app  # noqa: E402
from auth.security import hash_password  # noqa: E402
from models import Material, User  # noqa: E402


def _setup():
    Base.metadata.create_all(bind=engine)
    run_migrations()
    db = SessionLocal()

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


if __name__ == "__main__":
    test_inventory_count_does_not_change_stock_and_submits_to_review()
