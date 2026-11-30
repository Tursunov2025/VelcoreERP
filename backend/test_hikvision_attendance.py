import json
import tempfile
import unittest
from pathlib import Path

from attendance.isapi_client import HikvisionReader, IsapiRejected, assert_read_only, strip_sensitive
from attendance.local_queue import LocalQueue
from attendance.photo_store import store_production_photo
from attendance.settings import AttendanceSettings
from attendance.dedup import event_fingerprint
from attendance.classify import classify_direction, verification_kind, parse_event_time
from attendance.devices import ENTRY_DEVICE_ID, EXIT_DEVICE_ID, DeviceConfig
from attendance.isapi_contract import ENTRY_PROBE_GET
from attendance.sync_service import sync_all, sync_once


class FakeResponse:
    def __init__(self, payload=None, content=b"", status=200, content_type="application/json"):
        self._payload = payload or {}
        self.content = content or b"{}"
        self.status_code = status
        self.headers = {"content-type": content_type}

    def json(self):
        return self._payload


class FakeHttp:
    def __init__(self):
        self.calls = []

    def request(self, method, url, json=None):
        self.calls.append((method, url, json))
        if url.endswith("/ISAPI/AccessControl/UserInfo/Search?format=json"):
            return FakeResponse(
                {
                    "UserInfoSearch": {
                        "UserInfo": [
                            {
                                "employeeNo": "1001",
                                "name": "Ali Valiyev",
                                "userType": "normal",
                                "Valid": {"enable": True},
                                "password": "do-not-keep",
                                "modelData": "biometric-template",
                            }
                        ]
                    }
                }
            )
        if url.endswith("/ISAPI/AccessControl/CardInfo/Search?format=json"):
            return FakeResponse(
                {"CardInfoSearch": {"CardInfo": [{"employeeNo": "1001", "cardNo": "998877", "cardType": "normalCard"}]}}
            )
        if url.endswith("/ISAPI/Intelligent/FDLib/FDSearch?format=json"):
            return FakeResponse(
                {
                    "MatchList": [
                        {
                            "FPID": "1001",
                            "faceURL": "/ISAPI/Intelligent/FDLib/FDSearch/picture?FDID=1&pId=1001",
                            "modelData": "face-template",
                        }
                    ]
                }
            )
        if url.endswith("/ISAPI/AccessControl/AcsEvent?format=json"):
            return FakeResponse(
                {
                    "AcsEvent": {
                        "InfoList": [
                            {
                                "serialNo": 41,
                                "time": "2026-11-30T09:00:00+05:00",
                                "employeeNoString": "1001",
                                "cardNo": "998877",
                                "major": 5,
                                "minor": 75,
                                "pictureURL": "/LOCALS/pic/event-41.jpg",
                            }
                        ]
                    }
                }
            )
        if "/LOCALS/pic/" in url:
            return FakeResponse(content=b"jpeg-image", content_type="image/jpeg")
        raise AssertionError(url)


