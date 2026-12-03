"""Velcore attendance agent.

HIKVISION_SYNC_ENABLED stays false until an administrator turns it on.
While it is false the process stays running, but it does not contact either device.
"""

from __future__ import annotations

import json
import logging
import os
import socket
import sys
import time
import urllib.error
import urllib.request
from logging.handlers import RotatingFileHandler
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(HERE))

from attendance.local_queue import LocalQueue  # noqa: E402
from attendance.settings import AttendanceSettings  # noqa: E402
from attendance.sync_service import sync_all  # noqa: E402
from credentials import load_credentials, save_credentials  # noqa: E402

SERVICE_NAME = "VelcoreAttendanceAgent"
MUTEX_NAME = "Global\\VelcoreAttendanceAgent"


def setup_logging(folder: Path) -> logging.Logger:
    folder.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(folder / "agent.log", maxBytes=1_000_000, backupCount=5, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log = logging.getLogger("attendance.agent")
    log.setLevel(logging.INFO)
    log.handlers = [handler]
    log.propagate = False
    return log


def load_env_file(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


def _assign_secret(payload: dict, mapping: dict[str, str]) -> None:
    for source, target in mapping.items():
        value = payload.get(source)
        if value:
            os.environ[target] = str(value)


def apply_secrets(data: Path) -> None:
    secret_dir = data / "secrets"
    files = {
        secret_dir / "entry-201.bin": {
            "username": "HIKVISION_ENTRY_USER",
            "password": "HIKVISION_ENTRY_PASSWORD",
        },
        secret_dir / "exit-202.bin": {
            "username": "HIKVISION_EXIT_USER",
            "password": "HIKVISION_EXIT_PASSWORD",
        },
        secret_dir / "agent-token.bin": {"token": "ATTENDANCE_AGENT_TOKEN"},
    }
    for path, mapping in files.items():
        if path.exists():
            _assign_secret(load_credentials(path), mapping)
    legacy = data / "secrets.bin"
    if legacy.exists():
        _assign_secret(
            load_credentials(legacy),
            {
                "entry_username": "HIKVISION_ENTRY_USER",
                "entry_password": "HIKVISION_ENTRY_PASSWORD",
                "exit_username": "HIKVISION_EXIT_USER",
                "exit_password": "HIKVISION_EXIT_PASSWORD",
                "agent_token": "ATTENDANCE_AGENT_TOKEN",
            },
        )


def network_ready() -> bool:
    try:
        infos = socket.getaddrinfo(socket.gethostname(), None)
    except OSError:
        return False
    return any(item[4][0] not in {"127.0.0.1", "::1"} for item in infos)


def _post_json(url: str, token: str, body: dict) -> None:
    data = json.dumps(body).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json", "X-Attendance-Agent-Token": token},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        response.read()


def publish_status(settings: AttendanceSettings, status: dict, log: logging.Logger) -> None:
    base = (os.getenv("ATTENDANCE_API_URL") or "").rstrip("/")
    token = os.getenv("ATTENDANCE_AGENT_TOKEN") or ""
    if not base or not token:
        return
    reports = [
        {
            "device_key": "windows-service",
            "host": "local",
            "role": "service",
            "status": "online" if status["state"] == "running" else status["state"],
            "last_error": "",
            "details": {
                "service": SERVICE_NAME,
                "started_at": status["started_at"],
                "queue_events": status["queue_events"],
                "sync_enabled": settings.sync_enabled,
            },
        }
    ]
    for device in status["devices"]:
        reports.append(
            {
                "device_key": device["device_id"],
                "host": device.get("host") or "",
                "role": device.get("role") or "",
                "status": device.get("status") or "unknown",
                "last_error": device.get("last_error") or "",
                "details": {
                    "queue_events": status["queue_events"],
                    "last_serial": device.get("last_serial"),
                    "service": SERVICE_NAME,
                    "started_at": status["started_at"],
                },
            }
        )
    for report in reports:
        try:
            _post_json(f"{base}/attendance/agent/heartbeat", token, report)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            log.info("api heartbeat deferred device=%s reason=%s", report["device_key"], type(exc).__name__)


def export_pending(settings: AttendanceSettings, queue: LocalQueue, log: logging.Logger) -> None:
    """Send queued events once. The device is not contacted here."""
    if not settings.sync_enabled:
        return
    base = (os.getenv("ATTENDANCE_API_URL") or "").rstrip("/")
    token = os.getenv("ATTENDANCE_AGENT_TOKEN") or ""
    if not base or not token:
        return
    pending = queue.pending_events()
    grouped: dict[str, list[dict]] = {}
    for item in pending:
        payload = item["payload"]
        device_id = str(payload.get("source_device_id") or "")
        grouped.setdefault(device_id, []).append(item)
    for device_id, items in grouped.items():
        sample = items[0]["payload"]
        events = []
        profiles_by_employee: dict[str, dict] = {}
        for item in items:
            payload = item["payload"]
            employee_no = str(payload.get("employeeNoString") or payload.get("employeeNo") or "").strip()
            name = str(payload.get("name") or "").strip()
            events.append(
                {
                    "employeeNoString": employee_no,
                    "name": name,
                    "time": payload.get("time"),
                    "source_device_id": payload.get("source_device_id"),
                    "device_ip": payload.get("device_ip"),
                    "device_role": payload.get("device_role"),
                    "serialNo": payload.get("serialNo"),
                    "currentVerifyMode": payload.get("verification_raw") or payload.get("currentVerifyMode"),
                    "attendanceStatus": payload.get("attendance_status_raw") or payload.get("attendanceStatus"),
                    "major": payload.get("major"),
                    "minor": payload.get("minor"),
                    "userType": payload.get("userType") or "",
                }
            )
            if employee_no and name and employee_no not in profiles_by_employee:
                profiles_by_employee[employee_no] = {
                    "employeeNo": employee_no,
                    "name": name,
                    "userType": payload.get("userType") or "",
                }
        body = {
            "device_key": device_id,
            "host": sample.get("device_ip") or "",
            "role": sample.get("device_role") or "",
            "profiles": list(profiles_by_employee.values()),
            "events": events,
        }
        try:
            _post_json(f"{base}/attendance/agent/ingest", token, body)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            log.info("api ingest deferred device=%s reason=%s", device_id, type(exc).__name__)
            continue
        queue.mark_pushed([item["fingerprint"] for item in items])
        for event in events:
            serial = event.get("serialNo")
            if isinstance(serial, int):
                queue.note_serial(device_id, serial)


def refresh_from_erp(settings: AttendanceSettings, log: logging.Logger) -> AttendanceSettings:
    """Pull both device records from ERP. A bad record does not replace the other."""
    from dataclasses import replace

    from attendance.device_admin import DeviceSettingsError, validate_endpoint
    from attendance.devices import DeviceConfig

    base = (os.getenv("ATTENDANCE_API_URL") or "").rstrip("/")
    token = os.getenv("ATTENDANCE_AGENT_TOKEN") or ""
    if not base or not token:
        return settings
    if not base.lower().startswith("https://"):
        log.info("erp device config skipped reason=api_url_not_https")
        return settings
    request = urllib.request.Request(
        f"{base}/attendance/agent/device-config",
        headers={"X-Attendance-Agent-Token": token},
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        log.info("erp device config deferred reason=%s", type(exc).__name__)
        return settings
    current = {device.device_id: device for device in settings.resolved_devices()}
    secret_dir = HERE / "data" / "secrets"
    for row in payload.get("devices") or []:
        device_key = str(row.get("device_key") or "")
        if not device_key:
            continue
        try:
            validate_endpoint(
                str(row.get("ip") or ""),
                int(row.get("port") or 80),
                str(row.get("protocol") or "http"),
                str(row.get("probe_path") or "/ISAPI/System/deviceInfo"),
            )
        except (DeviceSettingsError, TypeError, ValueError):
            log.info("erp device rejected device=%s", device_key)
            continue
        previous = current.get(device_key)
        try:
            save_credentials(
                secret_dir / f"{device_key}.bin",
                {
                    "username": row.get("username") or "",
                    "password": row.get("password") or "",
                    "host": row.get("ip") or "",
                    "port": int(row.get("port") or 80),
                    "protocol": row.get("protocol") or "http",
                    "role": row.get("role") or "",
                    "sync_interval_seconds": int(row.get("sync_interval_seconds") or 60),
                },
                machine=True,
            )
        except OSError as exc:
            log.info("erp device secret deferred device=%s reason=%s", device_key, type(exc).__name__)
        current[device_key] = DeviceConfig(
            device_id=device_key,
            host=str(row.get("ip") or ""),
            role=str(row.get("role") or (previous.role if previous else "")),
            username=str(row.get("username") or ""),
            password=str(row.get("password") or ""),
            name=str(row.get("name") or ""),
            port=int(row.get("port") or 80),
            protocol=str(row.get("protocol") or "http"),
            enabled=bool(row.get("enabled", True)),
            sync_interval_seconds=int(row.get("sync_interval_seconds") or 60),
            probe_path=str(row.get("probe_path") or "/ISAPI/System/deviceInfo"),
            model=str(row.get("model") or (previous.model if previous else "")),
            firmware=str(row.get("firmware") or (previous.firmware if previous else "")),
        )
    return replace(settings, devices=tuple(current[key] for key in sorted(current)))


def one_cycle(settings: AttendanceSettings, queue: LocalQueue, log: logging.Logger, started_at: str) -> tuple[AttendanceSettings, dict]:
    settings = refresh_from_erp(settings, log)
    ready = network_ready()
    result = sync_all(settings, {}, queue) if not settings.sync_enabled else None
    if settings.sync_enabled and ready:
        readers = {}
        clients = []
        try:
            for device in settings.resolved_devices():
                try:
                    reader, http = build_reader(settings, device)
                except RuntimeError as exc:
                    queue.heartbeat_device(device.device_id, device.host, device.role, "error", type(exc).__name__)
                    queue.log_error(f"credentials:{device.device_id}", type(exc).__name__, 1)
                    log.info("credentials missing device=%s", device.device_id)
                    continue
                readers[device.device_id] = reader
                clients.append(http)
            result = sync_all(settings, readers, queue)
        finally:
            for http in clients:
                http.close()
    elif settings.sync_enabled:
        for device in settings.resolved_devices():
            queue.heartbeat_device(device.device_id, device.host, device.role, "network_down", "")
        result = {"status": "network_down", "devices": queue.device_statuses()}
    export_pending(settings, queue, log)
    devices = []
    for device in result.get("devices") or queue.device_statuses():
        device_id = device.get("device_id") or device.get("device_key")
        devices.append(
            {
                "device_id": device_id,
                "host": device.get("host"),
                "role": device.get("role"),
                "status": device.get("status"),
                "last_error": device.get("last_error") or device.get("error") or "",
                "last_serial": queue.last_serial(device_id),
                "device_contacted": bool(device.get("device_contacted")),
            }
        )
    status = {
        "service": SERVICE_NAME,
        "state": "running",
        "sync_enabled": settings.sync_enabled,
        "photo_persist_enabled": settings.photo_persist_enabled,
        "started_at": started_at,
        "last_cycle_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "network_ready": ready,
        "queue_events": queue.counts()["events"],
        "devices": devices,
    }
    (queue.root / "status.json").write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8")
    publish_status(settings, status, log)
    log.info(
        "cycle sync_enabled=%s network=%s devices=%s",
        settings.sync_enabled,
        ready,
        [item["device_id"] for item in devices],
    )
    return settings, status


def build_reader(settings, device):
    import httpx

    from attendance.isapi_client import HikvisionReader

    if not device.username or not device.password:
        raise RuntimeError(f"credentials missing for {device.device_id}")
    http = httpx.Client(auth=httpx.DigestAuth(device.username, device.password), timeout=20.0)
    return HikvisionReader(settings, http, device), http


def acquire_single_instance():
    if os.name != "nt":
        return None
    import ctypes

    handle = ctypes.windll.kernel32.CreateMutexW(None, False, MUTEX_NAME)
    error = ctypes.windll.kernel32.GetLastError()
    if not handle or error == 183:
        return False
    return handle


def serve(wait_stop=None, *, once: bool = False) -> dict | None:
    load_env_file(HERE / ".env")
    os.environ["HIKVISION_SYNC_ENABLED"] = os.getenv("HIKVISION_SYNC_ENABLED", "false")
    os.environ["ATTENDANCE_PHOTO_PERSIST_ENABLED"] = "false"
    apply_secrets(HERE / "data")
    data = HERE / "data"
    queue = LocalQueue(data)
    log = setup_logging(data / "logs")
    holder = acquire_single_instance()
    if holder is False:
        log.info("another agent instance is already running")
        print("Velcore Attendance Agent is already running.")
        return None
    settings = AttendanceSettings.from_env()
    started_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    status = None
    while True:
        settings, status = one_cycle(settings, queue, log, started_at)
        intervals = [int(getattr(device, "sync_interval_seconds", 60) or 60) for device in settings.resolved_devices()]
        wait_seconds = max(15, min(intervals or [60]))
        if not settings.sync_enabled and once:
            print("Hikvision sync is off. Neither device was contacted.")
            return status
        if once:
            print(f"status={status['devices']}")
            return status
        stopped = wait_stop(wait_seconds * 1000) if wait_stop else False
        if wait_stop is None:
            time.sleep(wait_seconds)
        elif stopped:
            log.info("service stop requested")
            return status


def main() -> None:
    once = "--once" in sys.argv
    serve(once=once)


if __name__ == "__main__":
    main()
