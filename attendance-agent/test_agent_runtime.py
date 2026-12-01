"""Mutex ownership and ERP HTTP logs. These tests do not contact devices or ERP."""

import io
import json
import logging
import os
import struct
import sys
import tempfile
import unittest
import urllib.error
import uuid
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(HERE))

import agent  # noqa: E402


class MutexTests(unittest.TestCase):
    def test_handle_type_is_pointer_sized_on_64_bit_windows(self):
        self.assertEqual(struct.calcsize("P"), 8)
        from ctypes import wintypes

        library = agent.kernel32()
        self.assertIs(library.CreateMutexW.restype, wintypes.HANDLE)
        self.assertEqual(len(library.CreateMutexW.argtypes), 3)
        self.assertEqual(list(library.CloseHandle.argtypes), [wintypes.HANDLE])

    def test_null_handle_is_not_reported_as_already_running(self):
        for code in (agent.ERROR_ACCESS_DENIED, 87):
            with self.assertRaises(OSError) as caught:
                agent.classify_mutex_result(None, code)
            message = str(caught.exception)
            self.assertIn(agent.mutex_error_label(code), message)
            self.assertIn(f"code {code}", message)
            self.assertNotIn("already running", message.lower())

    def test_only_already_exists_is_the_second_instance(self):
        self.assertEqual(agent.classify_mutex_result(None, agent.ERROR_ALREADY_EXISTS), "exists")
        self.assertEqual(agent.classify_mutex_result(1, agent.ERROR_ALREADY_EXISTS), "exists")
        self.assertEqual(agent.classify_mutex_result(1, 0), "ok")

    def test_mutex_can_be_recreated_after_the_owner_closes_it(self):
        name = f"Local\\VelcoreAttendanceAgentUnit-{os.getpid()}-{uuid.uuid4().hex}"
        log = logging.getLogger(f"attendance.mutex.{uuid.uuid4().hex}")
        log.setLevel(logging.INFO)
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        log.handlers = [handler]
        first = agent.acquire_single_instance(log, name)
        self.assertTrue(first)
        try:
            second = agent.acquire_single_instance(log, name)
            self.assertIs(second, False)
            text = stream.getvalue()
            self.assertIn("error=ERROR_ALREADY_EXISTS", text)
            self.assertIn("code=183", text)
            self.assertNotIn("ERROR_ACCESS_DENIED", text)
        finally:
            agent.close_mutex_handle(first)
        third = agent.acquire_single_instance(log, name)
        self.assertTrue(third)
        agent.close_mutex_handle(third)


class ErpLogTests(unittest.TestCase):
    def test_http_401_and_404_are_logged_separately_without_secrets(self):
        log = logging.getLogger(f"attendance.http.{uuid.uuid4().hex}")
        log.setLevel(logging.INFO)
        stream = io.StringIO()
        log.handlers = [logging.StreamHandler(stream)]
        secret = "agent-token-secret"
        password = "device-password-secret"
        for status, operation, path, body in (
            (401, "device-config", "/attendance/agent/device-config", password),
            (404, "heartbeat", "/attendance/agent/heartbeat", secret),
        ):
            error = urllib.error.HTTPError(
                f"https://api.example{path}?token={secret}",
                status,
                "no",
                hdrs={"Authorization": f"Bearer {secret}"},
                fp=io.BytesIO(body.encode("utf-8")),
            )
            agent.log_erp_failure(log, operation, error.url, error)
        text = stream.getvalue()
        self.assertIn("device-config failed http_status=401 endpoint=/attendance/agent/device-config", text)
        self.assertIn("heartbeat failed http_status=404 endpoint=/attendance/agent/heartbeat", text)
        self.assertNotIn(secret, text)
        self.assertNotIn(password, text)
        self.assertNotIn("Authorization", text)
        self.assertNotIn("Bearer", text)

    def test_refresh_and_heartbeat_use_different_operations(self):
        log = logging.getLogger(f"attendance.http.{uuid.uuid4().hex}")
        log.setLevel(logging.INFO)
        stream = io.StringIO()
        log.handlers = [logging.StreamHandler(stream)]

        def fail(request, timeout=15):
            path = agent.erp_endpoint(request.full_url)
            status = 401 if path.endswith("device-config") else 500
            raise urllib.error.HTTPError(request.full_url, status, "no", hdrs={}, fp=io.BytesIO(b"hidden-body"))

        previous_url = os.environ.get("ATTENDANCE_API_URL")
        previous_token = os.environ.get("ATTENDANCE_AGENT_TOKEN")
        os.environ["ATTENDANCE_API_URL"] = "https://api.example"
        os.environ["ATTENDANCE_AGENT_TOKEN"] = "do-not-log-this-token"
        try:
            with patch("urllib.request.urlopen", side_effect=fail):
                agent.refresh_from_erp(agent.AttendanceSettings.from_env(), log)
                agent.publish_status(
                    agent.AttendanceSettings.from_env(),
                    {"state": "running", "started_at": "t", "queue_events": 0, "devices": []},
                    log,
                )
        finally:
            if previous_url is None:
                os.environ.pop("ATTENDANCE_API_URL", None)
            else:
                os.environ["ATTENDANCE_API_URL"] = previous_url
            if previous_token is None:
                os.environ.pop("ATTENDANCE_AGENT_TOKEN", None)
            else:
                os.environ["ATTENDANCE_AGENT_TOKEN"] = previous_token
        text = stream.getvalue()
        self.assertIn("device-config failed http_status=401 endpoint=/attendance/agent/device-config", text)
        self.assertIn("heartbeat failed http_status=500 endpoint=/attendance/agent/heartbeat", text)
        self.assertNotIn("do-not-log-this-token", text)
        self.assertNotIn("hidden-body", text)


