import os
import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import models  # noqa: F401
from attendance.erp_store import confirm_link, remember_event, remember_photo_meta, upsert_profile
from attendance.models import AttendanceDevice, AttendanceEvent, AttendancePhoto
from auth.deps import get_current_user
from database import Base, get_db
from migrations.attendance_hikvision import upgrade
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


if __name__ == "__main__":
    unittest.main()
