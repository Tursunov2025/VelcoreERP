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


    def test_face_search_rejection_does_not_block_events(self):
        class FaceDenied(FakeHttp):
            def request(self, method, url, json=None):
                self.calls.append((method, url, json))
                if "/FDLib/FDSearch" in url:
                    return FakeResponse({"statusString": "Unauthorized", "subStatusCode": "loginError"}, status=401)
                return super().request(method, url, json)

        settings = AttendanceSettings(sync_enabled=True, devices=(DeviceConfig(ENTRY_DEVICE_ID, "192.168.1.201", "entry", username="door", password="secret-value"),))
        http = FaceDenied()
        readers = {ENTRY_DEVICE_ID: HikvisionReader(settings, http, settings.devices[0])}
        with tempfile.TemporaryDirectory() as folder:
            result = sync_all(
                settings,
                readers,
                LocalQueue(Path(folder)),
                start="2026-12-04T00:00:00+05:00",
                end="2026-12-04T23:59:59+05:00",
            )
        self.assertEqual(result["devices"][0]["status"], "ok")
        self.assertEqual(result["devices"][0]["new_events"], 1)
        self.assertNotIn("secret-value", result["devices"][0].get("detail", ""))

    def test_event_search_400_retries_without_pictures(self):
        class PictureRejected(FakeHttp):
            def request(self, method, url, json=None):
                if url.endswith("/ISAPI/AccessControl/AcsEvent?format=json") and json["AcsEventCond"].get("picEnable"):
                    self.calls.append((method, url, json))
                    return FakeResponse({"statusString": "Invalid Content", "subStatusCode": "badParameters"}, status=400)
                return super().request(method, url, json)

        settings = AttendanceSettings(sync_enabled=True, devices=(DeviceConfig(ENTRY_DEVICE_ID, "192.168.1.201", "entry"),))
        http = PictureRejected()
        with tempfile.TemporaryDirectory() as folder:
            result = sync_all(
                settings,
                {ENTRY_DEVICE_ID: HikvisionReader(settings, http, settings.devices[0])},
                LocalQueue(Path(folder)),
                start="2026-12-04T08:00:00+05:00",
                end="2026-12-04T09:00:00+05:00",
            )
        acs = [call for call in http.calls if call[1].endswith("/ISAPI/AccessControl/AcsEvent?format=json")]
        self.assertEqual(len(acs), 2)
        self.assertTrue(acs[0][2]["AcsEventCond"].get("picEnable"))
        self.assertNotIn("picEnable", acs[1][2]["AcsEventCond"])
        self.assertEqual(result["devices"][0]["status"], "ok")

    def test_empty_window_is_replaced_with_tashkent_range(self):
        settings = AttendanceSettings(sync_enabled=True, devices=(DeviceConfig(ENTRY_DEVICE_ID, "192.168.1.201", "entry"),))
        http = FakeHttp()
        with tempfile.TemporaryDirectory() as folder:
            sync_all(settings, {ENTRY_DEVICE_ID: HikvisionReader(settings, http, settings.devices[0])}, LocalQueue(Path(folder)))
        acs = [call for call in http.calls if "AcsEvent" in call[1]]
        cond = acs[0][2]["AcsEventCond"]
        self.assertTrue(cond["startTime"].endswith("+05:00"))
        self.assertTrue(cond["endTime"].endswith("+05:00"))
        self.assertLess(cond["startTime"], cond["endTime"])

    def test_final_401_is_authentication_failure_and_hides_the_password(self):
        import httpx

        def handler(request):
            return httpx.Response(401, headers={"www-authenticate": 'Digest realm="hik", nonce="n", qop="auth"'})

        client = httpx.Client(auth=httpx.DigestAuth("door-user", "secret-value"), transport=httpx.MockTransport(handler))
        device = DeviceConfig(ENTRY_DEVICE_ID, "192.168.1.201", "entry", username="door-user", password="secret-value")
        reader = HikvisionReader(AttendanceSettings(sync_enabled=True), client, device)
        with self.assertRaises(IsapiRejected) as raised:
            reader.request_json("GET", "/ISAPI/System/deviceInfo")
        self.assertIn("returned 401", str(raised.exception))
        self.assertNotIn("secret-value", str(raised.exception))
        self.assertNotIn("Authorization", str(raised.exception))

    def test_digest_challenge_is_not_the_final_error(self):
        import httpx

        def handler(request):
            if request.headers.get("authorization"):
                return httpx.Response(200, json={"DeviceInfo": {"model": "DS-K1T341AMF"}})
            return httpx.Response(
                401,
                headers={"www-authenticate": 'Digest realm="hik", nonce="abc", qop="auth", algorithm=MD5, opaque="y"'},
            )

        client = httpx.Client(auth=httpx.DigestAuth("door-user", "secret-value"), transport=httpx.MockTransport(handler))
        device = DeviceConfig(ENTRY_DEVICE_ID, "192.168.1.201", "entry", username="door-user", password="secret-value")
        reader = HikvisionReader(AttendanceSettings(sync_enabled=True), client, device)
        payload = reader.request_json("GET", "/ISAPI/System/deviceInfo")
        self.assertEqual(payload["DeviceInfo"]["model"], "DS-K1T341AMF")

    def test_unknown_isapi_path_is_rejected_before_the_network(self):
        http = FakeHttp()
        reader = HikvisionReader(
            AttendanceSettings(sync_enabled=True),
            http,
            DeviceConfig(ENTRY_DEVICE_ID, "192.168.1.201", "entry"),
        )
        with self.assertRaises(IsapiRejected) as raised:
            reader.request_json("POST", "/ISAPI/AccessControl/UserInfo/Modify")
        self.assertIn("blocked ISAPI path", str(raised.exception))
        self.assertEqual(http.calls, [])

    def test_secret_status_does_not_echo_file_contents(self):
        import sys

        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "attendance-agent"))
        from credentials import secret_file_status

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "entry-201.bin"
            path.write_bytes(b"secret-value-should-stay-hidden")
            report = secret_file_status(folder)
        encoded = json.dumps(report)
        self.assertNotIn("secret-value-should-stay-hidden", encoded)
        self.assertTrue(report["files"]["entry-201.bin"]["exists"])
        self.assertTrue(report["files"]["entry-201.bin"]["readable"])
        self.assertFalse(report["files"]["exit-202.bin"]["exists"])

    def test_second_agent_instance_is_rejected(self):
        import sys

        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "attendance-agent"))
        from agent import acquire_single_instance, release_single_instance

        first = acquire_single_instance("Global\\VelcoreAttendanceAgentUnitTest")
        try:
            self.assertNotEqual(first, False)
            self.assertIs(acquire_single_instance(), False)
        finally:
            release_single_instance(first)

    def test_api_outage_leaves_events_unpushed_until_accept(self):
        import sys
        import urllib.error
        from unittest.mock import patch

        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "attendance-agent"))
        from agent import export_pending

        settings = AttendanceSettings(sync_enabled=True)
        with tempfile.TemporaryDirectory() as folder:
            queue = LocalQueue(Path(folder))
            queue.remember_event(
                "fp-1",
                7,
                "1001",
                {"source_device_id": "entry-201", "device_ip": "192.168.1.201", "device_role": "entry", "time": "2026-12-04T09:00:00+05:00", "serialNo": 7, "employeeNoString": "1001"},
            )
            with patch.dict("os.environ", {"ATTENDANCE_API_URL": "https://erp.example", "ATTENDANCE_AGENT_TOKEN": "token"}):
                with patch("agent.urllib.request.urlopen", side_effect=urllib.error.URLError("down")):
                    export_pending(settings, queue, logging_stub())
                self.assertEqual(queue.pending_events()[0]["fingerprint"], "fp-1")

                class Response:
                    def __enter__(self):
                        return self

                    def __exit__(self, *args):
                        return False

                    def read(self):
                        return b"{}"

                with patch("agent.urllib.request.urlopen", return_value=Response()):
                    export_pending(settings, queue, logging_stub())
            self.assertEqual(queue.pending_events(), [])


class _Log:
    def info(self, *args, **kwargs):
        return None


def logging_stub():
    return _Log()


if __name__ == "__main__":
    unittest.main()