class SecretRefreshTests(unittest.TestCase):
    def test_blank_erp_password_does_not_replace_a_stored_secret(self):
        from attendance.devices import DeviceConfig
        from attendance.settings import AttendanceSettings

        log = logging.getLogger(f"attendance.secret.{uuid.uuid4().hex}")
        log.handlers = [logging.NullHandler()]
        settings = AttendanceSettings(
            devices=(DeviceConfig("exit-202", "192.168.1.202", "exit", username="exit-user", password="memory-secret"),)
        )
        body = json.dumps({
            "devices": [{
                "device_key": "exit-202",
                "ip": "192.168.1.202",
                "port": 80,
                "protocol": "http",
                "role": "exit",
                "username": "",
                "password": "",
                "enabled": True,
                "probe_path": "/ISAPI/System/deviceInfo",
            }]
        }).encode("utf-8")

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return body

        saved = []
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            secret = root / "data" / "secrets" / "exit-202.bin"
            secret.parent.mkdir(parents=True)
            secret.write_bytes(b"stored")
            previous = {key: os.environ.get(key) for key in ("ATTENDANCE_API_URL", "ATTENDANCE_AGENT_TOKEN")}
            os.environ["ATTENDANCE_API_URL"] = "https://api.example"
            os.environ["ATTENDANCE_AGENT_TOKEN"] = "test-token"
            try:
                with patch("urllib.request.urlopen", return_value=Response()), patch.object(agent, "HERE", root), patch(
                    "agent.load_credentials",
                    return_value={"username": "exit-user", "password": "stored-secret"},
                ), patch("agent.save_credentials", side_effect=lambda *args, **kwargs: saved.append(args)):
                    refreshed = agent.refresh_from_erp(settings, log)
            finally:
                for key, value in previous.items():
                    if value is None:
                        os.environ.pop(key, None)
                    else:
                        os.environ[key] = value
        device = refreshed.resolved_devices()[0]
        self.assertEqual(device.username, "exit-user")
        self.assertEqual(device.password, "stored-secret")
        self.assertEqual(saved, [])


class EntryOnlySyncTests(unittest.TestCase):
    def test_exit_reader_is_not_built_even_when_erp_enables_it(self):
        from attendance.devices import DeviceConfig
        from attendance.isapi_client import HikvisionReader
        from attendance.local_queue import LocalQueue
        from attendance.settings import AttendanceSettings

        settings = AttendanceSettings(
            sync_enabled=True,
            photo_persist_enabled=False,
            device_allowlist=("entry-201",),
            devices=(
                DeviceConfig("entry-201", "192.168.1.201", "entry", username="entry-user", password="entry-pass", enabled=True),
                DeviceConfig("exit-202", "192.168.1.202", "exit", username="exit-user", password="exit-pass", enabled=True),
            ),
        )
        built = []
        calls = []

        class RecordingHttp:
            def request(self, method, url, json=None):
                calls.append((method, url, json))
                if "192.168.1.202" in url:
                    raise AssertionError("exit device was contacted")
                return type("Response", (), {
                    "content": b"{}",
                    "status_code": 200,
                    "headers": {},
                    "json": lambda self: {
                        "AcsEvent": {
                            "InfoList": [
                                {
                                    "serialNo": 7,
                                    "time": "2026-11-30T09:00:00+05:00",
                                    "employeeNoString": "1001",
                                    "major": 5,
                                    "minor": 1,
                                    "pictureURL": "/LOCALS/pic/event.jpg",
                                }
                            ]
                        }
                    },
                })()

            def close(self):
                return None

        def fake_build(current, device):
            built.append(device.device_id)
            http = RecordingHttp()
            return HikvisionReader(current, http, device), http

        log = logging.getLogger(f"attendance.sync.{uuid.uuid4().hex}")
        log.handlers = [logging.NullHandler()]
        previous = {key: os.environ.get(key) for key in ("ATTENDANCE_API_URL", "ATTENDANCE_AGENT_TOKEN", "HIKVISION_SYNC_ENABLED")}
        os.environ.pop("ATTENDANCE_API_URL", None)
        os.environ.pop("ATTENDANCE_AGENT_TOKEN", None)
        os.environ["HIKVISION_SYNC_ENABLED"] = "false"
        try:
            with tempfile.TemporaryDirectory() as folder, patch("agent.network_ready", return_value=True), patch("agent.build_reader", side_effect=fake_build), patch(
                "agent.recent_sync_window",
                return_value=("2026-11-29T18:00:00+05:00", "2026-11-30T18:00:00+05:00"),
            ):
                _settings, status = agent.one_cycle(settings, LocalQueue(Path(folder)), log, "2026-11-30T13:00:00Z")
        finally:
            for key, value in previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
        self.assertEqual(built, ["entry-201"])
        self.assertTrue(calls)
        self.assertTrue(all("192.168.1.201" in call[1] for call in calls))
        self.assertTrue(all("192.168.1.202" not in call[1] for call in calls))
        body = calls[0][2]["AcsEventCond"]
        self.assertEqual(body["startTime"], "2026-11-29T18:00:00+05:00")
        self.assertEqual(body["endTime"], "2026-11-30T18:00:00+05:00")
        self.assertIs(body["picEnable"], False)
        self.assertTrue(all("AcsEvent" in call[1] for call in calls))
        self.assertNotIn("do-not-log", json.dumps(status))
        by_id = {item["device_id"]: item for item in status["devices"]}
        self.assertEqual(by_id["exit-202"]["status"], "not_allowed")
        self.assertFalse(by_id["exit-202"]["device_contacted"])
        self.assertEqual(by_id["entry-201"]["status"], "ok")
        self.assertTrue(by_id["entry-201"]["device_contacted"])


if __name__ == "__main__":
    unittest.main()
