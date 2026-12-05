"""Integration checks for the first, non-posting inventory count phase."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

os.environ.pop("AZMUS_ENV_FILE", None)
TEST_DB = tempfile.NamedTemporaryFile(suffix=".db", delete=False).name
os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB.replace(chr(92), '/')}"
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-material-inventory-count")
_TEST_URL = os.environ["DATABASE_URL"].lower()
if (
    "azmus_erp" in _TEST_URL
    or _TEST_URL.startswith("postgres")
    or "velcore.uz" in _TEST_URL
    or not _TEST_URL.startswith("sqlite")
    or "temp" not in _TEST_URL.replace("\\", "/")
):
    raise SystemExit("Refusing inventory tests on a non-temporary SQLite database")

BACKEND = Path(__file__).resolve().parent
sys.path.insert(0, str(BACKEND))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.exc import IntegrityError  # noqa: E402
from database import Base, SessionLocal, engine, run_migrations  # noqa: E402

_ENGINE_URL = str(engine.url).lower()
if "azmus_erp" in _ENGINE_URL or _ENGINE_URL.startswith("postgres") or "velcore" in _ENGINE_URL or not _ENGINE_URL.startswith("sqlite"):
    raise SystemExit("Refusing inventory tests because the engine is not temporary SQLite")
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
            "reason_code": "SURPLUS",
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


def test_professional_inventory_keeps_stock_unchanged():
    from migrations.material_inventory_count import upgrade as upgrade_inventory

    db = _setup()
    upgrade_inventory(engine)
    upgrade_inventory(engine)
    before = _stock_fingerprint(db)
    consumable = db.query(Material).filter(Material.code == "TEST-MAT-COUNT-001").one()
    consumable.barcode = "INV-BC-100"
    if not db.query(User).filter(User.username == "inv-counter").first():
        counter = User(
            username="inv-counter",
            password_hash=hash_password("1234"),
            role="operator",
            department="Sex",
            is_active=True,
        )
        db.add(counter)
        db.flush()
        db.add_all([
            UserPermission(user_id=counter.id, module="materials_view", enabled=True),
            UserPermission(user_id=counter.id, module="materials_edit", enabled=True),
        ])
    db.commit()
    before = _stock_fingerprint(db)

    client = TestClient(app)
    admin = {"Authorization": f"Bearer {_token(client)}"}
    counter_login = client.post("/auth/login", json={"username": "inv-counter", "password": "1234"})
    assert counter_login.status_code == 200, counter_login.text
    counter_headers = {"Authorization": f"Bearer {counter_login.json()['access_token']}"}

    created = client.post("/materials/inventories", headers=admin, json={
        "warehouse_name": "Asosiy ombor",
        "blind_count": False,
        "responsible_username": "admin",
        "counters": ["inv-counter"],
        "zones": [{"zone_code": "A-1", "zone_name": "A zona", "assigned_username": "inv-counter"}],
    })
    assert created.status_code == 201, created.text
    inventory = created.json()
    assert inventory["blind_count"] is False
    assert any(item["username"] == "inv-counter" for item in inventory["assignments"])
    started = client.post(f"/materials/inventories/{inventory['id']}/start", headers=admin)
    assert started.status_code == 200, started.text
    detail = client.get(f"/materials/inventories/{inventory['id']}", headers=admin).json()
    profile = next(line for line in detail["lines"] if line["material_type"] == "PROFILE")
    plain = next(line for line in detail["lines"] if line["material_code"] == "TEST-MAT-COUNT-001")
    stored = db.query(MaterialInventoryLine).filter(MaterialInventoryLine.id == plain["id"]).one()
    stored.location_code = "B-9"
    db.commit()

    denied = client.put(
        f"/materials/inventories/{inventory['id']}/lines/{plain['id']}",
        headers=counter_headers,
        json={"expected_version": plain["version"], "counted_quantity": 1, "reason_code": "SHORTAGE"},
    )
    assert denied.status_code == 403, denied.text
    assert _error_code(denied) == "inventory_zone_forbidden"

    pieces = client.put(
        f"/materials/inventories/{inventory['id']}/lines/{profile['id']}",
        headers=admin,
        json={
            "expected_version": profile["version"],
            "reason_code": "MEASUREMENT_ERROR",
            "counted_profile_pieces": [
                {"piece_id": 501, "length_m": 6, "found": True, "location_code": "A-1", "lot_number": "LOT-6", "status": "AVAILABLE"},
                {"piece_id": 502, "length_m": 3, "found": True, "location_code": "B-2", "lot_number": "LOT-3", "status": "AVAILABLE"},
            ],
        },
    )
    assert pieces.status_code == 200, pieces.text
    assert pieces.json()["counted_quantity"] == 9
    doubled = client.put(
        f"/materials/inventories/{inventory['id']}/lines/{profile['id']}",
        headers=admin,
        json={
            "expected_version": pieces.json()["version"],
            "counted_profile_pieces": [{"piece_id": 501, "length_m": 6, "found": True}],
            "counted_profile_lots": [{"length_m": 6, "piece_count": 1}],
        },
    )
    assert doubled.status_code == 400
    assert _error_code(doubled) == "inventory_profile_double_count"
    lots = client.put(
        f"/materials/inventories/{inventory['id']}/lines/{profile['id']}",
        headers=admin,
        json={
            "expected_version": pieces.json()["version"],
            "reason_code": "SURPLUS",
            "counted_quantity": 72,
            "counted_profile_lots": [
                {"length_m": 6, "piece_count": 10, "location_code": "A-1", "lot_number": "LOT-6"},
                {"length_m": 3, "piece_count": 4, "location_code": "B-2", "lot_number": "LOT-3"},
            ],
        },
    )
    assert lots.status_code == 200, lots.text
    assert lots.json()["counted_quantity"] == 72
    plain_saved = client.put(
        f"/materials/inventories/{inventory['id']}/lines/{plain['id']}",
        headers=admin,
        json={"expected_version": plain["version"], "counted_quantity": plain["system_quantity"], "reason_code": "OTHER"},
    )
    assert plain_saved.status_code == 200, plain_saved.text
    for line in client.get(f"/materials/inventories/{inventory['id']}", headers=admin).json()["lines"]:
        if line["counted_quantity"] is not None:
            continue
        body = {"expected_version": line["version"], "reason_code": "OTHER", "counted_quantity": line["system_quantity"]}
        if line["material_type"] == "PROFILE":
            body = {
                "expected_version": line["version"],
                "reason_code": "OTHER",
                "counted_profile_lots": [{"length_m": 1, "piece_count": 1}],
            }
        extra = client.put(f"/materials/inventories/{inventory['id']}/lines/{line['id']}", headers=admin, json=body)
        assert extra.status_code == 200, extra.text

    scan = client.post(f"/materials/inventories/{inventory['id']}/scan", headers=counter_headers, json={"code": "INV-BC-100"})
    assert scan.status_code == 200, scan.text
    assert scan.json()["already_counted"] is True
    assert scan.json()["counted_quantity"] == plain["system_quantity"]
    missing = client.post(f"/materials/inventories/{inventory['id']}/scan", headers=admin, json={"code": "NO-SUCH-CODE"})
    assert missing.status_code == 404
    assert _error_code(missing) == "inventory_scan_not_found"

    gif = (
        b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!"
        b"\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"
    )
    evidence = client.post(
        f"/materials/inventories/{inventory['id']}/lines/{plain['id']}/evidence",
        headers=admin,
        files={"file": ("proof.gif", gif, "image/gif")},
        data={"damaged": "true", "notes": "shikast"},
    )
    assert evidence.status_code == 200, evidence.text
    from services.material_images import MATERIAL_IMAGE_DIR
    stored_name = evidence.json()["file_url"].rsplit("/", 1)[-1]
    stored_path = MATERIAL_IMAGE_DIR / stored_name
    assert stored_path.exists()
    stored_path.unlink()

    submitted = client.post(f"/materials/inventories/{inventory['id']}/submit", headers=admin)
    assert submitted.status_code == 200, submitted.text
    assert submitted.json()["status"] == "REVIEW"
    blocked = client.post(f"/materials/inventories/{inventory['id']}/approve", headers=counter_headers)
    assert blocked.status_code == 403
    events_before = len(submitted.json()["count_events"])
    recounted = client.post(
        f"/materials/inventories/{inventory['id']}/recount",
        headers=admin,
        json={"line_ids": [profile["id"]], "reason": "Ikkinchi sanash"},
    )
    assert recounted.status_code == 200, recounted.text
    assert recounted.json()["status"] == "RECOUNT"
    kept = [item for item in recounted.json()["count_events"] if item["line_id"] == profile["id"]]
    assert any(item["round_number"] == 1 and item["counted_quantity"] == 9 for item in kept)
    assert len(recounted.json()["count_events"]) == events_before
    current = next(line for line in recounted.json()["lines"] if line["id"] == profile["id"])
    again = client.put(
        f"/materials/inventories/{inventory['id']}/lines/{profile['id']}",
        headers=admin,
        json={
            "expected_version": current["version"],
            "reason_code": "SURPLUS",
            "counted_quantity": 72,
            "counted_profile_lots": [
                {"length_m": 6, "piece_count": 10, "location_code": "A-1", "lot_number": "LOT-6"},
                {"length_m": 3, "piece_count": 4, "location_code": "B-2", "lot_number": "LOT-3"},
            ],
        },
    )
    assert again.status_code == 200, again.text
    reviewed = client.post(f"/materials/inventories/{inventory['id']}/submit", headers=admin)
    assert reviewed.status_code == 200, reviewed.text
    approved = client.post(f"/materials/inventories/{inventory['id']}/approve", headers=admin)
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "APPROVED"
    assert approved.json()["approved_by"] == "admin"
    assert _stock_fingerprint(db) == before
    locked = client.put(
        f"/materials/inventories/{inventory['id']}/lines/{plain['id']}",
        headers=admin,
        json={"expected_version": 1, "counted_quantity": 1},
    )
    assert locked.status_code == 409
    assert _error_code(locked) == "inventory_locked"
    workbook = client.get(f"/materials/inventories/{inventory['id']}/export", headers=admin, params={"format": "xlsx"})
    assert workbook.status_code == 200, workbook.text
    assert workbook.content[:2] == b"PK"
    pdf = client.get(f"/materials/inventories/{inventory['id']}/export", headers=admin, params={"format": "pdf"})
    assert pdf.status_code == 200, pdf.text
    assert pdf.content.startswith(b"%PDF")

    blind = client.post("/materials/inventories", headers=admin, json={"warehouse_name": "Yashirin", "blind_count": True})
    assert blind.status_code == 201, blind.text
    hidden = client.get(f"/materials/inventories/{blind.json()['id']}", headers=counter_headers)
    assert hidden.status_code == 200, hidden.text
    assert hidden.json()["lines"][0]["system_quantity"] is None
    assert hidden.json()["lines"][0]["system_hidden"] is True
    assert hidden.json()["summary"]["shortage_value"] is None
    visible = client.get(f"/materials/inventories/{blind.json()['id']}", headers=admin)
    assert visible.json()["lines"][0]["system_quantity"] is not None

    for index in range(130):
        db.add(Material(
            code=f"INV-BULK-{index:04d}",
            name=f"Bulk inventory material {index}",
            unit="dona",
            quantity=3,
            unit_cost=2,
            material_type="CONSUMABLE",
            purchase_unit="dona",
            is_active=True,
        ))
    db.commit()
    bulk_before = {item.code: float(item.quantity or 0) for item in db.query(Material).filter(Material.code.like("INV-BULK-%")).all()}
    bulk = client.post("/materials/inventories", headers=admin, json={"warehouse_name": "Bulk"})
    assert bulk.status_code == 201, bulk.text
    assert bulk.json()["summary"]["material_count"] >= 130
    db.expire_all()
    bulk_after = {item.code: float(item.quantity or 0) for item in db.query(Material).filter(Material.code.like("INV-BULK-%")).all()}
    assert bulk_after == bulk_before
    board = client.get("/materials/inventories/dashboard", headers=admin)
    assert board.status_code == 200, board.text
    assert board.json()["documents"] >= 1
    meta = client.get("/materials/inventories/meta", headers=admin)
    assert meta.status_code == 200, meta.text
    db.close()
    print("Professional inventory: ALL TESTS PASSED")


if __name__ == "__main__":
    test_inventory_count_does_not_change_stock_and_submits_to_review()
    test_inventory_rules_permissions_and_unchanged_stock()
    test_professional_inventory_keeps_stock_unchanged()
    print("Material inventory count: ALL TESTS PASSED")
