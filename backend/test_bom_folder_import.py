import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import models  # noqa: F401
from auth.deps import get_current_user
from database import Base, get_db
from models import AuditLog, BomFolderImportSource, MesBomLine, MesProductPart, MesProductTemplate, Role, RolePermission, User, UserPermission
from routers.bom_folder_import_router import router


def _m3d(path: Path, body: bytes) -> None:
    xml = """<?xml version="1.0"?>
<document>
  <product>
    <infObject type="embodiment">
      <property id="name" value="Деталь" type="string" />
      <property id="material" format="{$name}">
        <property id="name" value="Сталь 10 ГОСТ 1050-2013" type="string" />
      </property>
    </infObject>
  </product>
</document>
"""
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("MetaProductInfo", xml.encode("utf-16"))
        archive.writestr("Contents", body)


class BomFolderImportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "Osnovaniya"
        product = self.root / "S25.Z1+"
        nested = product / "lazerga"
        nested.mkdir(parents=True)
        outside = Path(self.temp.name) / "secret"
        outside.mkdir()
        (outside / "hidden.txt").write_text("no", encoding="ascii")
        _m3d(product / "List 10x20 (2ta).m3d", b"body-a")
        (nested / "List 10x20 (2ta).dxf").write_bytes(b"dxf-body")
        (nested / "List 10x20 (2ta).igs").write_bytes(b"igs-body")
        (product / "Plain.dxf").write_bytes(b"0\n")
        _m3d(product / "Plate (1ta).m3d", b"plate-one")
        _m3d(product / "Plate  (1ta).m3d", b"plate-two")
        (product / "Note.pdf").write_bytes(b"%PDF")
        (product / "Other.frw").write_bytes(b"frw")
        os.environ["BOM_FOLDER_IMPORT_ROOTS"] = json.dumps(
            [{"id": "fixture", "label": "Fixture", "path": str(self.root)}]
        )
        os.environ["BOM_FOLDER_IMPORT_CACHE"] = str(Path(self.temp.name) / "cache")

        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        self.db = self.Session()
        self.admin = User(username="bom-admin", role="admin", department="Admin", is_active=True)
        self.operator = User(username="bom-operator", role="operator", department="Kesish", is_active=True)
        self.granted = User(username="bom-granted", role="operator", department="Kesish", is_active=True)
        self.db.add_all([self.admin, self.operator, self.granted])
        self.db.flush()
        self.db.add(UserPermission(user_id=self.granted.id, module="bom_folder_import", enabled=True))
        self.template_a = MesProductTemplate(code="000010", name="S25.Z1", unit="dona", created_by="bom-admin")
        self.template_b = MesProductTemplate(code="000011", name="Other", unit="dona", created_by="bom-admin")
        self.db.add_all([self.template_a, self.template_b])
        self.db.commit()
        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[get_db] = self._db
        self.app = app
        self.user = self.admin
        self.client = TestClient(app)
        self.app.dependency_overrides[get_current_user] = lambda: self.user

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def _db(self):
        try:
            yield self.db
        finally:
            pass

    def _selection(self, detail, template_id):
        primary = next(
            (item for item in detail["source_files"] if item["extension"] == ".m3d"),
            detail["source_files"][0],
        )
        return {
            "folder_path": "S25.Z1+",
            "detail_key": detail["detail_key"],
            "primary_relative_path": primary["relative_path"],
            "template_id": template_id,
            "detail_name": detail["detail_name"],
            "content_sha256": detail["content_sha256"],
        }

    def test_tree_groups_details_and_blocks_escape(self):
        tree = self.client.get("/mes/bom-folder-import/tree", params={"root_id": "fixture"})
        self.assertEqual(tree.status_code, 200)
        self.assertEqual(tree.json()["folders"][0]["name"], "S25.Z1+")
        escaped = self.client.get(
            "/mes/bom-folder-import/tree",
            params={"root_id": "fixture", "path": "../secret"},
        )
        self.assertEqual(escaped.status_code, 400)
        details = self.client.get(
            "/mes/bom-folder-import/details",
            params={"root_id": "fixture", "path": "S25.Z1+", "limit": 50},
        )
        self.assertEqual(details.status_code, 200)
        rows = details.json()["details"]
        grouped = next(row for row in rows if row["detail_name"] == "List 10x20")
        extensions = sorted(item["extension"] for item in grouped["source_files"])
        self.assertEqual(extensions, [".dxf", ".m3d"])
        self.assertEqual(grouped["quantity"], 2)
        self.assertEqual([item["extension"] for item in grouped["attachments"]], [".igs"])
        self.assertIsNone(next(row["quantity"] for row in rows if row["detail_name"] == "Plain"))
        self.assertTrue(any(row["blocked_reason"] == "content_conflict" and row["detail_name"] == "Plate" for row in rows))
        self.assertFalse(any(row["extension"] == ".pdf" for row in rows))
        self.assertTrue(grouped["kompas_present"])

    def test_manual_multi_template_import_is_idempotent_and_audited(self):
        details = self.client.get(
            "/mes/bom-folder-import/details",
            params={"root_id": "fixture", "path": "S25.Z1+", "limit": 50},
        ).json()["details"]
        ready = next(row for row in details if row["detail_name"] == "List 10x20")
        missing = next(row for row in details if row["detail_name"] == "Plain")
        conflict = next(row for row in details if row["blocked_reason"] == "content_conflict")
        created = self.client.post("/mes/bom-folder-import/projects", json={"root_id": "fixture"})
        project_id = created.json()["id"]
        saved = self.client.put(
            f"/mes/bom-folder-import/projects/{project_id}",
            json={"selections": [
                self._selection(ready, self.template_a.id),
                self._selection(ready, self.template_b.id),
                self._selection(missing, self.template_a.id),
                self._selection(conflict, self.template_a.id),
            ]},
        )
        self.assertEqual(saved.status_code, 200)
        # Same source name on two templates stays two selections. Conflict selection uses the first split row.
        preview = self.client.post(f"/mes/bom-folder-import/projects/{project_id}/preview")
        self.assertEqual(preview.status_code, 200)
        body = preview.json()
        self.assertGreaterEqual(body["products"], 2)
        self.assertGreaterEqual(body["skipped"], 2)
        result = self.client.post(f"/mes/bom-folder-import/projects/{project_id}/import")
        self.assertEqual(result.status_code, 200, result.text)
        imported = result.json()
        self.assertEqual(imported["imported"], 2)
        lines = (
            self.db.query(MesBomLine)
            .filter(MesBomLine.template_id.in_([self.template_a.id, self.template_b.id]))
            .all()
        )
        self.assertEqual(len(lines), 2)
        self.assertEqual(sorted(line.template_id for line in lines), sorted([self.template_a.id, self.template_b.id]))
        self.assertTrue(all(float(line.required_quantity) == 2 for line in lines))
        parts = self.db.query(MesProductPart).filter(MesProductPart.name == "List 10x20").all()
        self.assertEqual(len(parts), 2)
        self.assertTrue(all("List 10x20 (2ta).m3d" in part.description for part in parts))
        self.assertIsNone(parts[0].material_id)
        again = self.client.post(f"/mes/bom-folder-import/projects/{project_id}/import")
        self.assertEqual(again.status_code, 200)
        self.assertEqual(again.json()["imported"], 0)
        self.assertEqual(again.json()["duplicates"], 2)
        self.assertEqual(self.db.query(MesBomLine).count(), 2)
        self.assertEqual(self.db.query(BomFolderImportSource).count(), 2)
        audit = self.db.query(AuditLog).filter(AuditLog.entity_type == "bom_folder_import").all()
        self.assertGreaterEqual(len(audit), 1)
        history = self.client.get("/mes/bom-folder-import/history")
        self.assertEqual(history.status_code, 200)
        opened = self.client.get(f"/mes/bom-folder-import/history/{history.json()['batches'][0]['id']}")
        self.assertEqual(opened.status_code, 200)
        self.assertTrue(opened.json()["rows"])
        self.assertEqual((self.root / "S25.Z1+" / "Plain.dxf").read_bytes(), b"0\n")

    def test_missing_template_rolls_back_every_row(self):
        details = self.client.get(
            "/mes/bom-folder-import/details",
            params={"root_id": "fixture", "path": "S25.Z1+", "limit": 50},
        ).json()["details"]
        ready = next(row for row in details if row["detail_name"] == "List 10x20")
        created = self.client.post("/mes/bom-folder-import/projects", json={"root_id": "fixture"})
        project_id = created.json()["id"]
        bad = self._selection(ready, 99999)
        good = self._selection(ready, self.template_a.id)
        saved = self.client.put(
            f"/mes/bom-folder-import/projects/{project_id}",
            json={"selections": [good, bad]},
        )
        self.assertEqual(saved.status_code, 200)
        result = self.client.post(f"/mes/bom-folder-import/projects/{project_id}/import")
        self.assertEqual(result.status_code, 400)
        self.assertIn("99999", result.json()["detail"])
        self.assertEqual(self.db.query(MesBomLine).count(), 0)
        self.assertEqual(self.db.query(MesProductPart).count(), 0)
        history = self.client.get("/mes/bom-folder-import/history").json()
        self.assertEqual(history["batches"][0]["status"], "failed")

    def test_permission_blocks_operator_without_grant(self):
        self.user = self.operator
        denied = self.client.get("/mes/bom-folder-import/roots")
        self.assertEqual(denied.status_code, 403)
        self.user = self.granted
        allowed = self.client.get("/mes/bom-folder-import/roots")
        self.assertEqual(allowed.status_code, 200)
        self.assertTrue(allowed.json()["roots"][0]["available"])
        role = Role(role_key="admin", label="Admin")
        self.db.add(role)
        self.db.flush()
        self.db.add(RolePermission(role_id=role.id, permission_key="mes_view", enabled=True))
        self.db.commit()
        self.user = self.admin
        legacy_admin = self.client.get("/mes/bom-folder-import/roots")
        self.assertEqual(legacy_admin.status_code, 200)

    def test_changed_bytes_keep_the_existing_bom_row(self):
        details = self._details()
        ready = next(row for row in details if row["detail_name"] == "List 10x20")
        first_fingerprint = ready["fingerprint"]
        first_hash = ready["content_sha256"]
        created = self.client.post("/mes/bom-folder-import/projects", json={"root_id": "fixture"})
        project_id = created.json()["id"]
        saved = self.client.put(
            f"/mes/bom-folder-import/projects/{project_id}",
            json={"selections": [self._selection(ready, self.template_a.id)]},
        )
        self.assertEqual(saved.status_code, 200)

        first = self.client.post(f"/mes/bom-folder-import/projects/{project_id}/import")
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.json()["imported"], 1)
        self.assertEqual(self.db.query(MesBomLine).count(), 1)

        again = self.client.post(f"/mes/bom-folder-import/projects/{project_id}/import")
        self.assertEqual(again.status_code, 200, again.text)
        self.assertEqual(again.json()["imported"], 0)
        self.assertEqual(again.json()["duplicates"], 1)
        self.assertEqual(self.db.query(MesBomLine).count(), 1)

        other = self.client.put(
            f"/mes/bom-folder-import/projects/{project_id}",
            json={"selections": [
                self._selection(ready, self.template_a.id),
                self._selection(ready, self.template_b.id),
            ]},
        )
        self.assertEqual(other.status_code, 200)
        second_product = self.client.post(f"/mes/bom-folder-import/projects/{project_id}/import")
        self.assertEqual(second_product.status_code, 200, second_product.text)
        self.assertEqual(second_product.json()["imported"], 1)
        self.assertEqual(second_product.json()["duplicates"], 1)
        self.assertEqual(self.db.query(MesBomLine).count(), 2)
        original_lines = {
            line.template_id: (line.id, line.part_id, float(line.required_quantity))
            for line in self.db.query(MesBomLine).all()
        }
        original_sources = {
            row.template_id: (row.id, row.fingerprint, row.content_sha256, row.bom_line_id, row.part_id)
            for row in self.db.query(BomFolderImportSource).all()
        }
        self.assertEqual(set(original_lines), {self.template_a.id, self.template_b.id})
        self.assertNotEqual(original_lines[self.template_a.id][0], original_lines[self.template_b.id][0])
        self.assertNotEqual(original_lines[self.template_a.id][1], original_lines[self.template_b.id][1])
        self.assertEqual(original_sources[self.template_a.id][1], original_sources[self.template_b.id][1])

        source = self.root / "S25.Z1+" / "List 10x20 (2ta).m3d"
        stat = source.stat()
        original = source.read_bytes()
        mutated = bytearray(original)
        mutated[-1] ^= 0xFF
        self.assertEqual(len(mutated), len(original))
        source.write_bytes(mutated)
        os.utime(source, ns=(stat.st_atime_ns, stat.st_mtime_ns))

        refreshed = self._details()
        changed_detail = next(row for row in refreshed if row["detail_name"] == "List 10x20")
        self.assertEqual(changed_detail["fingerprint"], first_fingerprint)
        self.assertNotEqual(changed_detail["content_sha256"], first_hash)

        preview = self.client.post(f"/mes/bom-folder-import/projects/{project_id}/preview")
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual(preview.json()["changed"], 2)
        self.assertEqual(preview.json()["ready"], 0)
        self.assertTrue(all(row["status"] == "changed" for row in preview.json()["rows"]))

        imported = self.client.post(f"/mes/bom-folder-import/projects/{project_id}/import")
        self.assertEqual(imported.status_code, 200, imported.text)
        self.assertEqual(imported.json()["imported"], 0)
        self.assertEqual(imported.json()["changed"], 2)
        self.assertEqual(self.db.query(MesBomLine).count(), 2)
        self.assertEqual(self.db.query(MesProductPart).count(), 2)
        for line in self.db.query(MesBomLine).all():
            self.assertEqual(original_lines[line.template_id], (line.id, line.part_id, float(line.required_quantity)))
        for row in self.db.query(BomFolderImportSource).all():
            self.assertEqual(
                original_sources[row.template_id],
                (row.id, row.fingerprint, row.content_sha256, row.bom_line_id, row.part_id),
            )

    def _details(self):
        response = self.client.get(
            "/mes/bom-folder-import/details",
            params={"root_id": "fixture", "path": "S25.Z1+", "limit": 50},
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["details"]


if __name__ == "__main__":
    unittest.main()
