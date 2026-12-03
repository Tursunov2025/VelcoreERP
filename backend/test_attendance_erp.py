import hashlib
import os
import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import models  # noqa: F401
from attendance.device_admin import probe_device, validate_endpoint
from attendance.erp_store import confirm_link, reconcile_attendance_links, remember_event, remember_photo_meta, upsert_profile
from attendance.models import AttendanceAgentToken, AttendanceDevice, AttendanceEmployeeLink, AttendanceEvent, AttendancePhoto, AttendanceProfile
from auth.deps import get_current_user
from database import Base, get_db
from migrations.attendance_hikvision import upgrade
from cryptography.fernet import Fernet
from models import AuditLog, User, UserIdentityProfile
from routers.attendance_router import router


class AttendanceErpTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        upgrade(self.engine)
        upgrade(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        self.db = self.Session()
        self.admin = User(username="admin", role="admin", is_active=True)
        self.operator = User(username="operator", role="operator", is_active=True)
        self.worker = User(username="worker", role="operator", is_active=True)
        self.db.add_all([self.admin, self.operator, self.worker])
        self.db.flush()
        self.db.add(UserIdentityProfile(user_id=self.worker.id, employee_id="1001", full_name="Ali Valiyev"))
        self.db.commit()
        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[get_db] = self._db
        self.app = app
        self.current = self.admin

    def tearDown(self):
        self.db.close()

    def _db(self):
        try:
            yield self.db
        finally:
            pass

    def _client(self, user):
        self.app.dependency_overrides[get_current_user] = lambda: user
        return TestClient(self.app)

    def test_migration_is_idempotent_and_seeds_both_devices(self):
        rows = self.db.query(AttendanceDevice).order_by(AttendanceDevice.device_key).all()
        self.assertEqual([(row.device_key, row.ip, row.role) for row in rows], [
            ("entry-201", "192.168.1.201", "entry"),
            ("exit-202", "192.168.1.202", "exit"),
        ])
        self.assertEqual(rows[0].auth_state, "unverified_get_only")

    def test_same_employee_keeps_entry_and_exit_rows(self):
        upsert_profile(self.db, "entry-201", {"employeeNo": "1001", "name": "Ali Valiyev", "cards": [{"cardNo": "998877", "cardType": "normalCard", "cardStatus": "active"}]})
        first, created_first = remember_event(
            self.db,
            {"serialNo": 5, "time": "2026-11-30T09:05:00", "employeeNoString": "1001", "currentVerifyMode": "cardOrFaceOrFp"},
            "entry-201",
            "192.168.1.201",
            "entry",
        )
        second, created_second = remember_event(
            self.db,
            {"serialNo": 5, "time": "2026-11-30T18:00:00", "employeeNoString": "1001", "attendanceStatus": "checkIn"},
            "exit-202",
            "192.168.1.202",
            "exit",
        )
        conflict, created_conflict = remember_event(
            self.db,
            {"serialNo": 6, "time": "2026-11-30T09:06:00", "employeeNoString": "1001", "attendanceStatus": "checkOut"},
            "entry-201",
            "192.168.1.201",
            "entry",
        )
        zulu, _created = remember_event(
            self.db,
            {"serialNo": 7, "time": "2026-11-30T04:00:00Z", "employeeNoString": "1001"},
            "entry-201",
            "192.168.1.201",
            "entry",
        )
        self.db.commit()
        self.assertTrue(created_first and created_second and created_conflict)
        self.assertEqual(self.db.query(AttendanceEvent).count(), 4)
        self.assertEqual(first.direction, "in")
        self.assertEqual(second.direction, "out")
        self.assertEqual(second.review_flag, "status_conflicts_with_device")
        self.assertEqual(conflict.review_flag, "status_conflicts_with_device")
        self.assertEqual(first.verification_kind, "combined")
        self.assertEqual(first.user_id, self.worker.id)
        self.assertEqual(zulu.event_time_tashkent, "2026-11-30 09:00:00")
        self.assertNotEqual(first.id, second.id)

    def test_ambiguous_employee_is_not_auto_linked(self):
        other = User(username="other", role="operator", is_active=True)
        self.db.add(other)
        self.db.flush()
        self.db.add(UserIdentityProfile(user_id=other.id, employee_id="1001", full_name="Other"))
        self.db.commit()
        upsert_profile(self.db, "exit-202", {"employeeNo": "1001", "name": "Ali"})
        self.db.commit()
        client = self._client(self.admin)
        body = client.get("/attendance/employees").json()
        self.assertEqual(body["employees"][0]["link_status"], "needs_review")
        saved = confirm_link(self.db, "admin", self.worker.id, "1001")
        self.db.commit()
        self.assertEqual(saved.status, "linked")
        self.assertEqual(saved.user_id, self.worker.id)
        self.assertEqual(self.db.query(AuditLog).filter(AuditLog.action == "attendance.link_confirmed").count(), 1)

    def test_rbac_and_disabled_photo(self):
        remember_photo_meta(self.db, sha256="abc123", kind="event", stored=False, storage_reason="photo_persist_disabled")
        self.db.commit()
        denied = self._client(self.operator).get("/attendance/status")
        self.assertEqual(denied.status_code, 403)
        allowed = self._client(self.admin).get("/attendance/photos/abc123")
        self.assertEqual(allowed.status_code, 404)
        self.assertEqual(allowed.json()["detail"], "photo_persist_disabled")
        self.assertEqual(self.db.query(AttendancePhoto).one().stored, False)

    def test_agent_token_is_required_and_not_echoed(self):
        os.environ["ATTENDANCE_AGENT_TOKEN"] = "synthetic-agent-token"
        try:
            missing = self._client(self.admin).post("/attendance/agent/heartbeat", json={"device_key": "entry-201", "status": "ok"})
            self.assertEqual(missing.status_code, 401)
            accepted = self._client(self.admin).post(
                "/attendance/agent/heartbeat",
                headers={"X-Attendance-Agent-Token": "synthetic-agent-token"},
                json={"device_key": "entry-201", "host": "192.168.1.201", "role": "entry", "status": "sync_disabled", "last_error": ""},
            )
            self.assertEqual(accepted.status_code, 200)
            self.assertNotIn("synthetic-agent-token", accepted.text)
        finally:
            os.environ.pop("ATTENDANCE_AGENT_TOKEN", None)

    def test_erp_agent_token_is_hashed_and_revocable(self):
        os.environ.pop("ATTENDANCE_AGENT_TOKEN", None)
        denied = self._client(self.operator).post("/attendance/agent-token")
        client = self._client(self.admin)
        self.assertEqual(denied.status_code, 403)
        created = client.post("/attendance/agent-token")
        self.assertEqual(created.status_code, 200)
        raw = created.json()["token"]
        self.assertGreaterEqual(len(raw), 32)
        self.assertEqual(created.json()["token_prefix"], raw[:8])
        self.assertNotIn(raw, client.get("/attendance/agent-token/status").text)
        stored = self.db.query(AttendanceAgentToken).one()
        self.assertEqual(stored.token_hash, hashlib.sha256(raw.encode("utf-8")).hexdigest())
        self.assertNotEqual(stored.token_hash, raw)
        self.assertEqual(self.db.query(AuditLog).filter(AuditLog.action == "attendance.agent_token_created").count(), 1)
        self.assertNotIn(raw, self.db.query(AuditLog).filter(AuditLog.action == "attendance.agent_token_created").one().details)
        wrong = client.post(
            "/attendance/agent/heartbeat",
            headers={"X-Attendance-Agent-Token": "wrong-token"},
            json={"device_key": "entry-201", "status": "ok"},
        )
        self.assertEqual(wrong.status_code, 401)
        accepted = client.post(
            "/attendance/agent/heartbeat",
            headers={"X-Attendance-Agent-Token": raw},
            json={"device_key": "entry-201", "status": "ok"},
        )
        self.assertEqual(accepted.status_code, 200)
        self.db.refresh(stored)
        self.assertIsNotNone(stored.last_used_at)
        duplicate = client.post("/attendance/agent-token")
        self.assertEqual(duplicate.status_code, 409)
        rotated = client.post("/attendance/agent-token/rotate")
        self.assertEqual(rotated.status_code, 200)
        fresh = rotated.json()["token"]
        self.assertNotEqual(fresh, raw)
        old = client.post(
            "/attendance/agent/heartbeat",
            headers={"X-Attendance-Agent-Token": raw},
            json={"device_key": "entry-201", "status": "ok"},
        )
        self.assertEqual(old.status_code, 401)
        revoked = client.delete("/attendance/agent-token")
        self.assertEqual(revoked.status_code, 200)
        self.assertFalse(revoked.json()["configured"])
        self.assertIsNotNone(revoked.json()["revoked_at"])
        self.assertNotIn("token", revoked.json())
        rejected = client.post(
            "/attendance/agent/heartbeat",
            headers={"X-Attendance-Agent-Token": fresh},
            json={"device_key": "entry-201", "status": "ok"},
        )
        self.assertEqual(rejected.status_code, 401)
        self.assertGreaterEqual(
            self.db.query(AuditLog).filter(AuditLog.action.in_([
                "attendance.agent_token_created",
                "attendance.agent_token_rotated",
                "attendance.agent_token_revoked",
            ])).count(),
            3,
        )


    def test_device_settings_reject_public_addresses_and_hide_password(self):
        os.environ["ATTENDANCE_DEVICE_CREDENTIAL_KEY"] = Fernet.generate_key().decode("ascii")
        os.environ["ATTENDANCE_AGENT_TOKEN"] = "synthetic-agent-token"
        secret = "device-secret-value"
        try:
            client = self._client(self.admin)
            denied = self._client(self.operator)
            self.assertEqual(denied.put("/attendance/devices/entry-201", json={"role": "entry", "ip": "192.168.1.201"}).status_code, 403)
            client = self._client(self.admin)
            rejected = client.put("/attendance/devices/entry-201", json={
                "name": "Kirish", "role": "entry", "ip": "8.8.8.8", "port": 80, "protocol": "http",
                "username": "face", "password": secret, "probe_path": "/ISAPI/System/deviceInfo",
                "enabled": True, "sync_interval_seconds": 60,
            })
            self.assertEqual(rejected.status_code, 400)
            self.assertNotIn(secret, rejected.text)
            with self.assertRaises(Exception):
                validate_endpoint("erp.example", 80, "http", "/ISAPI/System/deviceInfo")
            saved = client.put("/attendance/devices/entry-201", json={
                "name": "Asosiy kirish", "role": "entry", "ip": "192.168.1.51", "port": 8080, "protocol": "https",
                "username": "face", "password": secret, "probe_path": "/ISAPI/System/deviceInfo",
                "enabled": True, "sync_interval_seconds": 90,
            })
            self.assertEqual(saved.status_code, 200)
            self.assertNotIn("password", saved.json())
            self.assertNotIn(secret, saved.text)
            self.assertEqual(saved.json()["ip"], "192.168.1.51")
            exit_row = self.db.query(AttendanceDevice).filter(AttendanceDevice.device_key == "exit-202").one()
            self.assertEqual(exit_row.ip, "192.168.1.202")
            entry = self.db.query(AttendanceDevice).filter(AttendanceDevice.device_key == "entry-201").one()
            self.assertNotIn(secret, entry.password_encrypted)
            self.assertTrue(entry.password_encrypted)
            audit = self.db.query(AuditLog).filter(AuditLog.action == "attendance.device_updated").one()
            self.assertNotIn(secret, audit.details)
            status = client.get("/attendance/status")
            self.assertNotIn(secret, status.text)
            settings = client.get("/attendance/device-settings")
            self.assertEqual(settings.status_code, 200)
            self.assertNotIn(secret, settings.text)
            self.assertEqual(settings.json()["devices"][0]["username"], "face")
            config = client.get("/attendance/agent/device-config", headers={"X-Attendance-Agent-Token": "synthetic-agent-token"})
            self.assertEqual(config.status_code, 200)
            self.assertEqual(config.json()["devices"][0]["password"], secret)
            missing = client.get("/attendance/agent/device-config")
            self.assertEqual(missing.status_code, 401)

            class StopHttp:
                def request(self, *args, **kwargs):
                    raise AssertionError("device contacted")

            entry.enabled = False
            self.assertEqual(probe_device(self.db, entry, StopHttp())["connection_status"], "disabled")
            entry.enabled = True
            entry.ip = "1.1.1.1"
            with self.assertRaises(Exception):
                probe_device(self.db, entry, StopHttp())
        finally:
            os.environ.pop("ATTENDANCE_DEVICE_CREDENTIAL_KEY", None)
            os.environ.pop("ATTENDANCE_AGENT_TOKEN", None)

    def test_event_name_fills_profile_and_name_match_links(self):
        named = User(username="named", role="operator", is_active=True)
        self.db.add(named)
        self.db.flush()
        self.db.add(UserIdentityProfile(user_id=named.id, employee_id="", full_name="Журахонов Жавохирхон"))
        self.db.commit()
        row, created = remember_event(
            self.db,
            {
                "serialNo": 301,
                "time": "2026-12-03T09:00:00",
                "employeeNoString": "301",
                "name": "Журахонов Жавохирхон",
                "currentVerifyMode": "face",
            },
            "entry-201",
            "192.168.1.201",
            "entry",
        )
        self.db.commit()
        self.assertTrue(created)
        profile = self.db.query(AttendanceProfile).filter(AttendanceProfile.hikvision_employee_no == "301").one()
        self.assertEqual(profile.name, "Журахонов Жавохирхон")
        link = self.db.query(AttendanceEmployeeLink).filter(AttendanceEmployeeLink.hikvision_employee_no == "301").one()
        self.assertEqual(link.status, "linked")
        self.assertEqual(link.user_id, named.id)
        self.assertEqual(link.link_source, "auto_full_name")
        self.assertEqual(row.user_id, named.id)
        identity = self.db.query(UserIdentityProfile).filter(UserIdentityProfile.user_id == named.id).one()
        self.assertEqual(identity.employee_id, "301")

    def test_reconcile_creates_missing_erp_user_once(self):
        remember_event(
            self.db,
            {
                "serialNo": 88,
                "time": "2026-12-03T10:00:00",
                "employeeNoString": "388",
                "name": "Yangi Xodim",
            },
            "exit-202",
            "192.168.1.202",
            "exit",
        )
        self.db.commit()
        first = reconcile_attendance_links(self.db, "admin", create_missing=True)
        self.db.commit()
        second = reconcile_attendance_links(self.db, "admin", create_missing=True)
        self.db.commit()
        self.assertEqual(first["created_users"], 1)
        self.assertEqual(second["created_users"], 0)
        link = self.db.query(AttendanceEmployeeLink).filter(AttendanceEmployeeLink.hikvision_employee_no == "388").one()
        self.assertEqual(link.status, "linked")
        self.assertEqual(first["manual_count"], 0)
        client = self._client(self.admin)
        body = client.post("/attendance/links/reconcile", json={"create_missing": False})
        self.assertEqual(body.status_code, 200)
        self.assertIn("rematched", body.json())


if __name__ == "__main__":
    unittest.main()