class HikvisionReadTests(unittest.TestCase):
    def test_write_paths_never_leave_the_client(self):
        for path in (
            "/ISAPI/AccessControl/UserInfo/Record",
            "/ISAPI/AccessControl/UserInfo/Delete",
            "/ISAPI/AccessControl/UserInfo/Modify",
            "/ISAPI/AccessControl/UserInfo/SetUp",
        ):
            with self.assertRaises(IsapiRejected):
                assert_read_only("POST", path)

    def test_sensitive_fields_are_removed(self):
        clean = strip_sensitive({"name": "Ali", "password": "x", "modelData": "bio", "cards": [{"cardNo": "1"}]})
        self.assertEqual(clean, {"name": "Ali", "cards": [{"cardNo": "1"}]})

    def test_disabled_sync_does_not_call_the_device(self):
        http = FakeHttp()
        settings = AttendanceSettings(sync_enabled=False, photo_persist_enabled=False)
        reader = HikvisionReader(settings, http)
        with tempfile.TemporaryDirectory() as folder:
            result = sync_once(settings, reader, LocalQueue(Path(folder)))
        self.assertEqual(result["status"], "sync_disabled")
        self.assertFalse(result["device_contacted"])
        self.assertEqual(http.calls, [])

    def test_enabled_sync_stores_photo_locally_and_skips_duplicates(self):
        http = FakeHttp()
        settings = AttendanceSettings(sync_enabled=True, photo_persist_enabled=False)
        reader = HikvisionReader(settings, http)
        with tempfile.TemporaryDirectory() as folder:
            queue = LocalQueue(Path(folder))
            first = sync_once(settings, reader, queue, start="2026-11-30T00:00:00+05:00", end="2026-11-30T23:59:59+05:00")
            second = sync_once(settings, reader, queue, start="2026-11-30T00:00:00+05:00", end="2026-11-30T23:59:59+05:00")
            stored = queue.profile_payloads()
            self.assertEqual(stored[0]["name"], "Ali Valiyev")
            self.assertNotIn("password", stored[0])
            self.assertNotIn("modelData", json.dumps(stored))
            self.assertEqual(stored[0]["cards"][0]["cardNo"], "998877")
            self.assertEqual(first["new_events"], 1)
            self.assertEqual(first["new_photos"], 1)
            self.assertEqual(second["new_events"], 0)
            self.assertEqual(second["duplicate_photos"], 1)
            self.assertFalse(first["photo_persist_enabled"])
            saved = list((Path(folder) / "photos").glob("*.jpg"))
            self.assertEqual(len(saved), 1)
            self.assertEqual(saved[0].read_bytes(), b"jpeg-image")

    def test_production_photo_store_stays_disabled(self):
        with tempfile.TemporaryDirectory() as folder:
            result = store_production_photo(
                AttendanceSettings(photo_persist_enabled=False),
                b"jpeg-image",
                "image/jpeg",
                upload_root=Path(folder),
            )
            self.assertFalse(result["stored"])
            self.assertEqual(list(Path(folder).rglob("*")), [])

    def test_fingerprint_includes_device_and_serial(self):
        left = event_fingerprint({"source_device_id": ENTRY_DEVICE_ID, "serialNo": 7, "time": "t", "employeeNoString": "1001"})
        right = event_fingerprint({"source_device_id": EXIT_DEVICE_ID, "serialNo": 7, "time": "t", "employeeNoString": "1001"})
        self.assertNotEqual(left, right)

    def test_empty_status_uses_device_role_and_conflict_is_kept(self):
        empty = classify_direction("entry", "")
        self.assertEqual(empty["direction"], "in")
        self.assertEqual(empty["review_flag"], "needs_shift_calculation")
        conflict = classify_direction("entry", "checkOut")
        self.assertEqual(conflict["direction"], "in")
        self.assertEqual(conflict["review_flag"], "status_conflicts_with_device")
        self.assertEqual(verification_kind("cardOrFaceOrFp"), "combined")
        local = parse_event_time("2026-11-30T09:10:00")
        self.assertEqual(local.strftime("%H:%M"), "09:10")
        self.assertEqual(local.tzinfo.key, "Asia/Tashkent")

    def test_entry_probe_is_get_only_and_sync_does_not_call_it(self):
        assert_read_only("GET", ENTRY_PROBE_GET)
        with self.assertRaises(IsapiRejected):
            assert_read_only("POST", ENTRY_PROBE_GET)

    def test_one_device_failure_does_not_stop_the_other(self):
        class Boom:
            def request(self, method, url, json=None):
                raise RuntimeError("entry-down")

        settings = AttendanceSettings(
            sync_enabled=True,
            devices=(
                DeviceConfig(ENTRY_DEVICE_ID, "192.168.1.201", "entry"),
                DeviceConfig(EXIT_DEVICE_ID, "192.168.1.202", "exit"),
            ),
        )
        exit_http = FakeHttp()
        readers = {
            ENTRY_DEVICE_ID: HikvisionReader(settings, Boom(), settings.devices[0]),
            EXIT_DEVICE_ID: HikvisionReader(settings, exit_http, settings.devices[1]),
        }
        with tempfile.TemporaryDirectory() as folder:
            result = sync_all(settings, readers, LocalQueue(Path(folder)), start="2026-11-30T00:00:00+05:00", end="2026-11-30T23:59:59+05:00")
        by_id = {item["device_id"]: item for item in result["devices"]}
        self.assertEqual(by_id[ENTRY_DEVICE_ID]["status"], "error")
        self.assertEqual(by_id[EXIT_DEVICE_ID]["status"], "ok")
        self.assertEqual(by_id[EXIT_DEVICE_ID]["new_events"], 1)
        self.assertTrue(any("192.168.1.202" in call[1] for call in exit_http.calls))
        self.assertFalse(any("192.168.1.201" in call[1] for call in exit_http.calls))

    def test_disabled_sync_reports_both_devices_without_calls(self):
        http = FakeHttp()
        settings = AttendanceSettings(sync_enabled=False)
        with tempfile.TemporaryDirectory() as folder:
            result = sync_all(settings, {"unused": HikvisionReader(settings, http)}, LocalQueue(Path(folder)))
        self.assertEqual(result["status"], "sync_disabled")
        self.assertEqual({item["device_id"] for item in result["devices"]}, {ENTRY_DEVICE_ID, EXIT_DEVICE_ID})
        self.assertTrue(all(item["device_contacted"] is False for item in result["devices"]))
        self.assertEqual(http.calls, [])


if __name__ == "__main__":
    unittest.main()
